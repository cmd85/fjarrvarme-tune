"""Constants for Fjärrvärme Tune."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "fjarrvarme_tune"
PLATFORMS = ["sensor", "binary_sensor", "switch", "button"]

# Konfiguration (config entry data)
CONF_OUTDOOR = "outdoor_sensor"
CONF_ZONE_DOWN = "zone_down"
CONF_ZONE_UP = "zone_up"
CONF_LOG_ONLY = "log_only"
CONF_WEATHER = "weather"
CONF_CURVE = "curve_number"
CONF_CURVE_WARM = "curve_warm_number"
CONF_SETPOINT = "setpoint_number"
CONF_PV = "pv_sensor"

# Options (config entry options)
OPT_FOLLOW_SETPOINT = "follow_setpoint"
OPT_TARGET = "target"
OPT_UP_MIN_OFFSET = "up_min_offset"
OPT_DOWN_MAX_OFFSET = "down_max_offset"
OPT_AUTHORITY_MAX = "authority_max"
OPT_DOWN_MAX_STEPS = "down_max_steps"
OPT_WEIGHT_DOWN = "weight_down"
OPT_LEAD_HOURS = "lead_hours"
OPT_LEAD_AUTO = "lead_auto"
OPT_LEAD_MAX = "lead_max"
OPT_MAE_LIMIT = "mae_limit"
OPT_GAIN_FF = "gain_ff"
OPT_WIND_COEF = "wind_coef"
OPT_SUN_GAIN = "sun_gain"

DEFAULT_OPTIONS = {
    OPT_FOLLOW_SETPOINT: True,
    OPT_TARGET: 21.0,
    OPT_UP_MIN_OFFSET: 0.5,
    OPT_DOWN_MAX_OFFSET: 2.0,
    OPT_AUTHORITY_MAX: 4,
    OPT_DOWN_MAX_STEPS: 2,
    OPT_WEIGHT_DOWN: 0.5,
    OPT_LEAD_HOURS: 8.0,
    OPT_LEAD_AUTO: True,
    OPT_LEAD_MAX: 12.0,
    OPT_MAE_LIMIT: 0.8,
    OPT_GAIN_FF: 0.5,
    OPT_WIND_COEF: 0.12,
    OPT_SUN_GAIN: 3.0,
}

# Suggestions in the setup flow (matched to this house's entities, can be changed)
DEFAULT_ENTITIES = {
    CONF_OUTDOOR: "sensor.tallrisgatan_14_outdoor_temperature_sensor",
    CONF_ZONE_DOWN: ["sensor.smoke_sensor_vardagsrum_temperature"],
    CONF_ZONE_UP: [
        "sensor.smoke_sensor_junis_rum_temperature",
        "sensor.smoke_sensor_albins_rum_temperature",
    ],
    CONF_LOG_ONLY: ["sensor.smoke_sensor_sovrum_temperature"],
    CONF_WEATHER: ["weather.forecast_hem", "weather.smhi_home"],
    CONF_CURVE: "number.tallrisgatan_14_outdoorreduction_minus12",
    CONF_CURVE_WARM: "number.tallrisgatan_14_outdoorreduction_plus20",
    CONF_SETPOINT: "number.tallrisgatan_14_comfort_room_temperature",
}

UPDATE_INTERVAL = timedelta(minutes=5)
RETRY_FIRST = timedelta(seconds=30)  # first retry when inputs are missing (e.g. after a restart)
FORECAST_REFRESH = timedelta(minutes=15)
VERIFY_AFTER = timedelta(minutes=10)
STALE_RESTORE_AFTER = timedelta(minutes=60)
# After a Home Assistant restart the tuned curve is kept if the plugin was last seen at most this long ago.
KEEP_ON_RESTART = timedelta(minutes=10)
WRITE_TIMEOUT = 30
STORAGE_VERSION = 1

STATUSES = ["starting", "disabled", "shadow", "active", "idle", "inputs_missing", "error"]
