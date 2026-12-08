"""Data coordinator for the SchoolSoft integration."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    ParentAccount,
    Pupil,
    SchoolSoftAuthError,
    SchoolSoftClient,
    SchoolSoftError,
)
from .const import (
    CONF_REFRESH_TOKEN,
    DOMAIN,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Subjects that count as PE (physical education) in the timetable.
_PE_HINTS = ("idrott", "idh", "idå", " pe ", "physical")


class SchoolSoftCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Refreshes the Eva token and pulls each pupil's data."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SchoolSoftClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.entry = entry
        self.client = client
        self.parent: ParentAccount | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        refresh_token = self.entry.data[CONF_REFRESH_TOKEN]
        try:
            tokens = await self.client.refresh(refresh_token)
        except SchoolSoftAuthError as err:
            raise ConfigEntryAuthFailed(
                "SchoolSoft refused the stored login; sign in again with BankID."
            ) from err
        except SchoolSoftError as err:
            raise UpdateFailed(f"Token refresh failed: {err}") from err

        # The refresh token rotates on every use: persist the new one at once,
        # or the next cycle would present a spent token.
        if tokens.refresh_token != refresh_token:
            self.hass.config_entries.async_update_entry(
                self.entry,
                data={**self.entry.data, CONF_REFRESH_TOKEN: tokens.refresh_token},
            )

        access = tokens.access_token
        try:
            parent = await self.client.get_parent(access)
        except SchoolSoftAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SchoolSoftError as err:
            raise UpdateFailed(f"Could not read guardian profile: {err}") from err

        self.parent = parent
        today = date.today()
        tomorrow = today + timedelta(days=1)

        pupils: dict[int, dict[str, Any]] = {}
        for pupil in parent.pupils:
            pupils[pupil.student_id] = await self._load_pupil(
                access, parent.user_id, pupil, today, tomorrow
            )

        return {"parent": parent, "pupils": pupils}

    async def _load_pupil(
        self,
        access: str,
        user_id: int,
        pupil: Pupil,
        today: date,
        tomorrow: date,
    ) -> dict[str, Any]:
        """Best-effort per-pupil fetch; a failing endpoint never kills the rest."""
        info: dict[str, Any] = {"pupil": pupil}

        info["news"] = await self._safe(self.client.get_news(access, user_id, pupil), [])
        info["unread_news"] = sum(
            1 for n in info["news"] if isinstance(n, dict) and n.get("read") is False
        )
        info["next_event"] = await self._safe(
            self.client.get_next_calendar_event(access, user_id, pupil), None
        )
        info["next_lesson_tomorrow"] = await self._safe(
            self.client.get_next_lesson(access, pupil, tomorrow), None
        )
        info["lunch_week"] = await self._safe(
            self.client.get_lunch_week(access, pupil, today), []
        )
        info["lunch_today"] = _lunch_for(info["lunch_week"], today)
        info["assignments"] = await self._safe(
            self.client.get_assignments(access, user_id, pupil, today), []
        )
        info["schedule_week"] = await self._safe(
            self.client.get_schedule_week(access, user_id, pupil, today), None
        )
        info["pe_tomorrow"] = _has_pe(info["schedule_week"], tomorrow)
        return info

    async def _safe(self, coro: Any, default: Any) -> Any:
        try:
            return await coro
        except SchoolSoftAuthError:
            raise
        except (SchoolSoftError, Exception) as err:  # noqa: BLE001
            _LOGGER.debug("SchoolSoft sub-fetch failed, using default: %s", err)
            return default


def _lunch_for(days: list[dict[str, Any]], when: date) -> str:
    day_id = when.isoweekday()  # Mon=1 … Sun=7; Eva uses Mon=1 … Fri=5
    for day in days or []:
        if not isinstance(day, dict) or day.get("dayId") != day_id:
            continue
        dishes = day.get("dishes") or []
        parts = [
            f"{d.get('mealType', '')} · {d.get('description', '').strip()}".strip(" ·")
            for d in dishes
            if isinstance(d, dict) and d.get("description", "").strip()
        ]
        return "\n".join(parts)
    return ""


def _iter_lessons(schedule: Any) -> list[dict[str, Any]]:
    """Walk an unknown schedule structure and yield lesson-like dicts."""
    out: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if any(k in node for k in ("subject", "subjectName", "name")) and any(
                k in node for k in ("startTime", "start", "date", "dayId", "weekday")
            ):
                out.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schedule)
    return out


def _has_pe(schedule: Any, when: date) -> bool:
    if not schedule:
        return False
    iso_day = when.isoweekday()
    want = when.isoformat()
    for lesson in _iter_lessons(schedule):
        subject = str(
            lesson.get("subject") or lesson.get("subjectName") or lesson.get("name") or ""
        ).lower()
        if not any(h in f" {subject} " for h in _PE_HINTS):
            continue
        day_val = lesson.get("dayId") or lesson.get("weekday")
        date_val = str(lesson.get("date") or lesson.get("start") or "")
        if day_val == iso_day or want in date_val:
            return True
    return False
