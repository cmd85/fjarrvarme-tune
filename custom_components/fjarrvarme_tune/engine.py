"""Styrlogik för Fjärrvärme Tune.

Ren Python utan beroenden till Home Assistant, så att allt går att testa offline.

Idé i korthet
-------------
CTS-enheten räknar ut vattentemperaturen från en värmekurva (utetemperatur ->
framledning). Kurvan har två ändpunkter: ``plus20`` (vid +20 °C ute) och
``minus12`` (vid -12 °C ute). Pluginet lämnar kurvan ifred och flyttar bara
punkten ``minus12`` ett par steg upp eller ner runt användarens grundvärde.

Ett steg på ``minus12`` ger olika stor effekt på vattentemperaturen beroende på
utetemperaturen (se :func:`curve_weight`). Därför räknar pluginet först ut hur
många grader *vatten* som önskas och översätter sedan till steg på ``minus12``.

Önskad förskjutning = framkoppling (väderprognos) + återkoppling (innetemperatur),
begränsad av skydd: värmen uppe får aldrig offras för att sänka värmen nere.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

CURVE_SPAN = 32.0  # kurvan går från +20 till -12 °C ute
MIN_PREDICTION_SAMPLES = 6
PREDICTION_HORIZON_H = 3
HISTORY_KEEP = timedelta(hours=3)
TICK_KEEP = timedelta(hours=26)


# ---------------------------------------------------------------------------
# Hjälpfunktioner
# ---------------------------------------------------------------------------
def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def curve_weight(outdoor: float) -> float:
    """Hur stor del av en ändring på ``minus12`` som slår igenom vid denna utetemperatur.

    Kurvan är en rät linje mellan (+20 °C, plus20) och (-12 °C, minus12). Ändrar man
    minus12 med d grader ändras vattnet med d * weight, där weight = (20 - T) / 32.
    """
    return clamp((20.0 - outdoor) / CURVE_SPAN, 0.0, 1.0)


def solar_elevation(lat: float, lon: float, when: datetime) -> float:
    """Solens höjd över horisonten i grader (NOAA:s förenklade formel)."""
    when = when.astimezone(UTC)
    day = when.timetuple().tm_yday
    hour = when.hour + when.minute / 60 + when.second / 3600
    g = 2 * math.pi / 365 * (day - 1 + (hour - 12) / 24)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g)
        + 0.00148 * math.sin(3 * g)
    )
    true_solar_minutes = hour * 60 + eqtime + 4 * lon
    hour_angle = math.radians(true_solar_minutes / 4 - 180)
    lat_r = math.radians(lat)
    cos_zenith = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(
        hour_angle
    )
    return 90.0 - math.degrees(math.acos(clamp(cos_zenith, -1.0, 1.0)))


def sun_factor(elevation: float, cloud_pct: float | None) -> float:
    """0..1: hur mycket solvärme som når huset (solhöjd och molnighet)."""
    if elevation <= 0:
        return 0.0
    cloud = 0.0 if cloud_pct is None else clamp(cloud_pct, 0.0, 100.0)
    return math.sin(math.radians(elevation)) * (1.0 - 0.85 * cloud / 100.0)


# ---------------------------------------------------------------------------
# Datatyper
# ---------------------------------------------------------------------------
@dataclass
class ForecastPoint:
    time: datetime  # tidszonsmedveten
    temp: float
    wind_ms: float | None = None
    cloud: float | None = None


@dataclass
class Params:
    target: float
    up_min: float
    down_max: float
    weight_down: float = 0.5
    authority_max: int = 4
    down_max_steps: int = 2  # längsta sänkning under grundkurvan (steg)
    lead_hours: float = 4.0
    lead_auto: bool = False  # välj framförhållning automatiskt efter uppmätt träffsäkerhet
    lead_max: float = 12.0
    mae_limit: float = 0.8  # högsta medelfel (°C) för att en horisont räknas som bra
    plan_hours: float = 48.0
    gain_ff: float = 0.5
    wind_coef: float = 0.12  # °C lägre "känd" utetemp per m/s vind
    sun_gain: float = 3.0  # °C högre "känd" utetemp vid full sol
    kp: float = 1.5
    ki: float = 0.5
    kd: float = 2.0
    deadband: float = 0.3
    margin: float = 0.3
    max_step: int = 2
    min_weight: float = 0.25
    min_write_minutes: float = 30.0
    imbalance_gap: float = 1.5
    imbalance_hours: float = 6.0


@dataclass
class Inputs:
    now: datetime
    outdoor: float | None
    zone_down: float | None
    zone_up: float | None
    forecasts: dict[str, list[ForecastPoint]]
    lat: float
    lon: float
    curve_baseline: float  # användarens grundvärde för minus12
    curve_warm: float  # plus20
    curve_current: float  # vad minus12 är just nu
    curve_min: float = 20.0
    curve_max: float = 90.0
    pv_ratio: float | None = None  # 0..1 om solpaneler används som solsensor
    shadow: bool = True


@dataclass
class Decision:
    status: str  # shadow | active | idle | blocked | inputs_missing
    reason: str
    shift_supply: float = 0.0  # önskad förskjutning av vattnet (°C)
    delta: int = 0  # önskad förskjutning av minus12 (steg)
    recommended: float | None = None  # önskat värde på minus12
    write: bool = False
    new_value: float | None = None
    blocked_by: str | None = None
    control: float | None = None
    target: float | None = None
    outdoor_future_eff: float | None = None
    s_ff: float = 0.0
    s_fb: float = 0.0
    authority: int = 2
    imbalance: bool = False
    gap: float | None = None
    plan: list[dict[str, Any]] = field(default_factory=list)
    long_plan: list[dict[str, Any]] = field(default_factory=list)
    plan_changes: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Historik: vad hände och hur rätt blev prognosen?
# ---------------------------------------------------------------------------
HISTORY_HOURS = 48
PREDICT_LEADS = (3, 6, 8, 12, 24)
LEAD_LADDER = (4, 8, 12)
LEAD_MIN_SAMPLES = 8
LEAD_DWELL = timedelta(hours=6)
FB_TAU_HOURS = 12.0  # antagen tid för att återkopplingen ska klinga av i planen
GAIN_BOOST = 0.4  # extra framkoppling vid verifierat bra framförhållning på 12 h


def _hour_key(when: datetime) -> str:
    return when.astimezone(UTC).replace(minute=0, second=0, microsecond=0).isoformat()


class Recorder:
    """Timvis logg: faktisk utetemp, kurva, rumstemp och vad prognosen sa i förväg."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def sample(
        self,
        now: datetime,
        outdoor: float | None,
        curve: float | None,
        up: float | None,
        down: float | None,
    ) -> None:
        row = self.rows.setdefault(_hour_key(now), {})
        if outdoor is not None:
            row["out_sum"] = row.get("out_sum", 0.0) + outdoor
            row["out_n"] = row.get("out_n", 0) + 1
        if curve is not None:
            row["curve"] = curve  # sista värdet under timmen
        if up is not None:
            row["up"] = round(up, 2)
        if down is not None:
            row["down"] = round(down, 2)
        cutoff = now - timedelta(hours=HISTORY_HOURS)
        for key in [k for k in self.rows if datetime.fromisoformat(k) < cutoff]:
            del self.rows[key]

    def predict(self, now: datetime, long_plan: list[dict[str, Any]]) -> None:
        """Spara vad prognosen och planen sa för 3 och 6 timmar framåt (första gången per timme)."""
        for entry in long_plan:
            when = datetime.fromisoformat(entry["time"])
            lead = round((when - now).total_seconds() / 3600.0)
            if lead not in PREDICT_LEADS:
                continue
            row = self.rows.setdefault(_hour_key(when), {})
            row.setdefault(f"temp{lead}", entry["temp"])
            row.setdefault(f"curve{lead}", entry["curve"])

    def series(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key in sorted(self.rows):
            r = self.rows[key]
            item: dict[str, Any] = {"time": key}
            if r.get("out_n"):
                item["outdoor"] = round(r["out_sum"] / r["out_n"], 1)
            for name in ("curve", "up", "down", "temp3", "temp6", "curve3", "curve6"):
                if name in r:
                    item[name] = r[name]
            out.append(item)
        return out

    def accuracy(self) -> dict[str, Any]:
        """Prognosfel (prognos minus verklighet) för 3 och 6 timmar framåt."""
        result: dict[str, Any] = {}
        for lead in PREDICT_LEADS:
            errs = [
                r[f"temp{lead}"] - r["out_sum"] / r["out_n"]
                for r in self.rows.values()
                if r.get("out_n") and f"temp{lead}" in r
            ]
            result[f"{lead}h"] = {
                "n": len(errs),
                "mae": round(sum(abs(e) for e in errs) / len(errs), 2) if errs else None,
                "bias": round(sum(errs) / len(errs), 2) if errs else None,
            }
        return result

    def to_dict(self) -> dict[str, Any]:
        return {"rows": self.rows}

    def load(self, data: dict[str, Any]) -> None:
        self.rows = dict(data.get("rows", {}))

    def clear(self) -> None:
        self.rows.clear()


# ---------------------------------------------------------------------------
# Inlärning av prognosfel
# ---------------------------------------------------------------------------
class SourceStats:
    """Löpande fel (bias och medelabsolutfel) för en väderkälla."""

    def __init__(self, bias: float = 0.0, mae: float | None = None, n: int = 0) -> None:
        self.bias = bias
        self.mae = mae
        self.n = n

    def update(self, error: float) -> None:
        alpha = 0.1 if self.n >= 10 else 1.0 / (self.n + 1)
        self.bias += alpha * (error - self.bias)
        self.mae = abs(error) if self.mae is None else self.mae + alpha * (abs(error) - self.mae)
        self.n += 1

    @property
    def trusted(self) -> bool:
        return self.n >= MIN_PREDICTION_SAMPLES

    def to_dict(self) -> dict[str, Any]:
        return {"bias": self.bias, "mae": self.mae, "n": self.n}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SourceStats:
        return cls(float(data.get("bias", 0.0)), data.get("mae"), int(data.get("n", 0)))


# ---------------------------------------------------------------------------
# Regulatorn
# ---------------------------------------------------------------------------
class Controller:
    """Håller inlärt tillstånd och räknar fram beslut. Inga sidoeffekter utanför objektet."""

    def __init__(self, params: Params) -> None:
        self.params = params
        self.delta: int = 0  # vad som faktiskt är applicerat nu (steg på minus12)
        self.integral: float = 0.0  # °C*h
        self.authority: int = 2
        self.lead_eff: int | None = None
        self.lead_good: bool = False
        self.lead_changed: datetime | None = None
        self.good_days: int = 0
        self.last_eval_date: str | None = None
        self.last_write: datetime | None = None
        self.last_step: datetime | None = None
        self.stats: dict[str, SourceStats] = {}
        self.pending: dict[str, dict[str, float]] = {}
        self.history: deque[tuple[datetime, float]] = deque()
        self.ticks: deque[tuple[datetime, bool, bool]] = deque()  # (tid, ok, uppe_under_golv)
        self.gap_since: datetime | None = None

    # -- persistens ---------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "delta": self.delta,
            "integral": self.integral,
            "authority": self.authority,
            "lead_eff": self.lead_eff,
            "lead_good": self.lead_good,
            "lead_changed": self.lead_changed.isoformat() if self.lead_changed else None,
            "good_days": self.good_days,
            "last_eval_date": self.last_eval_date,
            "last_write": self.last_write.isoformat() if self.last_write else None,
            "stats": {k: v.to_dict() for k, v in self.stats.items()},
            "pending": self.pending,
            "gap_since": self.gap_since.isoformat() if self.gap_since else None,
        }

    def load(self, data: dict[str, Any]) -> None:
        self.delta = int(data.get("delta", 0))
        self.integral = float(data.get("integral", 0.0))
        self.authority = int(data.get("authority", 2))
        le = data.get("lead_eff")
        self.lead_eff = int(le) if le else None
        self.lead_good = bool(data.get("lead_good", False))
        lc = data.get("lead_changed")
        self.lead_changed = datetime.fromisoformat(lc) if lc else None
        self.good_days = int(data.get("good_days", 0))
        self.last_eval_date = data.get("last_eval_date")
        lw = data.get("last_write")
        self.last_write = datetime.fromisoformat(lw) if lw else None
        self.stats = {k: SourceStats.from_dict(v) for k, v in data.get("stats", {}).items()}
        self.pending = {k: dict(v) for k, v in data.get("pending", {}).items()}
        gs = data.get("gap_since")
        self.gap_since = datetime.fromisoformat(gs) if gs else None

    def forget_learned(self) -> None:
        self.stats.clear()
        self.pending.clear()
        self.integral = 0.0
        self.authority = 2
        self.lead_eff = None
        self.lead_good = False
        self.lead_changed = None
        self.good_days = 0
        self.history.clear()
        self.ticks.clear()

    def committed(self, delta: int, now: datetime) -> None:
        """Anropas när en skrivning har bekräftats (eller när grundkurvan återställts)."""
        self.delta = delta
        self.last_write = now

    # -- väderkällor --------------------------------------------------------
    def _stats(self, name: str) -> SourceStats:
        return self.stats.setdefault(name, SourceStats())

    def source_weights(self, names: list[str]) -> dict[str, float]:
        raw: dict[str, float] = {}
        for name in names:
            st = self._stats(name)
            raw[name] = 1.0 / max(st.mae, 0.3) if st.trusted and st.mae is not None else 1.0
        total = sum(raw.values()) or 1.0
        return {k: v / total for k, v in raw.items()}

    @staticmethod
    def _nearest(points: list[ForecastPoint], when: datetime) -> ForecastPoint | None:
        best: ForecastPoint | None = None
        best_gap = timedelta(minutes=91)
        for p in points:
            gap = abs(p.time - when)
            if gap < best_gap:
                best, best_gap = p, gap
        return best

    def blended(
        self, forecasts: dict[str, list[ForecastPoint]], when: datetime
    ) -> dict[str, Any] | None:
        """Viktat medelvärde av alla källors prognos för en tidpunkt (biaskorrigerat)."""
        names = [n for n, pts in forecasts.items() if pts]
        if not names:
            return None
        weights = self.source_weights(names)
        temp = wind = cloud = 0.0
        w_temp = w_wind = w_cloud = 0.0
        for name in names:
            p = self._nearest(forecasts[name], when)
            if p is None:
                continue
            st = self._stats(name)
            w = weights[name]
            temp += w * (p.temp - (st.bias if st.trusted else 0.0))
            w_temp += w
            if p.wind_ms is not None:
                wind += w * p.wind_ms
                w_wind += w
            if p.cloud is not None:
                cloud += w * p.cloud
                w_cloud += w
        if w_temp == 0:
            return None
        return {
            "temp": temp / w_temp,
            "wind": wind / w_wind if w_wind else None,
            "cloud": cloud / w_cloud if w_cloud else None,
        }

    def _learn(
        self, now: datetime, outdoor: float | None, forecasts: dict[str, list[ForecastPoint]]
    ) -> None:
        """Jämför prognoser från för några timmar sedan med det som faktiskt hände."""
        if outdoor is not None:
            for name, entries in self.pending.items():
                for key in list(entries):
                    when = datetime.fromisoformat(key)
                    age = now - when
                    if age < timedelta(0):
                        continue
                    if age <= timedelta(minutes=40):
                        self._stats(name).update(entries[key] - outdoor)
                    del entries[key]
        target = now + timedelta(hours=PREDICTION_HORIZON_H)
        for name, points in forecasts.items():
            p = self._nearest(points, target)
            if p is None:
                continue
            bucket = self.pending.setdefault(name, {})
            key = p.time.isoformat()
            if key not in bucket and len(bucket) < 12:
                bucket[key] = p.temp

    # -- huvudsteg ----------------------------------------------------------
    def step(self, inp: Inputs) -> Decision:
        p = self.params
        now = inp.now
        dt_h = 0.0
        if self.last_step is not None:
            dt_h = clamp((now - self.last_step).total_seconds() / 3600.0, 0.0, 0.25)
        self.last_step = now

        # Inlärning av prognosfel
        self._learn(now, inp.outdoor, inp.forecasts)

        # Styrsignal från de zoner vi följer
        zones = [(inp.zone_down, p.weight_down), (inp.zone_up, 1.0 - p.weight_down)]
        usable = [(v, w) for v, w in zones if v is not None]
        if not usable:
            return Decision(
                "inputs_missing", "Inga rumssensorer ger värden.", authority=self.authority
            )
        control = sum(v * w for v, w in usable) / sum(w for _, w in usable)

        # Utetemperatur: egen givare i första hand, annars prognosen
        blended_now = self.blended(inp.forecasts, now)
        outdoor = inp.outdoor
        if outdoor is None and blended_now is not None:
            outdoor = blended_now["temp"]
        if outdoor is None:
            return Decision(
                "inputs_missing",
                "Varken utegivare eller prognos ger värden.",
                authority=self.authority,
            )

        self._track(now, control, inp.zone_up, p)
        gap = None
        if inp.zone_down is not None and inp.zone_up is not None:
            gap = inp.zone_down - inp.zone_up
        imbalance = self._imbalance(now, gap, p)

        # Framkoppling: effektiv utetemperatur de närmaste timmarna
        slope = max((inp.curve_baseline - inp.curve_warm) / CURVE_SPAN, 0.0)
        plan: list[dict[str, Any]] = []
        eff_weighted = 0.0
        eff_weight_sum = 0.0
        hours = max(1, int(math.ceil(self.lead())))
        for k in range(1, hours + 1):
            when = now + timedelta(hours=k)
            b = self.blended(inp.forecasts, when)
            if b is None:
                continue
            elev = solar_elevation(inp.lat, inp.lon, when)
            sun = sun_factor(elev, b["cloud"])
            if inp.pv_ratio is not None and k <= 3:
                # Solpanelerna visar hur mycket sol det faktiskt är just nu; tonas ut mot modellen.
                sun = max(sun, clamp(inp.pv_ratio, 0.0, 1.0) * (1.0 - (k - 1) / 3.0))
            eff = b["temp"] - p.wind_coef * (b["wind"] or 0.0) + p.sun_gain * sun
            plan.append(
                {"time": when.isoformat(), "temp": round(b["temp"], 1), "eff": round(eff, 2)}
            )
            eff_weighted += k * eff
            eff_weight_sum += k
        future_eff: float | None = None
        s_ff = 0.0
        if eff_weight_sum:
            future_eff = eff_weighted / eff_weight_sum
            s_ff = -self.gain() * slope * (future_eff - outdoor)

        # Återkoppling (PI + derivata på innetemperaturen)
        error = p.target - control
        if abs(error) <= p.deadband:
            error_db = 0.0
        else:
            error_db = error - math.copysign(p.deadband, error)
        trend = self._trend(now, control)
        s_fb_pre = p.kp * error_db + p.ki * self.integral - p.kd * trend
        weight = curve_weight(outdoor)
        authority = int(clamp(self.authority, 1, p.authority_max))
        if self.lead_good and p.lead_auto:
            # Verifierat bra prognos 8-12 h framåt: lite större spann (uppåt; nedåt har eget tak)
            authority = min(p.authority_max, authority + 1)
        limit_supply = authority * max(weight, p.min_weight)
        saturated = abs(s_ff + s_fb_pre) >= limit_supply and (s_ff + s_fb_pre) * error_db > 0
        if not saturated:
            self.integral = clamp(self.integral + error_db * dt_h, -6.0, 6.0)
        s_fb = p.kp * error_db + p.ki * self.integral - p.kd * trend
        s = s_ff + s_fb

        # Skydd: värmen uppe går före värmen nere
        applied_supply = 0.0 if inp.shadow else self.delta * weight
        up = inp.zone_up
        down = inp.zone_down
        blocked_by: str | None = None
        reasons: list[str] = []
        if up is not None and up < p.up_min + p.margin:
            if s < applied_supply:
                s = applied_supply
                blocked_by = "up_floor"
                reasons.append(f"uppe är {up:.1f} °C (golv {p.up_min:.1f}), sänker inte")
            if up < p.up_min and not (down is not None and down > p.down_max + 1.0):
                s = max(s, applied_supply + 1.0)
                reasons.append("uppe under golvet, höjer")
        if down is not None and down > p.down_max and s > applied_supply:
            if up is None or up >= p.up_min:
                s = applied_supply
                blocked_by = "down_max"
                reasons.append(f"nere är {down:.1f} °C (tak {p.down_max:.1f}), höjer inte")

        decision = Decision(
            status="shadow" if inp.shadow else "active",
            reason="",
            control=control,
            target=p.target,
            outdoor_future_eff=future_eff,
            s_ff=s_ff,
            s_fb=s_fb,
            authority=authority,
            imbalance=imbalance,
            gap=gap,
            plan=plan,
        )
        planned_now = inp.curve_baseline + int(
            clamp(round(s / weight), -min(authority, p.down_max_steps), authority)
        ) if weight >= p.min_weight else inp.curve_baseline
        decision.long_plan, decision.plan_changes = self.forecast_plan(
            inp, slope, authority, s_fb, planned_now
        )

        # Översätt till steg på minus12
        if weight < p.min_weight:
            decision.status = "idle"
            decision.blocked_by = "mild"
            decision.reason = "För milt ute: kurvan har liten effekt, ingen ändring."
            decision.shift_supply = 0.0
            decision.recommended = inp.curve_baseline
            return decision
        d_wanted = int(round(s / weight))
        d_wanted = int(clamp(d_wanted, -min(authority, p.down_max_steps), authority))
        value = clamp(inp.curve_baseline + d_wanted, inp.curve_min, inp.curve_max)
        d_wanted = int(round(value - inp.curve_baseline))
        decision.shift_supply = s
        decision.delta = d_wanted
        decision.recommended = inp.curve_baseline + d_wanted
        decision.blocked_by = blocked_by
        decision.reason = self._explain(decision, reasons, inp, future_eff, outdoor)

        if inp.shadow:
            return decision

        # Skrivbegränsningar (endast i skarpt läge)
        current_delta = self.delta
        step = d_wanted - current_delta
        if abs(step) < 1:
            return decision
        if self.last_write and (now - self.last_write) < timedelta(minutes=p.min_write_minutes):
            decision.reason += " Väntar på nästa skrivfönster."
            return decision
        step = int(clamp(step, -p.max_step, p.max_step))
        # Uppe-golvet gäller även enskilda steg nedåt
        if step < 0 and blocked_by == "up_floor":
            return decision
        new_delta = current_delta + step
        decision.write = True
        decision.new_value = inp.curve_baseline + new_delta
        decision.delta = new_delta
        return decision

    def forecast_plan(
        self, inp: Inputs, slope: float, authority: int, s_fb: float, now_value: float
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Förväntad kurva för kommande timmar: det vi tror just nu.

        Framkoppling (prognosen) per timme plus dagens återkoppling som antas klinga av när
        huset närmar sig målet (tidskonstant FB_TAU_HOURS). Stegen följer samma gränser som
        den skarpa styrningen (spann, nedre tak, högst ``max_step`` steg i timmen). Planen
        räknas om varje cykel, så den justeras när väder eller husets temperatur ändras.
        Returnerar (tidsserie per timme, lista med planerade ändringar av minus12).
        """
        p = self.params
        horizon = max(1, int(p.plan_hours))
        lead = max(1, int(math.ceil(self.lead())))
        eff_by_k: dict[int, tuple[float, float]] = {}
        for k in range(1, horizon + lead + 1):
            when = inp.now + timedelta(hours=k)
            b = self.blended(inp.forecasts, when)
            if b is None:
                break
            elev = solar_elevation(inp.lat, inp.lon, when)
            sun = sun_factor(elev, b["cloud"])
            eff_by_k[k] = (
                b["temp"],
                b["temp"] - p.wind_coef * (b["wind"] or 0.0) + p.sun_gain * sun,
            )
        series: list[dict[str, Any]] = []
        changes: list[dict[str, Any]] = []
        low = -min(authority, p.down_max_steps)
        prev = float(inp.curve_current if inp.curve_current is not None else now_value)
        value = clamp(now_value, inp.curve_min, inp.curve_max)
        series.append(
            {
                "time": inp.now.isoformat(),
                "temp": round(inp.outdoor, 1) if inp.outdoor is not None else None,
                "curve": value,
            }
        )
        for k in range(1, horizon + 1):
            if k not in eff_by_k:
                break
            window = [(j, eff_by_k[j][1]) for j in range(k + 1, k + lead + 1) if j in eff_by_k]
            if not window:
                break
            temp, eff = eff_by_k[k]
            ahead = sum((j - k) * e for j, e in window) / sum(j - k for j, _ in window)
            weight = curve_weight(temp)
            if weight < p.min_weight:
                target_delta = 0.0
            else:
                s_ff = -self.gain() * slope * (ahead - eff)
                s_k = s_ff + s_fb * math.exp(-k / FB_TAU_HOURS)
                target_delta = clamp(round(s_k / weight), low, authority)
            target = clamp(inp.curve_baseline + target_delta, inp.curve_min, inp.curve_max)
            # Högst max_step steg per timme, som den skarpa styrningen
            value = value + clamp(target - value, -p.max_step, p.max_step)
            when = inp.now + timedelta(hours=k)
            series.append(
                {
                    "time": when.isoformat(),
                    "temp": round(temp, 1),
                    "eff": round(eff, 1),
                    "curve": value,
                }
            )
            if value != prev:
                changes.append({"time": when.isoformat(), "from": prev, "to": value})
                prev = value
        return series, changes

    # -- adaptiv framförhållning -------------------------------------------
    def lead(self) -> float:
        p = self.params
        if p.lead_auto and self.lead_eff:
            return float(self.lead_eff)
        return p.lead_hours

    def gain(self) -> float:
        """Framkopplingens styrka: ökar när långa prognoser visat sig tillförlitliga."""
        p = self.params
        if p.lead_auto and self.lead_good and self.lead_eff:
            frac = clamp((self.lead_eff - 4) / 8.0, 0.0, 1.0)
            return min(1.0, p.gain_ff * (1.0 + GAIN_BOOST * frac))
        return p.gain_ff

    def _ladder(self) -> list[int]:
        levels = [lv for lv in LEAD_LADDER if lv <= max(self.params.lead_max, LEAD_LADDER[0])]
        return levels or [LEAD_LADDER[0]]

    @staticmethod
    def _acc_for(accuracy: dict[str, Any], level: int) -> dict[str, Any]:
        key = "3h" if level == 4 else f"{level}h"
        return accuracy.get(key) or {"n": 0, "mae": None, "bias": None}

    def _is_good(self, stat: dict[str, Any]) -> bool:
        lim = self.params.mae_limit
        return (
            stat.get("n", 0) >= LEAD_MIN_SAMPLES
            and stat.get("mae") is not None
            and stat["mae"] <= lim
            and abs(stat.get("bias") or 0.0) <= lim * 0.75
        )

    def adapt_lead(self, now: datetime, accuracy: dict[str, Any]) -> str | None:
        """Välj framförhållning (4, 8 eller 12 h) efter uppmätt träffsäkerhet.

        Startar på 8 h. Går upp en nivå när nästa nivå mätts bra (medelfel och bias inom
        marginalen) och ner en nivå om nuvarande nivå blir klart sämre. Högst ett byte per 6 h.
        Returnerar en kort förklaring när nivån ändras.
        """
        p = self.params
        if not p.lead_auto:
            self.lead_good = False
            return None
        ladder = self._ladder()
        if self.lead_eff not in ladder:
            start = min(ladder, key=lambda lv: abs(lv - min(8.0, p.lead_max)))
            self.lead_eff = start
        idx = ladder.index(self.lead_eff)
        cur = self._acc_for(accuracy, self.lead_eff)
        self.lead_good = self.lead_eff >= 8 and self._is_good(cur)
        if self.lead_changed and now - self.lead_changed < LEAD_DWELL:
            return None
        bad = (
            cur.get("n", 0) >= LEAD_MIN_SAMPLES
            and cur.get("mae") is not None
            and cur["mae"] > p.mae_limit * 1.5
        )
        if bad and idx > 0:
            self.lead_eff = ladder[idx - 1]
            self.lead_changed = now
            self.lead_good = False
            return (
                f"Framförhållning ned till {self.lead_eff} h: medelfel {cur['mae']} °C "
                f"på {ladder[idx]} h är över marginalen."
            )
        if idx < len(ladder) - 1 and not bad:
            nxt = self._acc_for(accuracy, ladder[idx + 1])
            if self._is_good(nxt):
                self.lead_eff = ladder[idx + 1]
                self.lead_changed = now
                self.lead_good = self._is_good(nxt)
                return (
                    f"Framförhållning upp till {self.lead_eff} h: medelfel {nxt['mae']} °C "
                    f"(bias {nxt['bias']}) över {nxt['n']} prov är inom marginalen."
                )
        return None

    # -- delar --------------------------------------------------------------
    @staticmethod
    def _explain(
        d: Decision, reasons: list[str], inp: Inputs, future_eff: float | None, outdoor: float
    ) -> str:
        parts = []
        if d.control is not None and d.target is not None:
            parts.append(f"Inne {d.control:.1f} °C, mål {d.target:.1f} °C.")
        if future_eff is not None:
            diff = future_eff - outdoor
            if abs(diff) >= 0.5:
                parts.append(
                    f"Prognosen ger {'varmare' if diff > 0 else 'kallare'} effektivt väder ({diff:+.1f} °C)."
                )
        if reasons:
            joined = "; ".join(reasons)
            parts.append(joined[0].upper() + joined[1:] + ".")
        if d.delta == 0:
            parts.append("Behåller grundkurvan.")
        else:
            parts.append(f"Önskad förändring: {d.delta:+d} steg på kurvan.")
        return " ".join(parts)

    def _trend(self, now: datetime, control: float) -> float:
        self.history.append((now, control))
        while self.history and now - self.history[0][0] > HISTORY_KEEP:
            self.history.popleft()
        pts = [(t, v) for t, v in self.history if now - t <= timedelta(hours=2)]
        if len(pts) < 6:
            return 0.0
        t0 = pts[0][0]
        xs = [(t - t0).total_seconds() / 3600.0 for t, _ in pts]
        ys = [v for _, v in pts]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        if den < 1e-9:
            return 0.0
        return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den

    def _track(self, now: datetime, control: float, up: float | None, p: Params) -> None:
        ok = abs(control - p.target) <= 0.5 and (up is None or up >= p.up_min)
        violation = up is not None and up < p.up_min
        self.ticks.append((now, ok, violation))
        while self.ticks and now - self.ticks[0][0] > TICK_KEEP:
            self.ticks.popleft()

    def evaluate_day(self, now: datetime, shadow: bool) -> None:
        """Dagligt: den som visat att den klarar jobbet får större spann."""
        key = now.date().isoformat()
        if self.last_eval_date == key:
            return
        self.last_eval_date = key
        if shadow:
            return
        day = [t for t in self.ticks if now - t[0] <= timedelta(hours=24)]
        if len(day) < 100:  # kräver ungefär 8 timmars data med 5 minuters takt
            return
        score = sum(1 for _, ok, _ in day if ok) / len(day)
        violation_minutes = sum(5 for _, _, v in day if v)
        if violation_minutes > 120:
            self.authority = max(1, self.authority - 1)
            self.good_days = 0
        elif score >= 0.8:
            self.good_days += 1
            if self.good_days >= 3 and self.authority < self.params.authority_max:
                self.authority += 1
                self.good_days = 0
        else:
            self.good_days = 0

    def _imbalance(self, now: datetime, gap: float | None, p: Params) -> bool:
        if gap is None or abs(gap) <= p.imbalance_gap:
            self.gap_since = None
            return False
        if self.gap_since is None:
            self.gap_since = now
        return (now - self.gap_since) >= timedelta(hours=p.imbalance_hours)
