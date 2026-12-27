<p align="center"><img src="assets/icon.png" width="128" alt="Fjärrvärme Tune"></p>

# Fjärrvärme Tune

🇸🇪 [Svensk version](README.sv.md)

Weather-driven fine tuning of the heating curve of a district heating unit (CTS via MyUplink) in
Home Assistant. The goal is to keep the house at the temperature you set in MyUplink using as
little district heating as possible, without sacrificing the heat upstairs.

> **Experimental and for personal use.** The plugin writes to your heating unit (a single setting,
> see below). It starts in **shadow mode**, where it only calculates and shows what it would have
> done. Read [Safety](#safety) before you turn on live mode.

## What it does

The CTS unit calculates the water temperature from a heating curve (outdoor temperature to supply
temperature). The plugin leaves the curve alone and only moves the **`minus12`** point (water
temperature at -12 °C outdoors) a few steps up or down around *your* base value. How far it moves
is decided by:

- **Feed-forward:** weather forecasts (met.no, SMHI or any other `weather` entity) are converted to
  an *effective outdoor temperature* that accounts for wind and sun. When warmer or colder weather
  is coming the curve is changed in advance, so a slow floor heating system does not overheat the
  house.
- **Feedback:** the indoor temperature in two zones (floor heating downstairs, radiators upstairs)
  is compared with the target.
- **Guards:** the heat upstairs comes before the heat downstairs. The plugin never lowers the curve
  if that would make it cold upstairs, and raises it if upstairs falls below its floor. If it is
  too warm downstairs while upstairs is only just fine you get an imbalance warning, because that
  is solved with floor-heating valves and radiators, not with the curve.

What the plugin learns:

- how wrong each weather source tends to be compared with your own outdoor sensor, and how much it
  should weigh
- how far ahead the forecast can be trusted (see [Automatic forecast horizon](#automatic-forecast-horizon))
- how large a range it may use: it starts at ±2 steps and gets a larger range only once it has
  shown it manages the job (indoor temperature near the target, upstairs never below the floor)

Not learned yet: the thermal inertia of the house, and the wind and sun coefficients (they are
fixed suggestions that can be changed in the options). See [Future work](#future-work).

## Installation (Marketplace)

1. *Settings → Marketplace* (HACS) → ⋮ → *Custom repositories* → add
   `https://github.com/cmd85/fjarrvarme-tune`, category *Integration*.
2. Install **Fjärrvärme Tune** and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Fjärrvärme Tune*.
4. Choose entities. The setup suggests the ones that exist in this house:

| Field | Suggestion |
|---|---|
| Outdoor sensor | `sensor.tallrisgatan_14_outdoor_temperature_sensor` |
| Zone downstairs | `sensor.smoke_sensor_vardagsrum_temperature` |
| Zone upstairs | `sensor.smoke_sensor_junis_rum_temperature`, `sensor.smoke_sensor_albins_rum_temperature` (average) |
| Log only | `sensor.smoke_sensor_sovrum_temperature` |
| Weather | `weather.forecast_hem`, `weather.smhi_home` |
| Curve | `number.tallrisgatan_14_outdoorreduction_minus12` (and `_plus20`) |
| Room setpoint | `number.tallrisgatan_14_comfort_room_temperature` |
| Sun sensor (optional) | e.g. the power of the solar panels |

On first start **your current value of `minus12` is stored as the base curve**.

## Getting started

1. Let the plugin run in **shadow mode** for a few days. Look at `Recommended curve (minus12)`,
   `Wanted supply shift`, `Control signal` and the attributes of `Status` (a plain-text explanation).
2. If the recommendations match your gut feeling, turn off **Shadow mode** (the switch). From then
   on the curve is written.
3. The **Enabled** switch (turn it off) or the **Restore base curve** button writes the base curve
   back immediately.

## Entities

| Entity | Meaning |
|---|---|
| `Status` | `shadow`, `active`, `idle` (mild weather), `inputs_missing`, `error`, `disabled`. Attributes: explanation, base curve, last write |
| `Control signal`, `Target temperature`, `Zone downstairs`, `Zone upstairs` | What the plugin controls on |
| `Recommended curve (minus12)`, `Curve shift (steps)` | What it wants to set the curve to |
| `Wanted supply shift` | The same thing expressed in degrees of water temperature |
| `Effective outdoor temperature (forecast)` | The weather for the next hours including wind and sun. Attributes: plan and forecast error per source |
| `Range (steps)` | How large a range the plugin has earned |
| `Zone imbalance` | On when the zones have been far apart for a long time |
| Switches `Enabled`, `Shadow mode` | Turn live control off / on |
| Buttons `Restore base curve`, `Forget learned data` | Restore and go to shadow mode / reset learning |
| `Next planned curve change` | When the next change is expected; attributes hold the plan and history (see below) |

Options (the gear on the integration): follow the setpoint in the heating unit or use your own
target, minimum temperature upstairs (default 0.5 °C below target), maximum downstairs (default
2 °C above), weight between the zones, largest raise and largest lowering of the curve, forecast
horizon, feed-forward, wind and sun.

## Range: more upwards, limited downwards

Two separate settings control how far the curve may move from your base curve:

- **Largest raise** (`authority_max`, default 4): the plugin starts at +2 and gets up to this value
  only once it has shown it manages the job.
- **Largest lowering** (`down_max_steps`, default 2): a hard limit downwards. With a base curve of
  42 the curve never goes below 40, however much range the plugin has earned. Set 0 if the base
  curve should be the floor.

## Automatic forecast horizon

The plugin chooses how far ahead it trusts the forecast, based on what it has actually measured at
your house (`forecast_accuracy`: mean error and bias per horizon: 3, 6, 8, 12 and 24 h).

- **Start:** 8 hours.
- **Up to 12 h:** when the forecast 12 h ahead has been measured on at least 8 samples and the mean
  error is at most `mae_limit` (default 0.8 °C) with a bias of at most 75 % of that. Earliest about
  a day after installation.
- **Down one level:** if the current level becomes clearly worse (mean error above 1.5 times the
  limit). At most one change per 6 hours.
- **Reward for a verified good horizon (8 h or more):** feed-forward becomes up to 40 % stronger at
  12 h, and the range from the base curve becomes one step larger, in both directions. The lower
  limit (`down_max_steps`) always applies, so the curve never goes below what you have set.
- Turn off `lead_auto` to use a fixed horizon (`lead_hours`) instead.

What the plugin has chosen is shown on the sensor "Next planned curve change" (`lead_hours`,
`lead_good`, `lead_auto`).

## Plan ahead (chart)

The sensor **Next planned curve change** shows when the plugin next expects to change `minus12`.
Its attributes hold:

- `series`: one entry per hour over the whole forecast horizon (about 48 h) with forecast outdoor
  temperature, effective temperature (with wind and sun) and planned `minus12`. The first entry is
  "now".
- `changes`: the list of planned changes, for example `39 → 41` at 03:00.
- `history`: what happened, per hour for the last 48 hours.
- `baseline_curve`: your base curve.

The plan shows **what the plugin believes right now**: the forecast per hour plus today's feedback
from the house temperature, which is assumed to fade out as the house approaches the target. It
follows the same limits as live control (range, lower limit, at most two steps per hour) and is
recalculated every cycle, so it changes when the weather or the house temperature changes.

To see it as a chart, install `apexcharts-card` via Marketplace (Frontend) and paste
[`dashboards/plan-card.yaml`](dashboards/plan-card.yaml) as a manual card. The chart shows three
lines: outdoor temperature (actual in the past, forecast ahead), the actual curve value and the
planned curve. Change the entity IDs if yours do not start with `tvattstuga_`.

The attribute `forecast_accuracy` gives the mean error (`mae`) and bias of the forecast per
horizon.

## After a restart

Right after a restart MyUplink and the weather integrations often have not started yet. The plugin
then heals itself: it waits for Home Assistant to finish starting, retries after 30 seconds and then
ever less often (30 s, 1, 2, 4 and 5 min) until all inputs exist, and a missing weather source is
fetched again after one minute instead of fifteen. Meanwhile the status is `inputs_missing`. The
tuned curve is **kept** over a normal restart: if the plugin was last active at most 10 minutes before
the start, nothing is written and it carries on from where it was. After a longer gap (or after a
crash) the base curve is restored on the first cycle and the plugin sets it again as soon as inputs
exist and it is needed.

## Safety

- The plugin writes **only** to `minus12`, at most once per 30 minutes, at most 2 steps at a time,
  and never further than the range from the base curve. After every write it checks that the value
  took effect (MyUplink is cloud-based and may accept a value without applying it). If it does not
  take effect after two attempts the plugin goes back to shadow mode and sends a notification.
- If you change the curve yourself in MyUplink, the new value becomes your new base curve.
- The base curve is written back when the plugin is turned off, removed or reloaded, and after a
  restart that took longer than 10 minutes. It is also restored if inputs are missing for more than
  an hour. A short restart keeps the tuned curve.
- **If Home Assistant crashes or loses contact with the cloud the curve stays at its last value.**
  That is at most the range (default maximum ±4 steps) from your base curve.
- The CTS unit has its own room controller (ROT10) that also reacts to the indoor temperature. The
  plugin is deliberately slow (one adjustment per half hour) so as not to fight it.

## What the plugin cannot do

- Measure district heating consumption. No kWh meter is connected, so the saving shows up as
  reduced overheating (indoor temperature near the target), not as kWh.
- Even out the difference between rooms. That is decided by radiators and floor-heating valves.
- Control hot water.

## Development

```bash
pip install pytest pytest-homeassistant-custom-component
pytest
```

`engine.py` is pure Python with no dependency on Home Assistant and is tested separately. The
integration tests run against the Home Assistant test instance (tested against 2026.2.3).

Releases are created automatically: bump `version` in `manifest.json`, add a section for it to
`CHANGELOG.md` and push to `main`. The release workflow publishes the tag `v<version>` with the
changelog section as release notes.

## Future work

- Learn the thermal inertia of the house and the gain per zone (fixed assumptions today)
- Learn the wind and sun coefficients from the history
- Optional kWh metering (M-bus) so that the saving can be measured for real
- More levers (`plus20`, `komp_knee`, summer shutoff) if they turn out to be needed

## License

MIT
