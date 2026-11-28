# Loom script (target: under 5 minutes)

**Recording and publishing require explicit approval — this is a script only.**
Do not record until the server is running with imported and geocoded data, and
the live Chicago → Houston request below returns HTTP 200.

| Time | What to show |
| --- | --- |
| 0:00-0:25 | Intro: name, "Smart Fuel Route Optimizer", Django REST API, USA only, 500-mile range, 10 MPG. State the default rule: verified, address-consistent stations only. |
| 0:25-1:15 | Code overview: `fuel_api/models.py`, `services/fuel_data.py` (dedup + medians + re-import preserves evidence), `services/geocoding.py` + `geocoding_qc.py`, `services/routing.py` (cache + timeouts), `services/fuel_optimizer.py` (NumPy projection + DAG DP + deterministic ties). |
| 1:15-1:35 | Setup: requirements, `migrate` (0001→0003), `import_fuel_data`, `geocode_stations`, `test` (57 passing). |
| 1:35-3:20 | Postman: import `postman_collection.json`, POST example 1 Chicago → Houston. Show 200, `candidate_set.verified_only: true`, 38 candidates, distance 1,079.5 mi, full GeoJSON, **5 stops**, per-stop price/gallons/cost, total $326.87, `fuel_accounting` (purchased = consumed = 107.95 gal). Send again: `provider: cache:osrm` and no new OSRM call. Briefly show example 3 to prove `ambiguous` is opt-in and labelled. |
| 3:20-3:35 | Optional: show `docs/independent_verification_verified_only.json` — an independent plain-Python DP finds the same global minimum $326.8718 across 269B feasible chains; all stops exist in the CSV and max leg is 316.3 mi. |
| 3:35-4:20 | Browser: open `/map/`, run Chicago → Houston, show the real MapLibre/OpenFreeMap basemap, line + stop markers + summary; click a stop popup. |
| 4:20-4:50 | Tests + honesty: `python manage.py test fuel_api -v 1` → 57 OK; benchmark `docs/api_benchmark.json` (avg 285 ms, p95 518 ms, 0 external calls); mention the western-US geocode coverage limit and that `422` is returned rather than invented coordinates. |

Keep the recording under 5:00. Mention that nothing was pushed to GitHub.
Export the Loom link and attach it with the GitHub repository link to the
Teamtailor question **only after the user approves the final submission**.
