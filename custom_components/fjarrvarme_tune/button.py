"""Buttons: restore the base curve and forget learned data."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TuneConfigEntry, TuneCoordinator
from .entity import TuneEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TuneConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([RestoreButton(coordinator), ForgetButton(coordinator)])


class RestoreButton(TuneEntity, ButtonEntity):
    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "restore")

    async def async_press(self) -> None:
        # Restore and switch to shadow mode, otherwise the controller would change the curve again at once.
        await self.coordinator.async_set_shadow(True)


class ForgetButton(TuneEntity, ButtonEntity):
    def __init__(self, coordinator: TuneCoordinator) -> None:
        super().__init__(coordinator, "forget")

    async def async_press(self) -> None:
        await self.coordinator.async_forget_learned()
