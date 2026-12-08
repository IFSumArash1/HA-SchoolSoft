"""Binary sensors for the SchoolSoft integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SchoolSoftConfigEntry
from .entity import SchoolSoftPupilEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SchoolSoftConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SchoolSoft binary sensors for each pupil."""
    coordinator = entry.runtime_data
    parent = coordinator.parent
    entities: list[PeTomorrowBinarySensor] = []
    if parent:
        for pupil in parent.pupils:
            entities.append(PeTomorrowBinarySensor(coordinator, pupil))
    async_add_entities(entities)


class PeTomorrowBinarySensor(SchoolSoftPupilEntity, BinarySensorEntity):
    """On when the pupil has PE (idrott) on the next school day."""

    _attr_translation_key = "pe_tomorrow"
    _attr_icon = "mdi:run"

    def __init__(self, coordinator, pupil) -> None:
        super().__init__(coordinator, pupil)
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}:{pupil.student_id}:pe_tomorrow"
        )

    @property
    def is_on(self) -> bool:
        return bool(self._pupil_data.get("pe_tomorrow"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"derived_from": "schedule_week (best effort)"}
