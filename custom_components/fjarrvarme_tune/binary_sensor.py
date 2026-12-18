"""Binary sensors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TuneConfigEntry, TuneCoordinator
from .entity import TuneEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TuneConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([ImbalanceSensor(entry.runtime_data)])


class ImbalanceSensor(TuneEntity, BinarySensorEntity):
    """On when the floor heating downstairs and the radiators upstairs are far apart for a long time."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "imbalance")

    @property
    def is_on(self) -> bool:
        return bool(self.data.get("imbalance"))

    @property
    def extra_state_attributes(self) -> dict:
        return {"gap": self.data.get("gap")}
