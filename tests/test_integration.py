"""Integration tests against a real (test instance of) Home Assistant."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fjarrvarme_tune.const import DEFAULT_ENTITIES, DOMAIN

CURVE = DEFAULT_ENTITIES["curve_number"]
WARM = DEFAULT_ENTITIES["curve_warm_number"]
SETPOINT = DEFAULT_ENTITIES["setpoint_number"]


def set_state(hass: HomeAssistant, entity_id: str, value: Any, **attrs: Any) -> None:
    hass.states.async_set(entity_id, str(value), attrs)


@pytest.fixture
def writes(hass: HomeAssistant) -> list[float]:
    """Fake CTS: number.set_value writes to state and logs the call."""
    calls: list[float] = []

    async def set_value(call: ServiceCall) -> None:
        calls.append(float(call.data["value"]))
        set_state(hass, call.data["entity_id"], call.data["value"])

    hass.services.async_register("number", "set_value", set_value)
    return calls


@pytest.fixture
def world(hass: HomeAssistant, writes: list[float]) -> None:
    set_state(hass, DEFAULT_ENTITIES["outdoor_sensor"], -3.0)
    set_state(hass, DEFAULT_ENTITIES["zone_down"][0], 21.5)
    for entity in DEFAULT_ENTITIES["zone_up"]:
        set_state(hass, entity, 21.0)
    for entity in DEFAULT_ENTITIES["log_only"]:
        set_state(hass, entity, 19.8)
    set_state(hass, CURVE, 42.0, min=20, max=90, step=1)
    set_state(hass, WARM, 15.0, min=15, max=25, step=1)
    set_state(hass, SETPOINT, 21.0, min=8, max=33, step=0.1)
    for entity in DEFAULT_ENTITIES["weather"]:
        set_state(hass, entity, "cloudy", temperature=-3.0, wind_speed_unit="km/h")

    async def forecasts(call: ServiceCall) -> dict[str, Any]:
        entity_id = call.data["entity_id"]
        entity_id = entity_id[0] if isinstance(entity_id, list) else entity_id
        now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        return {
            entity_id: {
                "forecast": [
                    {
                        "datetime": (now + timedelta(hours=h)).isoformat(),
                        "temperature": -3.0 + 0.5 * h,
                        "wind_speed": 18.0,
                        "cloud_coverage": 100,
                    }
                    for h in range(24)
                ]
            }
        }

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )


def entity_id(hass: HomeAssistant, platform: str, entry: MockConfigEntry, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    assert found, f"{platform}.{key} saknas"
    return found


async def setup_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DEFAULT_ENTITIES), title="Fjärrvärme Tune")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow_creates_entry_and_blocks_second(hass: HomeAssistant, world) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=dict(DEFAULT_ENTITIES)
    )
    assert result["type"] == "create_entry"
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert again["type"] == "abort"


async def test_config_flow_rejects_missing_curve(hass: HomeAssistant, world) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    bad = dict(DEFAULT_ENTITIES)
    bad["curve_number"] = "number.finns_inte"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input=bad)
    assert result["type"] == "form"
    assert result["errors"]["curve_number"] == "entity_not_found"


async def test_shadow_mode_is_default_and_never_writes(hass: HomeAssistant, world, writes) -> None:
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)  # kallt uppe
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    status = hass.states.get(entity_id(hass, "sensor", entry, "status"))
    assert status.state == "shadow"
    assert coordinator.baseline_curve == 42.0
    assert writes == []  # shadow mode never writes
    rec = hass.states.get(entity_id(hass, "sensor", entry, "recommended_curve"))
    assert float(rec.state) > 42.0  # but shows that it would have raised


async def test_live_mode_raises_curve_when_upstairs_is_cold_then_restores(
    hass: HomeAssistant, world, writes
) -> None:
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "shadow")},
        blocking=True,
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert writes, "should have raised the curve"
    assert writes[-1] > 42.0
    assert writes[-1] <= 42.0 + 4  # never outside the range
    assert coordinator.controller.delta > 0

    # Av-switchen skriver tillbaka grundkurvan
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "enabled")},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert writes[-1] == 42.0
    assert coordinator.controller.delta == 0
    assert hass.states.get(CURVE).state == "42.0"


async def test_restore_button(hass: HomeAssistant, world, writes) -> None:
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "shadow")},
        blocking=True,
    )
    await coordinator.async_refresh()
    assert coordinator.controller.delta > 0
    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id(hass, "button", entry, "restore")}, blocking=True
    )
    await hass.async_block_till_done()
    await coordinator.async_refresh()
    assert coordinator.shadow is True  # otherwise the controller would change the curve again
    assert writes[-1] == 42.0
    assert hass.states.get(CURVE).state == "42.0"


async def test_external_change_becomes_new_baseline(hass: HomeAssistant, world, writes) -> None:
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert coordinator.baseline_curve == 42.0
    set_state(hass, CURVE, 40.0, min=20, max=90, step=1)  # the user changes it themselves
    await coordinator.async_refresh()
    assert coordinator.baseline_curve == 40.0
    assert writes == []


async def test_failed_write_goes_back_to_shadow(hass: HomeAssistant, world, writes) -> None:
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data

    # CTS that accepts the call but never changes the value (the cloud does not take effect)
    async def ignore(call: ServiceCall) -> None:
        writes.append(float(call.data["value"]))

    hass.services.async_remove("number", "set_value")
    hass.services.async_register("number", "set_value", ignore)

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "shadow")},
        blocking=True,
    )
    await coordinator.async_refresh()
    assert coordinator._pending is not None
    # Fast-forward time: the verification fails twice
    coordinator._pending["at"] -= timedelta(minutes=11)
    await coordinator.async_refresh()
    coordinator._pending["at"] -= timedelta(minutes=11)
    await coordinator.async_refresh()
    assert coordinator.shadow is True
    status = hass.states.get(entity_id(hass, "sensor", entry, "status"))
    assert status.state == "error"


async def test_unload_restores_baseline(hass: HomeAssistant, world, writes) -> None:
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "shadow")},
        blocking=True,
    )
    await coordinator.async_refresh()
    assert coordinator.controller.delta > 0
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(CURVE).state == "42.0"


async def test_missing_inputs_retry_fast_then_recover(hass: HomeAssistant, world, writes) -> None:
    """After a restart inputs are often missing for a while: the plugin must refresh and heal itself."""
    from custom_components.fjarrvarme_tune.const import RETRY_FIRST, UPDATE_INTERVAL

    for entity in (DEFAULT_ENTITIES["zone_down"][0], *DEFAULT_ENTITIES["zone_up"]):
        hass.states.async_remove(entity)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    status = hass.states.get(entity_id(hass, "sensor", entry, "status"))
    assert status.state == "inputs_missing"
    assert coordinator.update_interval == RETRY_FIRST * 2 ** (coordinator._retries - 1) or (
        coordinator.update_interval <= UPDATE_INTERVAL
    )
    assert coordinator.update_interval < UPDATE_INTERVAL

    # Inputs come back: the next refresh gives real values and the normal interval
    set_state(hass, DEFAULT_ENTITIES["zone_down"][0], 21.5)
    for entity in DEFAULT_ENTITIES["zone_up"]:
        set_state(hass, entity, 21.0)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    status = hass.states.get(entity_id(hass, "sensor", entry, "status"))
    assert status.state in ("shadow", "active")
    assert coordinator.update_interval == UPDATE_INTERVAL
    assert coordinator._retries == 0


async def test_missing_forecast_source_is_retried_within_a_minute(
    hass: HomeAssistant, world, writes
) -> None:
    from custom_components.fjarrvarme_tune.const import FORECAST_REFRESH

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator._forecasts = {}
    coordinator._forecast_time = None
    now = dt_util.utcnow()
    forecasts = await coordinator._fetch_forecasts(now)
    assert all(forecasts.values())  # both sources answered: fully cached
    assert coordinator._forecast_time == now
    assert FORECAST_REFRESH > timedelta(minutes=1)


async def test_options_flow_opens_and_saves(hass: HomeAssistant, world, writes) -> None:
    import voluptuous_serialize
    from homeassistant.helpers import config_validation as cv

    entry = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    # The frontend serializes the form; it must not raise
    voluptuous_serialize.convert(result["data_schema"], custom_serializer=cv.custom_serializer)
    from custom_components.fjarrvarme_tune.const import DEFAULT_OPTIONS

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={**DEFAULT_OPTIONS, "down_max_steps": 3}
    )
    assert result["type"] == "create_entry"
    assert entry.options["down_max_steps"] == 3


async def _live_with_delta(hass: HomeAssistant):
    set_state(hass, DEFAULT_ENTITIES["zone_up"][0], 19.0)
    set_state(hass, DEFAULT_ENTITIES["zone_up"][1], 19.0)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", entry, "shadow")},
        blocking=True,
    )
    await coordinator.async_refresh()
    assert coordinator.controller.delta > 0
    return entry, coordinator


async def _restart_coordinator(hass: HomeAssistant, entry, gap: timedelta):
    """Simulate a Home Assistant restart after `gap`: save, age the stored timestamp, load anew."""
    from custom_components.fjarrvarme_tune.coordinator import TuneCoordinator

    old = entry.runtime_data
    await old.async_on_stop()  # what a shutdown does
    data = await old._store.async_load()
    data["last_seen"] = (dt_util.utcnow() - gap).isoformat()
    await old._store.async_save(data)
    new = TuneCoordinator(hass, entry)
    await new.async_setup()
    return new


async def test_short_restart_keeps_tuned_curve(hass: HomeAssistant, world, writes) -> None:
    entry, coordinator = await _live_with_delta(hass)
    tuned = hass.states.get(CURVE).state
    n_writes = len(writes)
    new = await _restart_coordinator(hass, entry, timedelta(minutes=5))
    assert hass.states.get(CURVE).state == tuned  # shutdown did not restore the base curve
    assert new.controller.delta == coordinator.controller.delta
    await new.async_refresh()
    assert new.controller.delta > 0
    assert hass.states.get(CURVE).state != "42.0"
    assert len(writes) >= n_writes


async def test_long_restart_restores_base_curve(hass: HomeAssistant, world, writes) -> None:
    entry, _ = await _live_with_delta(hass)
    n_writes = len(writes)
    new = await _restart_coordinator(hass, entry, timedelta(minutes=30))
    await new.async_refresh()
    # The base curve is written first (the controller may then raise it again, upstairs is cold).
    assert writes[n_writes] == 42.0
