"""Binärsensorer."""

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
    """På när golvvärmen nere och elementen uppe ligger långt isär under lång tid."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "imbalance")

    @property
    def is_on(self) -> bool:
        return bool(self.data.get("imbalance"))

    @property
    def extra_state_attributes(self) -> dict:
        return {"gap": self.data.get("gap")}
