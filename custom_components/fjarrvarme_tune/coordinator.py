"""Coordinator: reads sensors and forecasts, runs the control logic and writes to the curve."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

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
    DEFAULT_OPTIONS,
    DOMAIN,
    FORECAST_REFRESH,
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
    KEEP_ON_RESTART,
    STALE_RESTORE_AFTER,
    STORAGE_VERSION,
    RETRY_FIRST,
    UPDATE_INTERVAL,
    VERIFY_AFTER,
    WRITE_TIMEOUT,
)
from .engine import Controller, Decision, ForecastPoint, Inputs, Params, Recorder

_LOGGER = logging.getLogger(__name__)

type TuneConfigEntry = ConfigEntry[TuneCoordinator]

WIND_TO_MS = {"m/s": 1.0, "km/h": 1 / 3.6, "mph": 0.44704, "kn": 0.514444, "ft/s": 0.3048}
TOLERANCE = 0.05


def _to_float(state: Any) -> float | None:
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


class TuneCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Runs one control cycle every five minutes."""

    config_entry: TuneConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TuneConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=UPDATE_INTERVAL, config_entry=entry
        )
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.controller = Controller(self._params(21.0))
        self.recorder = Recorder()
        self.enabled = True
        self.shadow = True  # shadow mode is the default
        self.baseline_curve: float | None = None
        self.baseline_warm: float | None = None
        self._restore_on_start = False
        self.pv_peak: float = 0.0
        self.last_decision: Decision | None = None
        self.status = "starting"
        self.error_text: str | None = None
        self._forecasts: dict[str, list[ForecastPoint]] = {}
        self._forecast_time: datetime | None = None
        self._pending: dict[str, Any] | None = None
        self._missing_since: datetime | None = None
        self._retries = 0
        self._lock = asyncio.Lock()

    # -- configuration ------------------------------------------------------
    @property
    def _cfg(self) -> dict[str, Any]:
        return self.config_entry.data

    def _opt(self, key: str) -> Any:
        return self.config_entry.options.get(key, DEFAULT_OPTIONS[key])

    def _target(self) -> float:
        if self._opt(OPT_FOLLOW_SETPOINT):
            value = self._num(self._cfg.get(CONF_SETPOINT))
            if value is not None:
                return value
        return float(self._opt(OPT_TARGET))

    def _params(self, target: float) -> Params:
        return Params(
            target=target,
            up_min=target - float(self._opt(OPT_UP_MIN_OFFSET)),
            down_max=target + float(self._opt(OPT_DOWN_MAX_OFFSET)),
            weight_down=float(self._opt(OPT_WEIGHT_DOWN)),
            authority_max=int(self._opt(OPT_AUTHORITY_MAX)),
            down_max_steps=int(self._opt(OPT_DOWN_MAX_STEPS)),
            lead_hours=float(self._opt(OPT_LEAD_HOURS)),
            lead_auto=bool(self._opt(OPT_LEAD_AUTO)),
            lead_max=float(self._opt(OPT_LEAD_MAX)),
            mae_limit=float(self._opt(OPT_MAE_LIMIT)),
            gain_ff=float(self._opt(OPT_GAIN_FF)),
            wind_coef=float(self._opt(OPT_WIND_COEF)),
            sun_gain=float(self._opt(OPT_SUN_GAIN)),
        )

    # -- helpers -----------------------------------------------------------
    def _num(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        return _to_float(self.hass.states.get(entity_id))

    def _avg(self, entity_ids: list[str]) -> float | None:
        values = [v for v in (self._num(e) for e in entity_ids) if v is not None]
        return sum(values) / len(values) if values else None

    # -- persistence ---------------------------------------------------------
    async def async_setup(self) -> None:
        data = await self._store.async_load() or {}
        self.enabled = data.get("enabled", True)
        self.shadow = data.get("shadow", True)
        self.baseline_curve = data.get("baseline_curve")
        self.baseline_warm = data.get("baseline_warm")
        self.pv_peak = float(data.get("pv_peak", 0.0))
        self.controller.load(data.get("controller", {}))
        self.recorder.load(data.get("recorder", {}))
        # Short restart: keep the tuned curve. Longer gap (or unknown): go back to the base curve
        # on the first cycle, because the plan the curve was based on is stale.
        last_seen = dt_util.parse_datetime(data.get("last_seen") or "")
        gap_ok = last_seen is not None and dt_util.utcnow() - last_seen <= KEEP_ON_RESTART
        self._restore_on_start = self.controller.delta != 0 and not gap_ok
        if self.controller.delta != 0:
            _LOGGER.info(
                "Restart: %s",
                "keeping the tuned curve (short gap)"
                if gap_ok
                else "gap longer than 10 minutes, the base curve will be restored",
            )
        await self._init_baseline()

    def _payload(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "shadow": self.shadow,
            "last_seen": dt_util.utcnow().isoformat(),
            "baseline_curve": self.baseline_curve,
            "baseline_warm": self.baseline_warm,
            "pv_peak": self.pv_peak,
            "controller": self.controller.to_dict(),
            "recorder": self.recorder.to_dict(),
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._payload, 30)

    async def async_save_now(self) -> None:
        await self._store.async_save(self._payload())

    async def _init_baseline(self) -> None:
        """Store the user's own curve (the base curve) the first time we see it."""
        if self.baseline_curve is None:
            value = self._num(self._cfg[CONF_CURVE])
            if value is not None:
                self.baseline_curve = value
                _LOGGER.info("Base curve (minus12) saved: %s", value)
        if self.baseline_warm is None:
            self.baseline_warm = self._num(self._cfg.get(CONF_CURVE_WARM))
        self._save()

    # -- weather --------------------------------------------------------------
    async def _fetch_forecasts(self, now: datetime) -> dict[str, list[ForecastPoint]]:
        if self._forecast_time and now - self._forecast_time < FORECAST_REFRESH:
            return self._forecasts
        result: dict[str, list[ForecastPoint]] = {}
        for entity_id in self._cfg[CONF_WEATHER]:
            state = self.hass.states.get(entity_id)
            unit = (state.attributes.get("wind_speed_unit") if state else None) or "km/h"
            factor = WIND_TO_MS.get(unit, 1 / 3.6)
            try:
                async with asyncio.timeout(20):
                    response = await self.hass.services.async_call(
                        "weather",
                        "get_forecasts",
                        {"type": "hourly"},
                        target={"entity_id": entity_id},
                        blocking=True,
                        return_response=True,
                    )
            except Exception as err:  # noqa: BLE001 - one failing source must not stop the others
                _LOGGER.warning("Could not fetch forecast from %s: %s", entity_id, err)
                if entity_id in self._forecasts:
                    result[entity_id] = self._forecasts[entity_id]
                continue
            points: list[ForecastPoint] = []
            for item in (response or {}).get(entity_id, {}).get("forecast", []):
                when = dt_util.parse_datetime(str(item.get("datetime")))
                temp = item.get("temperature")
                if when is None or temp is None:
                    continue
                if when.tzinfo is None:
                    when = when.replace(tzinfo=dt_util.UTC)
                if when < now - timedelta(hours=2):
                    continue
                wind = item.get("wind_speed")
                points.append(
                    ForecastPoint(
                        when,
                        float(temp),
                        float(wind) * factor if wind is not None else None,
                        float(item["cloud_coverage"])
                        if item.get("cloud_coverage") is not None
                        else None,
                    )
                )
            points.sort(key=lambda p: p.time)
            result[entity_id] = points
        if result:
            self._forecasts = result
            complete = all(result.get(e) for e in self._cfg[CONF_WEATHER])
            # If a source is missing (e.g. right after a restart) we try again in a minute.
            self._forecast_time = now if complete else now - FORECAST_REFRESH + timedelta(minutes=1)
        return self._forecasts

    def _pv_ratio(self) -> float | None:
        entity_id = self._cfg.get(CONF_PV)
        value = self._num(entity_id)
        if value is None:
            return None
        self.pv_peak = max(self.pv_peak * 0.9999, value)  # slowly forgets old peaks
        if self.pv_peak < 0.2:
            return None
        return max(0.0, min(1.0, value / self.pv_peak))

    # -- writing ----------------------------------------------------------
    async def _write_curve(self, value: float) -> bool:
        try:
            async with asyncio.timeout(WRITE_TIMEOUT):
                await self.hass.services.async_call(
                    "number",
                    "set_value",
                    {"entity_id": self._cfg[CONF_CURVE], "value": value},
                    blocking=True,
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not write %s to the curve: %s", value, err)
            return False
        return True

    async def async_restore_baseline(self) -> bool:
        """Write back the user's base curve. Returns True if the curve is now the base curve."""
        if self.baseline_curve is None:
            return True
        current = self._num(self._cfg[CONF_CURVE])
        ok = True
        if current is None or abs(current - self.baseline_curve) > TOLERANCE:
            ok = await self._write_curve(self.baseline_curve)
            if ok:
                self._pending = {
                    "expected": self.baseline_curve,
                    "at": dt_util.utcnow(),
                    "retries": 0,
                }
        if ok:
            self.controller.committed(0, dt_util.utcnow())
            self.controller.integral = 0.0
            self.controller.last_write = None
            self._save()
        return ok

    # -- control cycle ----------------------------------------------------------
    async def _async_update_data(self) -> dict[str, Any]:
        async with self._lock:
            return await self._cycle()

    async def _cycle(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        target = self._target()
        self.controller.params = self._params(target)
        if self.baseline_curve is None:
            await self._init_baseline()
        if self._restore_on_start and await self.async_restore_baseline():
            self._restore_on_start = False

        current = self._num(self._cfg[CONF_CURVE])
        down = self._avg(self._cfg[CONF_ZONE_DOWN])
        up = self._avg(self._cfg[CONF_ZONE_UP])
        outdoor = self._num(self._cfg[CONF_OUTDOOR])
        forecasts = await self._fetch_forecasts(now)

        await self._handle_pending_and_external(now, current)

        live = self.enabled and not self.shadow
        # Outside live mode the curve must be the user's own (e.g. if the plugin was turned off
        # while Home Assistant was down).
        if not live and self.controller.delta != 0 and self._pending is None:
            await self.async_restore_baseline()
            current = self._num(self._cfg[CONF_CURVE])
        decision: Decision
        if self.baseline_curve is None or current is None:
            decision = Decision("inputs_missing", "The curve (minus12) cannot be read.")
        else:
            inp = Inputs(
                now=now,
                outdoor=outdoor,
                zone_down=down,
                zone_up=up,
                forecasts=forecasts,
                lat=self.hass.config.latitude,
                lon=self.hass.config.longitude,
                curve_baseline=self.baseline_curve,
                curve_warm=self.baseline_warm if self.baseline_warm is not None else 15.0,
                curve_current=current,
                pv_ratio=self._pv_ratio(),
                shadow=not live,
            )
            note = self.controller.adapt_lead(now, self.recorder.accuracy())
            if note:
                _LOGGER.info(note)
            decision = self.controller.step(inp)
            self.controller.evaluate_day(now, shadow=not live)

        # Only write if everything is in order
        if live and decision.write and decision.new_value is not None and self._pending is None:
            if await self._write_curve(decision.new_value):
                self.controller.committed(int(round(decision.new_value - self.baseline_curve)), now)
                self._pending = {"expected": decision.new_value, "at": now, "retries": 0}
                _LOGGER.info(
                    "Curve (minus12) set to %s: %s", decision.new_value, decision.reason
                )
            else:
                decision.reason += " The write failed."

        await self._failsafe(now, decision, live)

        if not self.enabled:
            self.status = "disabled"
        elif self.error_text:
            self.status = "error"
        else:
            self.status = decision.status
        self.last_decision = decision
        self._schedule_retry(decision, outdoor, down, up, forecasts)
        self.recorder.sample(now, outdoor, current, up, down)
        self.recorder.predict(now, decision.long_plan)
        self._save()
        return self._snapshot(now, decision, current, down, up, outdoor, target)

    def _schedule_retry(
        self,
        decision: Decision,
        outdoor: float | None,
        down: float | None,
        up: float | None,
        forecasts: dict[str, list[ForecastPoint]],
    ) -> None:
        """Refresh more often (30 s, then ever less often) until all inputs exist, otherwise every 5 minutes."""
        missing = (
            decision.status == "inputs_missing"
            or outdoor is None
            or down is None
            or up is None
            or not any(forecasts.values())
        )
        if not missing:
            self._retries = 0
            self.update_interval = UPDATE_INTERVAL
            return
        step = RETRY_FIRST * (2 ** min(self._retries, 4))
        self._retries += 1
        self.update_interval = min(step, UPDATE_INTERVAL)

    async def _handle_pending_and_external(self, now: datetime, current: float | None) -> None:
        if current is None:
            return
        if self._pending is not None:
            expected = self._pending["expected"]
            if abs(current - expected) <= TOLERANCE:
                self._pending = None
            elif now - self._pending["at"] >= VERIFY_AFTER:
                if self._pending["retries"] < 1:
                    self._pending["retries"] += 1
                    self._pending["at"] = now
                    await self._write_curve(expected)
                else:
                    self._pending = None
                    self.shadow = True
                    self.error_text = (
                        f"The curve did not become {expected:g} after two attempts. "
                        "The plugin has gone back to shadow mode."
                    )
                    persistent_notification.async_create(
                        self.hass,
                        self.error_text,
                        title="Fjärrvärme Tune",
                        notification_id=f"{DOMAIN}_write_failed",
                    )
            return
        # Did the user change the curve themselves? Then the new value becomes the base curve.
        expected = (self.baseline_curve or current) + self.controller.delta
        if self.baseline_curve is not None and abs(current - expected) > TOLERANCE:
            _LOGGER.info(
                "The curve was changed outside the plugin (%s -> %s). The new value becomes the base curve.",
                expected,
                current,
            )
            self.baseline_curve = current
            self.controller.delta = 0
            self.controller.integral = 0.0

    async def _failsafe(self, now: datetime, decision: Decision, live: bool) -> None:
        """If inputs are missing for long, the base curve is restored."""
        if decision.status == "inputs_missing":
            self._missing_since = self._missing_since or now
            if (
                live
                and self.controller.delta != 0
                and now - self._missing_since >= STALE_RESTORE_AFTER
            ):
                _LOGGER.warning("Inputs missing for over an hour: restoring the base curve.")
                await self.async_restore_baseline()
        else:
            self._missing_since = None

    def _snapshot(
        self,
        now: datetime,
        d: Decision,
        current: float | None,
        down: float | None,
        up: float | None,
        outdoor: float | None,
        target: float,
    ) -> dict[str, Any]:
        stats = {
            name: {
                "bias": round(s.bias, 2),
                "mae": round(s.mae, 2) if s.mae is not None else None,
                "n": s.n,
            }
            for name, s in self.controller.stats.items()
        }
        log_only = {e: self._num(e) for e in self._cfg.get(CONF_LOG_ONLY, [])}
        return {
            "status": self.status,
            "reason": self.error_text or d.reason,
            "control": d.control,
            "target": target,
            "down": down,
            "up": up,
            "outdoor": outdoor,
            "gap": d.gap,
            "imbalance": d.imbalance,
            "current_curve": current,
            "baseline_curve": self.baseline_curve,
            "recommended": d.recommended,
            "delta": d.delta,
            "shift_supply": d.shift_supply,
            "future_eff": d.outdoor_future_eff,
            "authority": d.authority if d.authority else self.controller.authority,
            "blocked_by": d.blocked_by,
            "plan": d.plan,
            "long_plan": d.long_plan,
            "plan_changes": d.plan_changes,
            "history": self.recorder.series(),
            "forecast_accuracy": self.recorder.accuracy(),
            "lead_hours": self.controller.lead(),
            "lead_good": self.controller.lead_good,
            "lead_auto": self.controller.params.lead_auto,
            "stats": stats,
            "log_only": log_only,
            "last_write": self.controller.last_write.isoformat()
            if self.controller.last_write
            else None,
            "updated": now.isoformat(),
        }

    # -- lifecycle ----------------------------------------------------------
    async def async_set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.error_text = None
        if not enabled:
            await self.async_restore_baseline()
        self._save()
        await self.async_request_refresh()

    async def async_set_shadow(self, shadow: bool) -> None:
        self.shadow = shadow
        self.error_text = None
        if shadow:
            await self.async_restore_baseline()
        self._save()
        await self.async_request_refresh()

    async def async_forget_learned(self) -> None:
        self.controller.forget_learned()
        self._save()
        await self.async_request_refresh()

    async def async_on_stop(self, _event: Event | None = None) -> None:
        """Home Assistant is shutting down: only save, the tuned curve is kept for a short restart.

        On the next start the base curve is restored if the gap was longer than KEEP_ON_RESTART.
        """
        await self.async_save_now()

    async def async_on_unload(self) -> None:
        """The integration is unloaded or removed: leave the curve as the user had it."""
        if self.controller.delta != 0:
            await self.async_restore_baseline()
        await self.async_save_now()

    async def async_remove_data(self) -> None:
        await self._store.async_remove()
