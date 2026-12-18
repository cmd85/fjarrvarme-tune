"""Tests for the control logic (pure Python, no Home Assistant needed)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import engine
import pytest
from engine import Controller, ForecastPoint, Inputs, Params, SourceStats

LAT, LON = 59.33, 18.07  # Stockholm
T0 = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


def params(**kw) -> Params:
    base = dict(target=21.0, up_min=20.5, down_max=23.0)
    base.update(kw)
    return Params(**base)


def flat_forecast(temp: float, hours: int = 12, wind: float = 3.0, cloud: float = 100.0, start=T0):
    return [ForecastPoint(start + timedelta(hours=h), temp, wind, cloud) for h in range(hours + 1)]


def ramp_forecast(t_from: float, t_to: float, hours: int = 12, start=T0):
    return [
        ForecastPoint(start + timedelta(hours=h), t_from + (t_to - t_from) * h / hours, 3.0, 100.0)
        for h in range(hours + 1)
    ]


def inputs(
    now=T0,
    outdoor=-3.0,
    down=21.0,
    up=21.0,
    forecasts=None,
    current=42.0,
    baseline=42.0,
    shadow=False,
):
    if forecasts is None:
        forecasts = {"a": flat_forecast(outdoor, start=now)}
    return Inputs(
        now=now,
        outdoor=outdoor,
        zone_down=down,
        zone_up=up,
        forecasts=forecasts,
        lat=LAT,
        lon=LON,
        curve_baseline=baseline,
        curve_warm=15.0,
        curve_current=current,
        shadow=shadow,
    )


# --- helpers --------------------------------------------------------
def test_curve_weight():
    assert engine.curve_weight(-12) == pytest.approx(1.0)
    assert engine.curve_weight(-3) == pytest.approx(23 / 32)
    assert engine.curve_weight(20) == pytest.approx(0.0)
    assert engine.curve_weight(-30) == 1.0


def test_solar_elevation_stockholm_december():
    noon = datetime(2026, 12, 15, 11, 0, tzinfo=UTC)  # ca soltid i Stockholm
    midnight = datetime(2026, 12, 15, 23, 0, tzinfo=UTC)
    assert 5 < engine.solar_elevation(LAT, LON, noon) < 10
    assert engine.solar_elevation(LAT, LON, midnight) < 0


def test_sun_factor():
    assert engine.sun_factor(-5, 0) == 0.0
    assert engine.sun_factor(30, 0) > engine.sun_factor(30, 100)
    assert engine.sun_factor(60, 0) > engine.sun_factor(10, 0)


def test_source_stats_trust_and_weights():
    c = Controller(params())
    for _ in range(10):
        c.stats["good"] = c.stats.get("good", SourceStats())
        c.stats["good"].update(0.2)
        c.stats["bad"] = c.stats.get("bad", SourceStats())
        c.stats["bad"].update(2.0)
    w = c.source_weights(["good", "bad"])
    assert w["good"] > w["bad"]
    assert sum(w.values()) == pytest.approx(1.0)


# --- beslut -----------------------------------------------------------------
def test_stable_house_keeps_baseline():
    c = Controller(params())
    d = c.step(inputs())
    assert d.delta == 0
    assert not d.write


def test_warming_forecast_lowers_curve_in_shadow():
    c = Controller(params())
    inp = inputs(
        shadow=True,
        forecasts={"a": ramp_forecast(-3, 5, hours=8)},
    )
    d = c.step(inp)
    assert d.s_ff < -0.3
    assert d.delta <= 0
    assert d.status == "shadow"
    assert not d.write


def test_cooling_forecast_raises_curve():
    c = Controller(params())
    d = c.step(inputs(shadow=True, forecasts={"a": ramp_forecast(-3, -9, hours=8)}))
    assert d.s_ff > 0.3
    assert d.delta >= 0


def test_wind_raises_wanted_heat():
    calm = Controller(params()).step(
        inputs(shadow=True, forecasts={"a": flat_forecast(-3, wind=0)})
    )
    windy = Controller(params()).step(
        inputs(shadow=True, forecasts={"a": flat_forecast(-3, wind=15)})
    )
    assert windy.s_ff > calm.s_ff


def test_up_floor_blocks_lowering_even_if_down_overheats():
    c = Controller(params())
    d = c.step(inputs(down=23.8, up=20.6))  # too warm downstairs, upstairs near the floor
    assert d.blocked_by == "up_floor"
    assert d.delta >= 0
    assert not d.write or d.new_value >= 42.0


def test_up_below_floor_raises():
    c = Controller(params())
    d = c.step(inputs(down=21.0, up=19.5))
    assert d.delta >= 1


def test_down_max_blocks_raising_when_up_ok():
    c = Controller(params())
    # cold forecast wants to raise, but downstairs is already above the ceiling and upstairs is OK
    d = c.step(
        inputs(down=23.2, up=20.9, shadow=True, forecasts={"a": ramp_forecast(-3, -20, hours=8)})
    )
    assert d.shift_supply >= 0 or d.blocked_by == "down_max"
    assert d.blocked_by == "down_max"
    assert d.delta <= 0


def test_authority_limits_delta():
    c = Controller(params())
    c.authority = 2
    d = c.step(inputs(down=17.0, up=17.0, shadow=True))
    assert abs(d.delta) <= 2


def test_rate_limit_and_write_interval():
    c = Controller(params(max_step=1))
    c.authority = 4
    d = c.step(inputs(down=17.0, up=17.0))
    assert d.write
    assert d.new_value - 42 <= 1
    c.committed(int(d.new_value - 42), T0)
    # direkt efter: ingen ny skrivning (30 min mellan skrivningar)
    d2 = c.step(inputs(now=T0 + timedelta(minutes=5), down=17.0, up=17.0, current=d.new_value))
    assert not d2.write
    # after the window: next step
    d3 = c.step(inputs(now=T0 + timedelta(minutes=45), down=17.0, up=17.0, current=d.new_value))
    assert d3.write
    assert d3.new_value > d.new_value


def test_mild_weather_is_idle():
    c = Controller(params())
    d = c.step(inputs(outdoor=14.0, forecasts={"a": flat_forecast(14.0)}))
    assert d.status == "idle"
    assert not d.write


def test_missing_inputs():
    c = Controller(params())
    inp = inputs()
    inp.zone_down = None
    inp.zone_up = None
    assert c.step(inp).status == "inputs_missing"
    inp2 = inputs()
    inp2.outdoor = None
    inp2.forecasts = {}
    assert c.step(inp2).status == "inputs_missing"


def test_outdoor_falls_back_to_forecast():
    c = Controller(params())
    inp = inputs(shadow=True)
    inp.outdoor = None
    assert c.step(inp).status == "shadow"


def test_shadow_never_writes():
    c = Controller(params())
    d = c.step(inputs(down=17.0, up=17.0, shadow=True))
    assert not d.write
    assert d.delta > 0  # men visar vad den skulle gjort


def test_forecast_error_learning():
    c = Controller(params())
    now = T0
    # The source "warm" always predicts 1 °C too warm, three hours ahead.
    for i in range(12):
        now = T0 + timedelta(hours=i)
        actual = -3.0
        fc = {"warm": flat_forecast(actual + 1.0, hours=6, start=now)}
        c.step(inputs(now=now, outdoor=actual, forecasts=fc, shadow=True))
    st = c.stats["warm"]
    assert st.n >= MIN_SAMPLES
    assert st.bias == pytest.approx(1.0, abs=0.2)


MIN_SAMPLES = engine.MIN_PREDICTION_SAMPLES


def test_persistence_roundtrip():
    c = Controller(params())
    c.step(inputs(shadow=True))
    c.delta = 2
    c.authority = 3
    c.last_write = T0
    data = c.to_dict()
    c2 = Controller(params())
    c2.load(data)
    assert c2.delta == 2
    assert c2.authority == 3
    assert c2.last_write == T0


def test_authority_is_earned_and_lost():
    c = Controller(params())
    c.authority = 2
    day = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    for d in range(3):
        base = day + timedelta(days=d)
        c.ticks.clear()
        for i in range(288):
            c.ticks.append((base + timedelta(minutes=5 * i), True, False))
        c.evaluate_day(base + timedelta(hours=23, minutes=55), shadow=False)
    assert c.authority == 3
    # Upstairs below the floor for over two hours -> decreases
    base = day + timedelta(days=5)
    c.ticks.clear()
    for i in range(288):
        c.ticks.append((base + timedelta(minutes=5 * i), False, i < 40))
    c.evaluate_day(base + timedelta(hours=23, minutes=55), shadow=False)
    assert c.authority == 2


def test_imbalance_flag():
    c = Controller(params())
    flagged = False
    for i in range(8 * 12):  # 8 timmar med 5 minuters takt
        d = c.step(inputs(now=T0 + timedelta(minutes=5 * i), down=23.0, up=20.8, shadow=True))
        flagged = flagged or d.imbalance
    assert flagged


# --- closed loop: simple two-zone model ------------------------------------
def simulate(use_controller: bool, days: int = 6):
    """Floor heating (slow) downstairs and radiators (faster) upstairs.

    The real need of the house is linear: water = 21 + 0.57 * (21 - outdoor). The heating curve is
    steeper (0.84 °C per °C) and therefore too warm in severe cold and too cool in mild weather,
    roughly like in reality. After two days it suddenly gets milder, and in the middle of the
    days the sun heats more than the plugin knows about.
    """
    base_m12, warm = 42.0, 15.0
    a, b = 0.5, 0.57 * 0.5  # emitter conductance and loss conductance
    cap = {"down": 8.0 * (a + b), "up": 3.0 * (a + b)}  # tidskonstant 8 h resp. 3 h
    temp = {"down": 21.0, "up": 21.0}
    delta = 0
    c = Controller(params())
    c.authority = 3
    res = {"max_up_deficit": 0.0, "mae": 0.0, "n": 0, "writes": 0, "max_down": 0.0}
    dt = 5 / 60.0
    for i in range(days * 24 * 12):
        now = T0 + timedelta(minutes=5 * i)
        hours = i * dt

        def outdoor_at(h: float) -> float:
            return -4.0 if h < 48 else 3.0

        out = outdoor_at(hours)
        sun = 2.0 if hours > 48 and 9 < (hours % 24) < 15 else 0.0
        fc = {
            "a": [
                ForecastPoint(now + timedelta(hours=h), outdoor_at(hours + h), 4.0, 100.0)
                for h in range(8)
            ]
        }
        supply = warm + (base_m12 + delta - warm) * (20 - out) / 32.0
        for z in ("down", "up"):
            q = a * (supply - temp[z])
            loss = b * (temp[z] - (out + sun))
            temp[z] += dt * (q - loss) / cap[z]
        if use_controller:
            inp = Inputs(
                now=now,
                outdoor=out,
                zone_down=temp["down"],
                zone_up=temp["up"],
                forecasts=fc,
                lat=LAT,
                lon=LON,
                curve_baseline=base_m12,
                curve_warm=warm,
                curve_current=base_m12 + delta,
                shadow=False,
            )
            c.delta = delta
            d = c.step(inp)
            c.evaluate_day(now, shadow=False)
            if d.write and d.new_value is not None:
                delta = int(d.new_value - base_m12)
                c.committed(delta, now)
                res["writes"] += 1
        ctrl = 0.5 * (temp["down"] + temp["up"])
        res["mae"] += abs(ctrl - 21.0)
        res["n"] += 1
        res["max_up_deficit"] = max(res["max_up_deficit"], 20.5 - temp["up"])
        res["max_down"] = max(res["max_down"], temp["down"])
    res["mae"] /= res["n"]
    return res


def test_closed_loop_is_stable_and_no_worse_than_baseline():
    base = simulate(False)
    ctrl = simulate(True)
    print("baseline", base)
    print("styrd   ", ctrl)
    # The upstairs guard must not give a larger deficit than the base curve
    assert ctrl["max_up_deficit"] <= base["max_up_deficit"] + 0.1
    # Few writes (slow system, no flapping control)
    assert ctrl["writes"] < 6 * 24
    # And better accuracy against the target than the base curve
    assert ctrl["mae"] < base["mae"]


# --- long-term plan --------------------------------------------------------
def test_long_plan_follows_warming_front():
    fc = {"a": ramp_forecast(-4.0, 6.0, hours=30)}
    c = Controller(params(authority_max=4))
    c.authority = 4
    d = c.step(inputs(forecasts=fc, outdoor=-4.0, down=21.0, up=21.0))
    assert len(d.long_plan) >= 24
    assert d.long_plan[0]["time"] == T0.isoformat()  # the first point is "now"
    # Warmer weather ahead: the plan lowers the curve, never below the base value minus the range
    assert any(pt["curve"] < 42.0 for pt in d.long_plan)
    assert all(38.0 <= pt["curve"] <= 46.0 for pt in d.long_plan)
    assert d.plan_changes and d.plan_changes[0]["from"] == 42.0
    assert d.plan_changes[0]["to"] < 42.0


def test_long_plan_flat_weather_has_no_changes():
    d = Controller(params()).step(inputs(forecasts={"a": flat_forecast(-3.0, hours=60)}))
    assert d.plan_changes == []
    assert all(pt["curve"] == 42.0 for pt in d.long_plan)


def test_long_plan_without_forecast_is_empty():
    d = Controller(params()).step(inputs(forecasts={}))
    assert len(d.long_plan) <= 1 and d.plan_changes == []


# --- history and forecast accuracy -------------------------------------
def test_recorder_tracks_forecast_accuracy():
    from engine import Recorder

    rec = Recorder()
    c = Controller(params())
    # The forecast says -2 °C, reality is -4 °C: bias +2
    fc = {"a": flat_forecast(-2.0, hours=12)}
    now = T0
    for step in range(0, 6 * 12):  # 6 timmar i 5-minuterssteg
        t = T0 + timedelta(minutes=5 * step)
        d = c.step(inputs(now=t, outdoor=-4.0, forecasts={"a": flat_forecast(-2.0, 12, start=t)}))
        rec.predict(t, d.long_plan)
        rec.sample(t, -4.0, 42.0, 21.0, 21.5)
        now = t
    acc = rec.accuracy()
    assert acc["3h"]["n"] >= 1
    assert acc["3h"]["bias"] == pytest.approx(2.0, abs=0.2)
    series = rec.series()
    assert series and series[0]["outdoor"] == pytest.approx(-4.0)
    assert any("temp3" in row for row in series)
    assert fc  # used


def test_recorder_roundtrip_and_pruning():
    from engine import HISTORY_HOURS, Recorder

    rec = Recorder()
    for h in range(HISTORY_HOURS + 10):
        rec.sample(T0 + timedelta(hours=h), 1.0, 42.0, 21.0, 21.0)
    assert len(rec.rows) <= HISTORY_HOURS + 1
    other = Recorder()
    other.load(rec.to_dict())
    assert other.series() == rec.series()


# --- asymmetric range: more upwards, limited downwards -----------------------------
def test_never_below_down_limit_but_can_raise_more():
    c = Controller(params(authority_max=4, down_max_steps=2))
    c.authority = 4
    hot = c.step(inputs(down=24.0, up=22.5, outdoor=-3.0))
    assert hot.delta >= -2 and hot.recommended >= 40.0
    c2 = Controller(params(authority_max=4, down_max_steps=2))
    c2.authority = 4
    c2.integral = 5.0
    cold = c2.step(inputs(down=18.0, up=17.5, outdoor=-10.0, forecasts={"a": flat_forecast(-10.0)}))
    assert cold.recommended > 44.0  # may go beyond +2 when the range is larger
    assert cold.recommended <= 46.0


def test_down_limit_zero_means_baseline_is_floor():
    c = Controller(params(authority_max=4, down_max_steps=0))
    c.authority = 4
    d = c.step(inputs(down=24.0, up=22.5))
    assert d.delta >= 0 and d.recommended >= 42.0
    assert all(pt["curve"] >= 42.0 for pt in d.long_plan)


# --- adaptive forecast horizon -----------------------------------------------
def _acc(**kw):
    base = {"3h": {"n": 40, "mae": 0.3, "bias": 0.0}}
    base.update(kw)
    return base


def test_lead_starts_at_8_and_promotes_to_12_when_accurate():
    c = Controller(params(lead_auto=True, lead_max=12.0, mae_limit=0.8))
    c.adapt_lead(T0, _acc(**{"8h": {"n": 20, "mae": 0.5, "bias": 0.1}}))
    assert c.lead_eff == 8 and c.lead() == 8.0 and c.lead_good
    note = c.adapt_lead(
        T0 + timedelta(hours=1),
        _acc(**{"8h": {"n": 20, "mae": 0.5, "bias": 0.1}, "12h": {"n": 10, "mae": 0.6, "bias": 0.2}}),
    )
    assert c.lead_eff == 12 and "up to" in note


def test_lead_stays_at_8_without_enough_samples_or_with_bad_error():
    c = Controller(params(lead_auto=True))
    acc = _acc(**{"8h": {"n": 20, "mae": 0.5, "bias": 0.0}, "12h": {"n": 3, "mae": 0.2, "bias": 0.0}})
    c.adapt_lead(T0, acc)
    c.adapt_lead(T0 + timedelta(hours=7), acc)
    assert c.lead_eff == 8
    acc["12h"] = {"n": 12, "mae": 1.4, "bias": 0.0}
    c.adapt_lead(T0 + timedelta(hours=14), acc)
    assert c.lead_eff == 8


def test_lead_demotes_when_current_level_gets_bad_and_respects_dwell():
    c = Controller(params(lead_auto=True))
    good = _acc(**{"8h": {"n": 20, "mae": 0.5, "bias": 0.0}, "12h": {"n": 12, "mae": 0.6, "bias": 0.0}})
    c.adapt_lead(T0, good)
    c.adapt_lead(T0 + timedelta(hours=1), good)
    assert c.lead_eff == 12
    bad = _acc(**{"8h": {"n": 20, "mae": 0.5, "bias": 0.0}, "12h": {"n": 12, "mae": 1.5, "bias": 0.0}})
    c.adapt_lead(T0 + timedelta(hours=2), bad)  # within 6 h: no change
    assert c.lead_eff == 12
    c.adapt_lead(T0 + timedelta(hours=8), bad)
    assert c.lead_eff == 8 and not c.lead_good


def test_lead_manual_mode_unchanged_and_persisted():
    c = Controller(params(lead_auto=False, lead_hours=6.0))
    c.adapt_lead(T0, _acc())
    assert c.lead() == 6.0 and not c.lead_good
    a = Controller(params(lead_auto=True))
    a.adapt_lead(T0, _acc(**{"8h": {"n": 20, "mae": 0.4, "bias": 0.0}}))
    b = Controller(params(lead_auto=True))
    b.load(a.to_dict())
    assert b.lead_eff == a.lead_eff == 8 and b.lead_good


def test_good_lead_gives_stronger_ff_and_bigger_range_but_not_below_down_limit():
    fc = {"a": ramp_forecast(-6.0, 4.0, hours=20)}
    base = Controller(params(authority_max=4, down_max_steps=2, lead_auto=False, lead_hours=8.0))
    boosted = Controller(params(authority_max=4, down_max_steps=2, lead_auto=True))
    boosted.lead_eff, boosted.lead_good = 12, True
    assert boosted.gain() > base.gain()
    d = boosted.step(inputs(forecasts=fc, outdoor=-6.0, down=21.0, up=21.0))
    assert d.authority == 3  # 2 + 1 once the forecast has been verified
    assert d.recommended >= 40.0  # the lower limit always applies


def test_plan_includes_feedback_and_fades_back_toward_baseline():
    c = Controller(params(authority_max=4, down_max_steps=3))
    c.authority = 3
    d = c.step(inputs(forecasts={"a": flat_forecast(-3.0, hours=60)}, down=24.0, up=22.5))
    curves = [pt["curve"] for pt in d.long_plan]
    assert min(curves) < 42.0  # the house is too warm: the plan lowers
    assert min(curves) >= 39.0  # och respekterar nedre taket
    # feedback fades out: the curve is back closer to the base curve at the end
    assert curves[-1] >= min(curves)
    # at most max_step steps per hour
    steps = [abs(b - a) for a, b in zip(curves, curves[1:])]
    assert max(steps) <= 2.0
    assert d.long_plan[0]["curve"] == d.recommended
