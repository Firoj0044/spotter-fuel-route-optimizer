# Smart Fuel Route Optimizer

A Django REST API that plans a USA road trip and returns the driving route plus
the **globally cheapest** sequence of fuel stops under a 500-mile range at
10 MPG. The default plan is computed only from verified, address-consistent
stations — no coordinates are invented and no price is assumed.

---

## 1. Stack

| Layer | Choice |
| --- | --- |
| API | Django 6.1 + Django REST Framework (functionally structured `APIView`) |
| Database | SQLite locally (models are PostgreSQL-compatible); 3 migrations applied |
| Data | pandas (CSV cleanup), NumPy (vectorized geometry projection) |
| HTTP | `requests` with explicit connect/read timeouts to free external services |
| Geocoding | US Census Batch/One-Line, throttled Nominatim fallback, OSM Overpass POIs |
| Routing | OSRM demo router, persisted in `RouteCache` |
| Map | MapLibre GL JS (vendored) + OpenFreeMap Liberty vector tiles, no API key |

OpenFreeMap is used instead of the OSM standard raster tile server: OSM policy
requires an end-to-end `Referer`, which a server-side proxy cannot supply.
Attribution: OpenFreeMap © OpenMapTiles, data © OpenStreetMap contributors.

---

## 2. Architecture

```
fuel_optimizer/
├── config/
│   ├── settings.py          # env-driven DEBUG/SECRET_KEY/hosts/CORS/security
│   ├── middleware.py        # explicit origin allowlist (no wildcard by default)
│   ├── exception_handler.py # generic 500 body, no stack trace in responses
│   └── urls.py
├── fuel_api/
│   ├── models.py            # FuelStation, RouteCache, GeocodedLocation, StateFuelPrice
│   ├── serializers.py       # input validation + verified/ambiguous choice
│   ├── views.py             # HTTP orchestration only; all logic in services
│   ├── services/
│   │   ├── fuel_data.py          # CSV import, dedup, state medians, evidence-preserving re-import
│   │   ├── geocoding.py          # batch geocoding, caching, user-location geocoding
│   │   ├── geocoding_qc.py       # verified/ambiguous quality gates, city consistency
│   │   ├── routing.py            # OSRM call + DB cache + malformed payload guard
│   │   └── fuel_optimizer.py     # projection + DAG shortest-path DP + fuel accounting
│   ├── management/commands/  # import_fuel_data, geocode_stations, QC/report helpers
│   └── tests/                # 57 tests, all external HTTP mocked
├── static/fuel_api/          # vendored MapLibre assets, map.js, navigation.js + Node tests
├── templates/fuel_api/map.html
├── docs/                     # API samples, benchmark, independent verification, CSV exports
├── scripts/                  # reproducible verification + benchmark + report scripts
├── data/fuel-prices-for-be-assessment.csv
└── postman_collection.json
```

**Request lifecycle:**
`POST /api/route/` → serializer validation → geocode origin/destination (cached)
→ cached OSRM route → project verified stations within 25 mi → DAG DP → JSON.
Every domain decision lives in `services/`; the view only maps outcomes to HTTP
status codes and shapes the response.

---

## 3. Quick start

```powershell
cd fuel_optimizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then edit the values (see below)

python manage.py migrate      # 0001 → 0002 → 0003
python manage.py import_fuel_data
python manage.py geocode_stations
python manage.py test fuel_api -v 1
python manage.py runserver
```

Open `http://127.0.0.1:8000/map/` for the interactive map demo. After a route is
planned, **Start Navigation** requests browser GPS permission and turns the
planned stops into English voice alerts. Voice can be toggled off, tested, and
configured with an English voice, rate, and volume. Visual alerts remain active
when speech is off. Details and limitations: `SMART_VOICE_NAVIGATION_REPORT.md`.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_DEBUG` | `True` | Local zero-config; set `False` for production |
| `DJANGO_SECRET_KEY` | dev-only key in DEBUG | **Required** when DEBUG is false; app refuses to start with the dev key |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost,.ngrok-free.dev` | Comma-separated host allowlist |
| `DJANGO_CORS_ALLOWED_ORIGINS` | localhost:8000 + ngrok wildcard | Browser origins allowed to call the API |
| `DJANGO_SECURE_SSL_REDIRECT` | `False` | Enable HTTPS redirect and proxy header when behind TLS |
| `GEOCODER_USER_AGENT` | see `.env.example` | Contact address required by Nominatim policy |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | Routing provider base URL |
| `ROUTING_CONNECT_TIMEOUT` | `5` | Routing connect timeout (seconds) |
| `ROUTING_READ_TIMEOUT` | `25` | Routing read timeout (seconds) |

With `DJANGO_DEBUG=False`, `SecurityMiddleware`, secure cookies,
`X-Frame-Options: DENY`, referrer policy and no-sniff headers are enabled.
External failures return `502`, malformed input `400`, infeasible routes `422`,
and unexpected errors a generic `500` with the detail logged server-side only.

---

## 4. Data import and quality

`import_fuel_data` reads the supplied CSV and writes **7,505** USA station rows
(8,151 raw rows − 26 whole-row duplicates − 620 non-USA rows). Important: a
re-import keeps the primary key of every unchanged row, so purchased geocoding
evidence (`geocode_provider`, `match_quality`, `matched_address`,
`geocode_attempts`, `geocoded_at`) is never lost.

| Metric | Count |
| --- | ---: |
| Total station records | 7,505 |
| Geocoded with valid coordinates | 4,705 (62.69%) |
| Verified / address-consistent (default optimizer pool) | 896 |
| Ambiguous / low-confidence / city-mismatch (excluded by default) | 3,809 |
| No coordinates (honestly unmatched) | 2,800 |
| Duplicate coordinate pairs / affected records | 668 / 2,501 |

Full breakdown: `FULL_GEOCODING_REPORT.md`, `docs/geocoding_quality_report.csv`,
`docs/all_stations_geocoded.csv`, `docs/unmatched_stations.csv`,
`docs/duplicate_coordinate_summary.json`. Free-form highway-intersection
addresses cannot be resolved by free geocoders; they stay unmatched rather than
being assigned a city centroid. `station_quality="ambiguous"` exists strictly
as a diagnostic lens and is never the API default.

---

## 5. API reference

**Endpoint:** `POST /api/route/`

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `start_location` | string | yes | 1–500 chars, no control characters |
| `destination` | string | yes | Must differ from origin (case/whitespace-insensitive) |
| `station_quality` | enum | no | `verified` (default) or `ambiguous` (diagnostic only) |

```json
{ "start_location": "Chicago, IL, USA", "destination": "Houston, TX, USA" }
```

Successful `200` response highlights:

- `route`: `distance_miles`, `duration_minutes`, full GeoJSON `geometry`, `provider`
  (`osrm` first call, `cache:osrm` afterwards)
- `candidate_set`: `station_quality`, `verified_only`, `candidate_count`, description
- `start` / `destination`: resolved display name, state, coordinates
- `fuel_stops`: id, name, address, price, gallons to buy, leg distances, cost
- `cost_breakdown`: full-precision per-leg gallons and cost (auditable against CSV)
- `fuel_accounting`: initial/ending/consumed/purchased gallons
- `total_gallons`, `total_fuel_cost`, `currency`, `assumptions`

Error contract: `400` invalid input (with field `details`), `422` no feasible
500-mile chain, `502` external service unavailable, `500` generic safe message.

Three ready-to-run requests are in `postman_collection.json`: Chicago→Houston
(default), New York→Washington DC (short route), and Chicago→Houston in explicit
diagnostic `ambiguous` mode.

---

## 6. Algorithm

1. **Candidate selection.** Stations are fetched in one indexed query using a
   bounding box widened by 25 miles, restricted to verified qualities. OSRM
   geometry is evenly sampled to ≤1,500 points; NumPy-vectorized haversine
   projection computes along-route/off-route distance for every station at
   once. Only stations ≤25 miles from the route survive; the cheapest rack
   wins for a repeated OPIS id. Results are sorted by `(along_miles, id)`.
2. **Optimization.** A DAG shortest-path dynamic program considers all legal
   predecessor→successor legs (≤500 miles). Cost of a leg is
   `miles / 10 × price_at_source`. Exact ties are resolved deterministically:
   **fewest stops, then earliest station along the route** — so a zero-cost
   collinear stop cannot survive and repeated requests are byte-identical.
3. **Fuel accounting.** The vehicle starts empty and ends empty, buying exactly
   the fuel for the next leg at the leg's source. The first leg is priced at the
   departure state's CSV median (fallback: national median). Tank capacity is
   50 gallons; a leg above 500 miles is rejected.

### Correctness verification

`python -m scripts.independent_verification` re-implements projection and the DP
in plain Python, reads the saved API response, and checks every chosen station
against the untouched CSV. It does **not** import the production optimizer.
Saved evidence: `docs/independent_verification_verified_only.json`.

| Check | Result |
| --- | ---: |
| Route distance | 1,079.513081 mi |
| Verified pool / bbox / final candidates | 896 / 184 / 38 |
| Feasible chains examined to destination | 269,524,178,176 |
| Independent global minimum | $326.87181237853486 |
| API total | $326.87 |
| Chosen station ids | 7501, 3029, 7065, 6987, 7464 |
| Longest leg | 316.269072 mi (≤500) |
| CSV identity/price check for all stops | passed |
| Purchased vs consumed gallons | equal to 1e-5 |

---

## 7. Performance

`python -m scripts.benchmark_api` times 25 in-process `POST /api/route/` calls on
a warm cache; **all external HTTP calls are patched to raise**, so the numbers
measure only Django + SQLite + NumPy work. Raw data: `docs/api_benchmark.json`.

| Metric | Value |
| --- | ---: |
| Average | 284.95 ms |
| Median | 277.41 ms |
| p95 | 518.21 ms |
| Min / max | 144.14 / 534.92 ms |
| DB queries per request | 5 |
| External HTTP calls | 0 |
| Response size | 262,277 bytes (full geometry) |
| Python | 3.13.15 |

A fresh route makes **one** OSRM call (stored via race-safe `get_or_create`);
a repeat makes zero. Geocoding is cached in `GeocodedLocation`. The composite
index `fuelapi_verified_corridor_idx` covers the default candidate query.
Vectorizing projection reduced the average from ~685 ms to ~285 ms in the same
environment without changing any stop or cost.

---

## 8. Tests

```powershell
python manage.py test fuel_api -v 1
# Ran 57 tests ... OK (external APIs mocked; no network calls)

node --test static/fuel_api/navigation.test.mjs
# 15 simulated-GPS navigation tests ... pass
```

Coverage includes normal routes, same origin/destination, invalid and malformed
input, no stations, no feasible route, 500-mile boundaries, fuel arithmetic,
duplicate racks, missing coordinates, routing timeout, cache hit/miss, malformed
route payload, CSV re-import evidence preservation, city-mismatch downgrade,
deterministic ties, safe 500 errors, and four concurrent requests sharing one
cache row.

---

## 9. Evidence index

- `FINAL_QUALITY_REPORT.md` — code-level audit and fix list
- `SMART_VOICE_NAVIGATION_REPORT.md` — voice/GPS architecture, tests and limitations
- `FULL_GEOCODING_REPORT.md` — full 7,505-record data-quality audit
- `docs/independent_verification_verified_only.json` — independent optimum proof
- `docs/api_benchmark.json` — latency/query measurements
- `docs/api_response_verified_only.json` — live Chicago→Houston response
- `docs/api_response_ambiguous_diagnostic.json` — diagnostic-mode response
- `LOOM_SCRIPT.md` — 5-minute walkthrough script
- `postman_collection.json` — three API examples

## 10. Known limitations

- Western-US highway-intersection addresses are poorly covered by free
  geocoders; very long coast-to-coast trips can honestly return `422`.
- No partial refuelling: each stop buys exactly the next leg's fuel.
- The public OSRM demo endpoint is rate-limited; use a dedicated instance for
  production traffic.
- `ambiguous` mode exists for inspection only and can produce slower, cheaper-
  looking plans built on low-confidence coordinates — never use it for decisions.

No changes were pushed to GitHub and no submission was made; local work is
intentionally left for review and approval.
