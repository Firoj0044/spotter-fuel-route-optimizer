# Smart Voice Navigation Report

**Date:** 2026-11-28
**Project:** existing `fuel_optimizer` Django application
**Scope:** English browser voice navigation for the planned fuel-stop route. No backend API, optimization logic, verified-only default, price data, or existing test was changed.

## 1. Summary

The map page now supports an optional navigation session after a route has been planned. The browser asks for GPS permission only when **Start Navigation** is pressed. The current position is matched to the OSRM route geometry, remaining distance is calculated along that route, and English spoken alerts fire once at 50, 10, 5 and 2 miles, plus arrival. Stations behind the vehicle are skipped, and thresholds are tracked independently for each station.

The map/route baseline remains intact: Chicago → Houston still renders 5 stops, `1,079.5 mi`, and `$326.87`.

## 2. Changed files

| File | Change |
| --- | --- |
| `static/fuel_api/navigation.js` | New DOM-free navigation core: route projection, road-distance progress, station ordering, alert state machine, arrival safety, voice filter. |
| `static/fuel_api/navigation.test.mjs` | New Node test suite with 15 simulated-GPS cases. |
| `static/fuel_api/package.json` | Declares the static-assets folder as an ES module so Node can import `navigation.js`. |
| `static/fuel_api/map.js` | Integrates the core with MapLibre, `navigator.geolocation.watchPosition()`, and Web Speech APIs. Adds a live GPS marker and a browser-only simulation hook. |
| `templates/fuel_api/map.html` | Adds the voice-navigation section, controls, live status fields, alert log, privacy note, and error region. |
| `static/fuel_api/map.css` | Responsive styling for desktop, tablet and mobile voice controls. |
| `README.md` | Documents the feature, Node test command, and this report. |
| `docs/voice_navigation_desktop.png` | Browser evidence at desktop width. |
| `docs/voice_navigation_mobile.png` | Browser evidence at mobile width. |
| `SMART_VOICE_NAVIGATION_REPORT.md` | This report. |

No Python source, API serializer, service, model, migration, or pre-existing test was modified for this feature.

## 3. Architecture

```text
POST /api/route/ (unchanged)
        ↓ JSON: route.geometry, route.distance_miles, fuel_stops
map.js (browser adapter)
        ├─ MapLibre: existing route + stop rendering
        ├─ Geolocation watchPosition: current lat/lon
        ├─ navigation.js: pure route/alert state machine
        └─ Web Speech API: English utterance + voice/rate/volume
```

`navigation.js` deliberately has no DOM, Geolocation, or Speech references. This keeps the safety-critical distance and alert rules testable with simulated positions in Node. `map.js` only supplies browser events and renders the returned view.

## 4. Voice implementation

- Speech uses `window.speechSynthesis` and `SpeechSynthesisUtterance`.
- The voice selector is populated only with voices whose `lang` starts with `en`; if none are available it falls back to the system English voice with `lang = "en-US"`.
- Rate range: `0.5`–`2.0`, default `1.0`.
- Volume range: `0`–`100%`, default `100%`.
- `voiceschanged` is handled through `addEventListener`, with an `onvoiceschanged` fallback.
- **Voice on/off** controls speech only. Visual alerts remain visible when speech is disabled.
- **Test Voice** speaks a fixed English test phrase when Voice is ON. With Voice OFF it is silent. The selected voice, rate and volume apply to both the test phrase and navigation announcements.
- Unsupported speech or geolocation disables the affected controls and shows a short explanation instead of throwing.

Required alert wording:

| Trigger | Spoken text |
| --- | --- |
| 50 mi | `Your next fuel station, [NAME], is 50 miles ahead.` |
| 10 mi | `[NAME] fuel station is 10 miles ahead.` |
| 5 mi | `Your next fuel stop is 5 miles ahead.` |
| 2 mi | `Warning! [NAME] is 2 miles ahead.` |
| Arrival | `You have arrived at [NAME] fuel station.` |

## 5. GPS and distance calculation

Remaining distance is **never** the straight-line distance to the station.

1. `buildRouteProfile()` samples OSRM GeoJSON coordinates to at most 1,500 points, computes cumulative haversine miles, and scales that sum to the authoritative `route.distance_miles`.
2. `projectPosition()` finds the nearest route segment and returns both:
   - `alongMiles`: distance already travelled along the route;
   - `offRouteMiles`: perpendicular distance from the route.
3. `computeStopPositions()` converts API `miles_from_previous_stop` values into cumulative `alongMiles` and sorts stops by route order.
4. Progress is smoothed (`alpha = 0.45`), backward jumps larger than 1 mile are clamped, and timestamped fixes implying more than 100 mph plus a 1-mile tolerance are clamped. This prevents a GPS glitch from generating a false arrival.
5. Remaining road distance is `stop.alongMiles - vehicle.alongMiles`, clamped at zero.

Safety rules:

- Alerts fire only when the vehicle is on the route (off-route threshold: 0.6 mi).
- Arrival requires the vehicle to be within 0.35 route miles of the stop **and** either within 0.5 mi of the station coordinate or within 0.2 mi of the route centreline. This handles geocoded station coordinates that sit off the road without accepting a parallel-road fix.
- Once a station is passed by more than 0.35 miles without arrival, it is skipped silently.
- Each station/threshold pair is recorded in a `Map`, and arrivals in a `Set`, so jitter cannot repeat an announcement.
- After arrival the state advances to the next station.

## 6. Privacy and session handling

- GPS permission is requested by the browser only on **Start Navigation**.
- The UI states that HTTPS or localhost is required and that location is used only in the current tab.
- No coordinate history is stored in `localStorage`, `sessionStorage`, cookies, Django models, or the server. Only the latest smoothed progress value is held in memory.
- **Stop Navigation** calls `clearWatch()`, removes the GPS marker, resets status fields, and drops session state.
- Planning a new route also stops the old session.
- Permission-denied, unavailable, and timeout errors are shown in the UI.

## 7. Test results

### 7.1 Automated tests

```powershell
node --test static/fuel_api/navigation.test.mjs
# tests 15 / pass 15 / fail 0

.\.venv\Scripts\python.exe manage.py test fuel_api -v 1
# Ran 57 tests in 2.954s ... OK
# System check identified no issues (0 silenced)

node --check static/fuel_api/map.js
node --check static/fuel_api/navigation.js
# clean
```

The 15 Node cases cover: 50/10/5/2-mile wording, arrival, duplicate prevention, multiple stations, GPS jitter, route deviation, station ordering, voice-disabled filtering, behind-vehicle suppression, parallel-road false-arrival prevention, off-road station coordinates, and timestamped GPS teleport prevention.

### 7.2 Real browser, simulated GPS

Verified in the OpenBot browser at `http://127.0.0.1:8000/map/` with the Chicago → Houston route:

- 5 stop cards, `1,079.5 mi`, `$326.87`, one MapLibre canvas, no page error diagnostics.
- Speech and geolocation APIs were both detected; 3 English voices were listed, first voice: `Microsoft David - English (United States) (en-US)`.
- With Voice ON, **Test Voice** was clicked and produced no speech error. With Voice OFF it produced no spoken announcement; see `SMART_VOICE_FINAL_QA_REPORT.md`.
- With voice disabled, simulated route positions produced visual alerts only.
- Position `9.0 mi`: `You have arrived at Gas N Wash fuel station.` and next station advanced to `ROAD RANGER #139`.
- Approaching `ROAD RANGER #139` produced each of the required 50/10/5/2-mile messages exactly once.
- Position `150.8 mi`: `You have arrived at ROAD RANGER #139 fuel station.` and next station advanced to `QUIKTRIP #7191`.
- Repeating a nearby position produced no duplicate arrival or threshold announcement.

The simulation hook (`window.fuelNavTest`) is browser-test-only. It does not request geolocation and does not send positions anywhere.

## 8. Screenshots

Desktop voice panel after simulated navigation:

![Desktop voice navigation](docs/voice_navigation_desktop.png)

Mobile layout at 375 px width:

![Mobile voice navigation](docs/voice_navigation_mobile.png)

## 9. Limitations

- **Real GPS permission and physical driving were not tested.** The permission flow is implemented and the browser reported geolocation support, but no real device position was granted. Actual GPS navigation is **not claimed** until tested in a real browser on a real device.
- Speech voice names, languages, and audio quality depend on the operating system and browser.
- Background tracking stops when the tab is closed; this is a browser tab demo, not a mobile background service.
- Voice is English-only by design.
- Station coordinates come from the supplied geocoded dataset; a station address can sit off the road, so arrival uses both route-proximity and coordinate-radius checks.
- Off-route and speed guards are conservative heuristics, not a full map-matching engine.
- The public OSRM demo endpoint remains rate-limited; production use needs a dedicated routing instance.

## 10. Approval status

Implemented and verified locally only. No commit, push, or final submission was made.
