# GUIDE-SITE-POWER-BATTERY - Site power and battery management guide

Site operations | DC plant and standby battery strings | Guide SP-OPS-03 | Revision A

## 1. Normal states

| State | Meaning |
|---|---|
| On mains | Rectifiers supplying load, batteries floating/charging |
| On battery | Mains failure; load on battery string, runtime is finite |
| Battery low voltage | Approaching the site's minimum runtime reserve |

## 2. On mains-failure alarm

1. Confirm scope: single site, or a wider feeder/area outage (check adjacent sites).
2. Check expected battery runtime for the site's load and string age -- aged strings run materially shorter than nameplate rating.
3. If restoration is expected to exceed the site's runtime, dispatch a generator.
4. Treat the battery-low-voltage alarm as the hard trigger for emergency dispatch, not elapsed time alone.

## 3. Service-impact expectation

A healthy site on battery shows no KPI impact until voltage drops near the low-voltage threshold. Sustained drop-rate degradation while still comfortably on battery indicates the string is undersized or degraded for the current load, not simply "on battery as expected."

## 4. Verification

Mains restored, rectifiers carrying load, batteries recharging; no further power alarms for 1 hour.
