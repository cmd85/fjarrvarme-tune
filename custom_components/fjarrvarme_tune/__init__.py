"""Fjärrvärme Tune: weather-driven fine tuning of the heating curve of a CTS/MyUplink district heating unit."""

from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant

from .const import PLATFORMS
from .coordinator import TuneConfigEntry, TuneCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: TuneConfigEntry) -> bool:
    coordinator = TuneCoordinator(hass, entry)
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # At startup: refresh as soon as Home Assistant has started, so MyUplink and the
    # weather integrations are up before we assess the situation.
    if hass.state is not CoreState.running:

        async def _refresh_when_started(_event: object) -> None:
            await coordinator.async_request_refresh()

        entry.async_on_unload(
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _refresh_when_started)
        )
    # On shutdown only save; a short restart keeps the tuned curve (see KEEP_ON_RESTART).
    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, coordinator.async_on_stop)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TuneConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_on_unload()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: TuneConfigEntry) -> None:
    """Remove stored learning data when the integration is removed."""
    from homeassistant.helpers.storage import Store

    from .const import DOMAIN, STORAGE_VERSION

    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
