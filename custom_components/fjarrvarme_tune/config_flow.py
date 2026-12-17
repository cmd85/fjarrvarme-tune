"""Installationsguide och inställningar."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

from .const import (
    CONF_CURVE,
    CONF_CURVE_WARM,
    CONF_LOG_ONLY,
    CONF_OUTDOOR,
    CONF_PV,
    CONF_SETPOINT,
    CONF_WEATHER,
    CONF_ZONE_DOWN,
    CONF_ZONE_UP,
    DEFAULT_ENTITIES,
    DEFAULT_OPTIONS,
    DOMAIN,
    OPT_AUTHORITY_MAX,
    OPT_DOWN_MAX_STEPS,
    OPT_DOWN_MAX_OFFSET,
    OPT_FOLLOW_SETPOINT,
    OPT_GAIN_FF,
    OPT_LEAD_AUTO,
    OPT_LEAD_HOURS,
    OPT_LEAD_MAX,
    OPT_MAE_LIMIT,
    OPT_SUN_GAIN,
    OPT_TARGET,
    OPT_UP_MIN_OFFSET,
    OPT_WEIGHT_DOWN,
    OPT_WIND_COEF,
)

SENSOR = EntitySelectorConfig(domain="sensor")
SENSORS = EntitySelectorConfig(domain="sensor", multiple=True)
NUMBER = EntitySelectorConfig(domain="number")
WEATHERS = EntitySelectorConfig(domain="weather", multiple=True)


def _user_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_OUTDOOR): EntitySelector(SENSOR),
            vol.Required(CONF_ZONE_DOWN): EntitySelector(SENSORS),
            vol.Required(CONF_ZONE_UP): EntitySelector(SENSORS),
            vol.Optional(CONF_LOG_ONLY): EntitySelector(SENSORS),
            vol.Required(CONF_WEATHER): EntitySelector(WEATHERS),
            vol.Required(CONF_CURVE): EntitySelector(NUMBER),
            vol.Optional(CONF_CURVE_WARM): EntitySelector(NUMBER),
            vol.Optional(CONF_SETPOINT): EntitySelector(NUMBER),
            vol.Optional(CONF_PV): EntitySelector(SENSOR),
        }
    )


def _box(minimum: float, maximum: float, step: float, unit: str | None = None) -> NumberSelector:
    config = NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=NumberSelectorMode.BOX
    )
    if unit is not None:  # None är inte en giltig enhet för selektorn
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


class FjarrvarmeTuneConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors: dict[str, str] = {}
        if user_input is not None:
            for key in (CONF_CURVE, CONF_OUTDOOR):
                if self.hass.states.get(user_input[key]) is None:
                    errors[key] = "entity_not_found"
            if not errors:
                return self.async_create_entry(title="Fjärrvärme Tune", data=user_input)
        suggested = user_input or {k: v for k, v in DEFAULT_ENTITIES.items() if self._exists(v)}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_user_schema(), suggested),
            errors=errors,
        )

    def _exists(self, value: Any) -> bool:
        items = value if isinstance(value, list) else [value]
        return all(self.hass.states.get(item) is not None for item in items)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return TuneOptionsFlow()


class TuneOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(OPT_FOLLOW_SETPOINT): BooleanSelector(),
                vol.Required(OPT_TARGET): _box(15, 25, 0.5, "°C"),
                vol.Required(OPT_UP_MIN_OFFSET): _box(0, 3, 0.1, "°C"),
                vol.Required(OPT_DOWN_MAX_OFFSET): _box(0.5, 5, 0.1, "°C"),
                vol.Required(OPT_WEIGHT_DOWN): _box(0, 1, 0.05),
                vol.Required(OPT_AUTHORITY_MAX): _box(1, 8, 1, "steg"),
                vol.Required(OPT_DOWN_MAX_STEPS): _box(0, 8, 1, "steg"),
                vol.Required(OPT_LEAD_AUTO): BooleanSelector(),
                vol.Required(OPT_LEAD_HOURS): _box(1, 12, 0.5, "h"),
                vol.Required(OPT_LEAD_MAX): _box(4, 12, 4, "h"),
                vol.Required(OPT_MAE_LIMIT): _box(0.3, 2, 0.1, "°C"),
                vol.Required(OPT_GAIN_FF): _box(0, 1, 0.05),
                vol.Required(OPT_WIND_COEF): _box(0, 0.5, 0.01),
                vol.Required(OPT_SUN_GAIN): _box(0, 6, 0.1, "°C"),
            }
        )
        return self.async_show_form(
            step_id="init", data_schema=self.add_suggested_values_to_schema(schema, current)
        )
