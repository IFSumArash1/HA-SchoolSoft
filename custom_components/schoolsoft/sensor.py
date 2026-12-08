"""Sensors for the SchoolSoft integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SchoolSoftConfigEntry
from .entity import SchoolSoftPupilEntity


@dataclass(frozen=True, kw_only=True)
class SchoolSoftSensorDescription(SensorEntityDescription):
    """Describes a SchoolSoft pupil sensor."""

    value_fn: Callable[[dict[str, Any]], Any]
    attr_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _assignments_split(info: dict[str, Any]) -> tuple[list, list]:
    items = info.get("assignments") or []
    upcoming, overdue = [], []
    for a in items:
        if not isinstance(a, dict):
            continue
        (overdue if a.get("overdue") or a.get("status") == "Försenad" else upcoming).append(a)
    return upcoming, overdue


def _assignments_value(info: dict[str, Any]) -> int:
    upcoming, _ = _assignments_split(info)
    return len(upcoming)


def _assignments_attrs(info: dict[str, Any]) -> dict[str, Any]:
    upcoming, overdue = _assignments_split(info)
    return {
        "upcoming": upcoming,
        "overdue_count": len(overdue),
        "overdue": overdue,
    }


def _next_event_value(info: dict[str, Any]) -> Any:
    ev = info.get("next_event")
    return ev.get("title") if isinstance(ev, dict) else None


def _next_lesson_value(info: dict[str, Any]) -> Any:
    les = info.get("next_lesson_tomorrow")
    if not isinstance(les, dict):
        return None
    return les.get("subjectName") or les.get("subject") or les.get("name")


SENSORS: tuple[SchoolSoftSensorDescription, ...] = (
    SchoolSoftSensorDescription(
        key="unread_news",
        translation_key="unread_news",
        icon="mdi:email-alert",
        native_unit_of_measurement="meddelanden",
        state_class="measurement",
        value_fn=lambda info: info.get("unread_news", 0),
        attr_fn=lambda info: {"news": info.get("news", [])},
    ),
    SchoolSoftSensorDescription(
        key="assignments",
        translation_key="assignments",
        icon="mdi:book-open-variant",
        native_unit_of_measurement="uppgifter",
        state_class="measurement",
        value_fn=_assignments_value,
        attr_fn=_assignments_attrs,
    ),
    SchoolSoftSensorDescription(
        key="next_event",
        translation_key="next_event",
        icon="mdi:calendar-star",
        value_fn=_next_event_value,
        attr_fn=lambda info: info.get("next_event") or {},
    ),
    SchoolSoftSensorDescription(
        key="next_lesson_tomorrow",
        translation_key="next_lesson_tomorrow",
        icon="mdi:school",
        value_fn=_next_lesson_value,
        attr_fn=lambda info: info.get("next_lesson_tomorrow") or {},
    ),
    SchoolSoftSensorDescription(
        key="lunch_today",
        translation_key="lunch_today",
        icon="mdi:food",
        value_fn=lambda info: (info.get("lunch_today") or "").split("\n")[0] or None,
        attr_fn=lambda info: {
            "full": info.get("lunch_today", ""),
            "week": info.get("lunch_week", []),
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchoolSoftConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SchoolSoft sensors for each pupil."""
    coordinator = entry.runtime_data
    parent = coordinator.parent
    entities: list[SchoolSoftSensor] = []
    if parent:
        for pupil in parent.pupils:
            for desc in SENSORS:
                entities.append(SchoolSoftSensor(coordinator, pupil, desc))
    async_add_entities(entities)


class SchoolSoftSensor(SchoolSoftPupilEntity, SensorEntity):
    """A single SchoolSoft pupil sensor."""

    entity_description: SchoolSoftSensorDescription

    def __init__(self, coordinator, pupil, description: SchoolSoftSensorDescription) -> None:
        super().__init__(coordinator, pupil)
        self.entity_description = description
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}:{pupil.student_id}:{description.key}"
        )

    @property
    def native_value(self) -> Any:
        try:
            return self.entity_description.value_fn(self._pupil_data)
        except Exception:  # noqa: BLE001
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attr_fn is None:
            return None
        try:
            return self.entity_description.attr_fn(self._pupil_data)
        except Exception:  # noqa: BLE001
            return None
