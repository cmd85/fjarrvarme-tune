"""Sensorer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import STATUSES
from .coordinator import TuneConfigEntry, TuneCoordinator
from .entity import TuneEntity


@dataclass(frozen=True, kw_only=True)
class TuneSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _next_change(d: dict[str, Any]) -> datetime | None:
    changes = d.get("plan_changes") or []
    if not changes:
        return None
    return datetime.fromisoformat(changes[0]["time"])


def _temp(key: str, value_key: str, *, absolute: bool = True, **kw: Any) -> TuneSensorDescription:
    return TuneSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE if absolute else None,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda d, k=value_key: d.get(k),
        **kw,
    )


SENSORS: tuple[TuneSensorDescription, ...] = (
    TuneSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUSES,
        value_fn=lambda d: d.get("status"),
        attrs_fn=lambda d: {
            "reason": d.get("reason"),
            "blocked_by": d.get("blocked_by"),
            "last_write": d.get("last_write"),
            "baseline_curve": d.get("baseline_curve"),
            "current_curve": d.get("current_curve"),
            "log_only": d.get("log_only"),
        },
    ),
    _temp("control", "control"),
    _temp("target", "target"),
    _temp("zone_down", "down"),
    _temp("zone_up", "up"),
    _temp("gap", "gap", absolute=False),
    _temp("shift_supply", "shift_supply", absolute=False),
    TuneSensorDescription(
        key="future_outdoor",
        translation_key="future_outdoor",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda d: d.get("future_eff"),
        attrs_fn=lambda d: {"plan": d.get("plan"), "forecast_sources": d.get("stats")},
    ),
    TuneSensorDescription(
        key="plan",
        translation_key="plan",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: _next_change(d),
        attrs_fn=lambda d: {
            "series": d.get("long_plan"),
            "changes": d.get("plan_changes"),
            "baseline_curve": d.get("baseline_curve"),
            "history": d.get("history"),
            "forecast_accuracy": d.get("forecast_accuracy"),
            "lead_hours": d.get("lead_hours"),
            "lead_good": d.get("lead_good"),
            "lead_auto": d.get("lead_auto"),
            "note": "Expected curve given the current situation and forecast; recalculated every cycle.",
        },
    ),
    TuneSensorDescription(
        key="recommended_curve",
        translation_key="recommended_curve",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("recommended"),
    ),
    TuneSensorDescription(
        key="delta",
        translation_key="delta",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("delta"),
    ),
    TuneSensorDescription(
        key="authority",
        translation_key="authority",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("authority"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: TuneConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(TuneSensor(coordinator, d) for d in SENSORS)


class TuneSensor(TuneEntity, SensorEntity):
    entity_description: TuneSensorDescription
    # Large lists should not fill the database
    _unrecorded_attributes = frozenset({"series", "changes", "history", "plan", "forecast_sources", "note"})

    def __init__(self, coordinator: TuneCoordinator, description: TuneSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        value = self.entity_description.value_fn(self.data)
        if isinstance(value, float):
            return round(value, 2)
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.data) if fn else None
