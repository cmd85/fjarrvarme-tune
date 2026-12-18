"""Switches: on/off and shadow mode."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TuneConfigEntry, TuneCoordinator
from .entity import TuneEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TuneConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([EnabledSwitch(coordinator), ShadowSwitch(coordinator)])


class EnabledSwitch(TuneEntity, SwitchEntity):
    """Off = the base curve is written back and the plugin does nothing."""

    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "enabled")

    @property
    def is_on(self) -> bool:
        return self.coordinator.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(False)


class ShadowSwitch(TuneEntity, SwitchEntity):
    """On = shadow mode: calculates and shows, but writes nothing to the heating unit."""

    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "shadow")

    @property
    def is_on(self) -> bool:
        return self.coordinator.shadow

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_shadow(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_shadow(False)
