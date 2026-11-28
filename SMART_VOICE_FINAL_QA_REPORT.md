# Smart Voice Navigation — Final QA Report

**Date:** 2026-11-28
**Environment:** existing `fuel_optimizer` Django project, OpenBot Chromium browser at `http://127.0.0.1:8000/map/`
**Route used for QA:** Chicago, IL, USA → Houston, TX, USA
**Scope:** QA only. No new feature and no UI redesign.

## Two QA-driven corrections applied

1. `startNavigation()` now clears the alert history when a new navigation session starts. Previously `render()` and the simulation hook cleared it, but a Stop → Start cycle on the same route did not.
2. **Test Voice** now respects the Voice OFF toggle. Earlier it forced speech even when OFF; QA requirement 5 requires no spoken announcement while OFF.

Both are behaviour corrections inside the existing voice feature. No new UI or feature was added.

## 1. Alert history clears on a new session

**PASS**

Browser evidence:

- A simulated session produced 2 log entries:
  - `You have arrived at Gas N Wash fuel station.`
  - `Your next fuel station, ROAD RANGER #139, is 50 miles ahead.`
- After **Stop Navigation → Start Navigation**, the log was empty (`count: 0`, `text: ""`) and the next station reset to `Gas N Wash`.
- A separate `fuelNavTest.begin()` reset was also checked: before reset the log contained old station names; immediately after reset the log count was `0` and the text was empty.

## 2. Live voice and visual alerts match the current next station

**PASS**

Browser speech calls were captured by wrapping `speechSynthesis.speak`. Every spoken text had an identical visual log entry.

| Simulated mile | Next station before alert | Spoken + visual alert |
| --- | --- | --- |
| 9.0 | Gas N Wash | `You have arrived at Gas N Wash fuel station.` |
| 100.81 | ROAD RANGER #139 | `Your next fuel station, ROAD RANGER #139, is 50 miles ahead.` |
| 140.81 | ROAD RANGER #139 | `ROAD RANGER #139 fuel station is 10 miles ahead.` |
| 145.81 | ROAD RANGER #139 | `Your next fuel stop is 5 miles ahead.` |
| 148.81 | ROAD RANGER #139 | `Warning! ROAD RANGER #139 is 2 miles ahead.` |
| 150.81 | ROAD RANGER #139 → QUIKTRIP #7191 | Arrival for ROAD RANGER #139, then 50-mile alert for QUIKTRIP #7191 |

The 5-mile wording is intentionally generic per the brief, but it was emitted while `ROAD RANGER #139` was the current next station and matched the visual entry exactly. After arrival, the next station advanced before the following alert was generated.

## 3. Old-station alerts do not leak into a new session

**PASS**

- The previous session's log contained `Gas N Wash` and `ROAD RANGER #139` alert text.
- Starting a fresh session emptied the log and reset state; no old entry remained.
- Repeated simulated positions after an arrival produced no duplicate arrival or threshold announcement.
- In a new session, alerts were generated only from the newly computed current next station.

## 4. Voice ON — Test Voice and GPS announcements are English

**PASS for browser speech dispatch / metadata**

Captured Test Voice utterance:

```json
{
  "text": "Voice navigation test. English voice is working.",
  "lang": "en-US",
  "voice": "Microsoft David - English (United States)",
  "rate": 1,
  "volume": 1
}
```

Captured GPS-triggered utterances used the same English voice and `en-US` language, with exact required English alert wording. The browser exposed 3 English voices:

- Microsoft David — English (United States) (`en-US`)
- Microsoft Mark — English (United States) (`en-US`)
- Microsoft Zira — English (United States) (`en-US`)

There was no speech error text during these checks.

**Audio limitation:** the automation browser dispatched the utterances to its speech engine, but it cannot capture audible speaker output. `speechSynthesis.speaking` was observed as `false` in the headless capture, so this QA verifies English text, `en-US` language, selected English voice, rate and volume reaching the browser speech API; it does not claim that a human heard audio from a physical device.

## 5. Voice OFF — no speech, visual alerts still run

**PASS**

- Voice toggle was set to OFF.
- Simulated positions at 9.0 and 100.81 miles produced visual alerts:
  - `You have arrived at Gas N Wash fuel station.`
  - `Your next fuel station, ROAD RANGER #139, is 50 miles ahead.`
- Captured `speechSynthesis.speak` calls during those alerts: **0**.
- Clicking **Test Voice** with Voice OFF added **0** speech calls and produced no error.
- The visual log still held both alerts.

## 6. Start / Stop GPS watch lifecycle

**PASS**

`watchPosition` and `clearWatch` were wrapped in the browser before clicking the controls.

| Check | Result |
| --- | --- |
| `watchPosition` calls on Start | 1 |
| Watch options | `enableHighAccuracy: true`, `maximumAge: 3000`, `timeout: 10000` |
| Watch id | `1` |
| `clearWatch` calls on Stop | `[1]` — exact id match |
| During session | Start disabled, Stop enabled, next station `Gas N Wash` |
| After Stop | GPS status `Idle`, Start enabled, Stop disabled, log empty |

## 7. Simulated GPS vs real browser GPS permission

### Simulated GPS — fully exercised

The browser-only `window.fuelNavTest.positionAtMiles()` hook drove all alert, duplicate, station-order, history and voice-toggle checks above. It does not request device location and does not transmit positions.

### Real browser GPS permission — attempted, not granted

The real **Start Navigation** button was clicked with the browser's actual `navigator.geolocation.watchPosition()`:

- `watchPosition` was called with the expected id and options.
- The browser returned permission error code 1.
- UI showed: `GPS permission denied. Allow location access and try again.`
- GPS status showed `GPS error`.
- **Stop Navigation** correctly called `clearWatch(1)` and restored idle state.

**Real GPS navigation is NOT verified.** No real device coordinate was obtained in this environment, so no claim is made that physical driving/GPS navigation works. A real-device test with granted location permission is still required.

## 8. Automated test suites

Re-run after the two QA corrections:

```powershell
.\.venv\Scripts\python.exe manage.py test fuel_api -v 1
# Ran 57 tests in 3.117s
# OK
# System check identified no issues (0 silenced)

node --test static/fuel_api/navigation.test.mjs
# tests 15 / pass 15 / fail 0

node --check static/fuel_api/map.js
node --check static/fuel_api/navigation.js
# clean
```

**Result: Django 57/57 PASS; navigation 15/15 PASS.**

## 9. Chicago → Houston baseline unchanged

Browser check after the final QA run:

- Fuel stop cards: **5**
- Summary distance: **1,079.5 mi**
- Summary cost: **$326.87 USD**
- MapLibre canvas: **1**
- Stops: `7501`, `3029`, `7065`, `6987`, `7464`

The API response was unchanged at `POST /api/route/` → HTTP 200, 262,277 bytes in this run.

During this particular browser session, two optional OpenFreeMap Natural Earth overlay tile requests reported `net::ERR_FAILED`; the vector map, route line, stop rendering, summary and voice panel all rendered. This did not alter the route result or QA outcomes.

## Screenshots

Final QA desktop evidence:

![Final QA desktop](docs/voice_final_qa_desktop.png)

Final QA mobile evidence at 375 px:

![Final QA mobile](docs/voice_final_qa_mobile.png)

## Final status

All nine requested QA items are addressed. The only unverified item is real-device GPS navigation because the browser denied location permission; simulated GPS and the permission/error lifecycle were verified. No commit, push, GitHub action, or submission was performed.
