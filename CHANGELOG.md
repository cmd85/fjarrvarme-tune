# Changelog

All notable changes to Fjärrvärme Tune. The release workflow publishes the section matching the
version in `manifest.json` as the GitHub release notes, so add a section here for every new version.

## [0.3.7]
- A normal Home Assistant restart no longer resets the curve. The plugin keeps the tuned curve if it
  was last active at most 10 minutes before the start. After a longer gap (or an unknown gap, e.g. a
  crash) the base curve is restored on the first cycle, since the plan it was based on is stale.
- Shutting down no longer writes the base curve. Unloading or removing the integration still does.

## [0.3.6]
- English is now the default everywhere: README (Swedish version kept as `README.sv.md`), log and
  status messages, code comments, tests and the dashboard card.

## [0.3.5]
- The plan now shows what the controller currently expects: the weather forecast per hour plus today's
  feedback from the indoor temperature, which is assumed to fade out as the house approaches the target.
  It respects the same limits as live control (range, lower limit, at most two steps per hour) and is
  recalculated every cycle.
- Simplified dashboard card with three lines: outdoor temperature (actual, then forecast), actual curve
  and planned curve.

## [0.3.4]
- Fix: the options dialog failed to open ("400: Bad Request") because number fields without a unit
  crashed the form. The options flow is now covered by a test.

## [0.3.3]
- Self-healing after a restart: waits for Home Assistant to finish starting, retries after 30 s and then
  with growing intervals until all inputs are available, and retries a missing weather source after one
  minute instead of fifteen.

## [0.3.2]
- New icon: a thermometer in a house.

## [0.3.1]
- Brand icons shipped in the integration (`brand/` folder), shown by Home Assistant 2026.3 and later.

## [0.3.0]
- Automatic forecast horizon (4, 8 or 12 hours) chosen from measured forecast accuracy, starting at
  8 hours. Accuracy is now measured for 3, 6, 8, 12 and 24 hours ahead.
- A verified good forecast gives stronger feed-forward and one extra step of range.

## [0.2.2]
- Separate limit for lowering the curve below your base curve (default 2 steps), independent of the
  maximum raise.

## [0.2.1]
- Hourly history (actual outdoor temperature, curve, room temperatures, forecast 3 and 6 hours ahead)
  and forecast accuracy statistics, so the dashboard can show how right the forecast was.

## [0.2.0]
- Plan over the whole forecast horizon, a "next planned curve change" sensor and a dashboard card.

## [0.1.0]
- First version: shadow mode, control logic, restore of your own curve, Home Assistant integration.
