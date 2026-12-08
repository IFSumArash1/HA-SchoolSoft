"""Shared entity base for SchoolSoft."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_info import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Pupil
from .const import DOMAIN
from .coordinator import SchoolSoftCoordinator


class SchoolSoftPupilEntity(CoordinatorEntity[SchoolSoftCoordinator]):
    """Base entity tied to one pupil."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SchoolSoftCoordinator, pupil: Pupil) -> None:
        super().__init__(coordinator)
        self._student_id = pupil.student_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{coordinator.entry.entry_id}:{pupil.student_id}")},
            name=pupil.name,
            manufacturer="SchoolSoft",
            model="Guardian",
        )

    @property
    def _pupil_data(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("pupils", {}).get(self._student_id, {})

    @property
    def available(self) -> bool:
        return super().available and bool(self._pupil_data)
