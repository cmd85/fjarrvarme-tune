"""Common base class for entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TuneCoordinator


class TuneEntity(CoordinatorEntity[TuneCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: TuneCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
            name="Fjärrvärme Tune",
            manufacturer="cmd85",
            model="Weather-driven curve adjustment",
        )

    @property
    def data(self) -> dict:
        return self.coordinator.data or {}
