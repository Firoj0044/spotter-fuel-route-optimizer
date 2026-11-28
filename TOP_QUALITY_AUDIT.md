# TOP_QUALITY_AUDIT.md — Smart Fuel Route Optimizer

**Date:** 2026-11-28
**Scope:** the existing `fuel_optimizer` Django project only. No demo project was
created, the UI was not redesigned, no station was deleted or invented, and
**nothing was pushed to GitHub or submitted**.
**Case route:** Chicago, IL, USA → Houston, TX, USA.

---

## Verdict

The project now behaves as a production-grade assessment submission: the
optimizer is globally optimal and deterministic, default planning uses only
verified address-consistent stations, external calls are cached and bounded,
errors are safe, data lineage is preserved, and the behaviour is backed by
57 passing tests plus independent verification and browser evidence.

| Headline check | Verified result |
| --- | --- |
| Tests | **57 passed in 3.319 s**, 0 system-check issues |
| Chicago → Houston | 1,079.513081 mi, **5 stops**, **$326.87** |
| Global optimum (independent code) | **$326.87181237853486** — identical to API chain cost |
| Longest leg | 316.269072 mi (limit 500) |
| External routing calls per request | 1 on cache miss, **0** on cache hit |
| Cached API latency | avg **284.95 ms**, p95 **518.21 ms**, 5 DB queries |
| Default station pool | 896 verified only; 0 ambiguous records |
| Data audit | **7,505 / 7,505** records classified, none invented |
| Browser map | real OpenFreeMap tiles, 33/33 requests HTTP 200 |
| GitHub push / submission | **not performed** — awaiting approval |

---

## Phase 1 — Full code audit and fixes

Every app, model, serializer, view, service, utility, middleware, management
command, migration and test was inspected. Fixes applied (no dead code removed
without verification):

- **`services/fuel_optimizer.py`**: explicit `order_by("id")` in the candidate
  query and explicit sort by `(along_miles, station_id)`; deterministic tie rule
  (fewest stops, then earliest station) so zero-cost collinear stops no longer
  appear and repeated requests are byte-identical; input guards for
  non-finite/zero distance and non-positive prices; batched NumPy projection
  (`_project_many`) replacing a per-station Python loop.
- **`services/routing.py`**: finite/malformed payload validation before cache or
  response; `(5 s, 25 s)` connect/read timeouts; race-safe `get_or_create` with
  short retries for transient SQLite write locks; `cache:osrm` provider label.
- **`services/geocoding.py`**: `parse_batch_response` now keeps Census match type
  and matched address; `geocode_stations` persists `geocode_provider`,
  `match_quality`, `matched_address`, `geocode_attempts` and `geocoded_at`, and
  downgrades city mismatches to `ambiguous`; Nominatim throttle is
  thread-safe.
- **`services/fuel_data.py`**: re-import now preserves primary keys of identical
  rows so purchased geocoding evidence survives; invalid OPIS ids are counted
  and skipped rather than crashing the import.
- **`views.py` / `serializers.py`**: real field-level validation errors instead
  of one hardcoded message; same origin/destination rejected with `400`;
  control characters rejected; `station_quality` limited to `verified` /
  `ambiguous` with `verified` default.
- **`models.py`**: added composite index `fuelapi_verified_corridor_idx` on
  `(geocode_status, match_quality, latitude, longitude)` via migration `0003`;
  type hints and docstrings added consistently.

Before the fix, the live plan contained 6 stops including a zero-cost tie at
station 186; after the fix it contains the equivalent 5-stop chain at the exact
same global minimum.

## Phase 2 — Independent correctness verification

`scripts/independent_verification.py` deliberately does **not** import
`find_candidates` or `optimize_route`. It re-implements great-circle projection
and the DAG dynamic program in plain Python, reads the saved API response, and
checks every chosen station's identity and price against the original CSV.

| Item | Value |
| --- | ---: |
| Verified pool / bbox / corridor | 896 / 184 / 38 |
| Feasible chains examined to destination | 269,524,178,176 |
| Independent minimum | $326.87181237853486 |
| API total | $326.87 |
| Independent vs API station ids | 7501, 3029, 7065, 6987, 7464 (identical) |
| Leg miles sum vs route distance | equal within 0.001 mi |
| Purchased vs consumed fuel | equal within 1e-5 gal |

Evidence: `docs/independent_verification_verified_only.json`.

## Phase 3 — External-call and query optimization

- One OSRM request per new coordinate pair, cached in `RouteCache`; repeated
  requests make **zero** external calls and report `provider: cache:osrm`.
- Geocoding results cached in `GeocodedLocation`; no repeated Census/Nominatim
  triples for known queries.
- Single indexed bounding-box query for station candidates — no N+1 queries.
- Dense 11,344-point OSRM geometry sampled to 1,419 points for projection while
  the API still returns the full geometry.
- Vectorized projection reduced average cached latency from ~685 ms to ~285 ms
  with no change to stops or cost.
- Benchmark (`scripts/benchmark_api.py`, 25 warm-cache iterations, all external
  HTTP patched to raise): avg 284.95 ms, median 277.41 ms, p95 518.21 ms,
  min 144.14 ms, max 534.92 ms, 5 DB queries, 0 external calls, 262,277-byte
  response, Python 3.13.15. Evidence: `docs/api_benchmark.json`.

## Phase 4 — Data audit of all 7,505 records

| Bucket | Count |
| --- | ---: |
| Total USA station records | 7,505 |
| Geocoded with valid coordinates | 4,705 (62.69%) |
| Verified / address-consistent (default pool) | 896 |
| Ambiguous / non-exact / city-mismatch (default-excluded) | 3,809 |
| No coordinates (honestly unmatched) | 2,800 |
| Duplicate coordinate pairs / records affected | 668 / 2,501 |
| Invalid coordinates | 0 |

- Provider and match-quality fields, matched addresses and original CSV prices
  are retained in the database and exported to `docs/all_stations_geocoded.csv`.
- 2,800 unmatched records are listed in `docs/unmatched_stations.csv`; free
  geocoders cannot resolve free-form highway-intersection addresses. No city
  centroid or random point was ever assigned.
- 668 duplicate coordinate groups were classified in
  `docs/duplicate_coordinate_summary.json` and
  `docs/duplicate_coordinate_groups.csv`; 570 groups are low-confidence
  collapses (excluded by default) and 98 groups are legitimate co-located or
  rack rows for the same verified station.
- `station_quality="ambiguous"` remains an explicit diagnostic lens; the API
  default and production plan never use it.

Evidence: `FULL_GEOCODING_REPORT.md`, `docs/geocoding_quality_report.csv`.

## Phase 5 — Security review and hardening

- `DEBUG` is env-driven and defaults to local development; with
  `DJANGO_DEBUG=False` the app **refuses to start** with the placeholder secret
  and enables security middleware, secure cookies, no-sniff, referrer policy
  and `X-Frame-Options: DENY`.
- `ALLOWED_HOSTS` and browser origins are explicit allowlists. The previous
  wildcard `Access-Control-Allow-Origin: *` was replaced by
  `config/middleware.SimpleCorsMiddleware`; non-browser clients without an
  `Origin` header are unaffected.
- `CsrfViewMiddleware` added; DRF `APIView` remains CSRF-exempt as designed for
  a JSON API.
- `config/exception_handler.py` returns a generic `500 {"error": "Internal
  server error"}` for unhandled errors and logs the traceback server-side only.
  Tests assert that no secret text reaches the response.
- Input length, control characters, malformed JSON and invalid enum values are
  rejected with `400` and field details; routing failures are `502`, infeasible
  routes `422`.
- Dependency versions are pinned to maintained major ranges in
  `requirements.txt`. **No automated vulnerability scanner was available or
  run** in this environment — see remaining improvements.

## Phase 6 — Tests and edge cases

57 tests, all external HTTP mocked, full suite passing:

normal route; same origin/destination; invalid and malformed input; no
stations; no feasible route; exact 500-mile boundary; fuel arithmetic; duplicate
racks; missing coordinates; routing timeout; cache hit/miss; malformed route
payload; CSV re-import evidence preservation; city-mismatch downgrade;
deterministic equal-cost ties; safe 500 errors; and four concurrent requests
sharing a single cache row without duplicate writes.

No pre-existing test was deleted; the new regressions live in
`fuel_api/tests/test_production_quality.py` and `test_geocoding_qc.py`.

## Phase 7 — Documentation

`README.md` rewritten with architecture map, stack table, environment variable
reference, install/migration/import commands, data-quality table, API contract
and error codes, algorithm and tie rule, independent verification results,
benchmark methodology, test instructions, evidence index and limitations.

## Phase 8 — Demo material

- `postman_collection.json`: three realistic requests — default verified
  Chicago→Houston, short New York→Washington DC, and opt-in diagnostic
  `ambiguous` mode.
- Live demo verified through `POST /api/route/` and the browser at
  `http://127.0.0.1:8000/map/`: 5 stops, $326.87, real MapLibre canvas, 33
  OpenFreeMap tile/style requests all HTTP 200, no error banner. The old
  `--noreload` server was restarted so the preview matches the final code.
- `LOOM_SCRIPT.md`: a clear under-5-minute walkthrough with exact things to
  show. **No recording was made and nothing was published without approval.**

## Phase 9 — Evidence and delivery state

| Artifact | Purpose |
| --- | --- |
| `FINAL_QUALITY_REPORT.md` | code-level audit, stop table, duplicate classification |
| `FULL_GEOCODING_REPORT.md` | all 7,505 records, provider/quality/state breakdown |
| `docs/independent_verification_verified_only.json` | global-optimum proof |
| `docs/api_benchmark.json` | latency/query measurements |
| `docs/api_response_verified_only.json` | live verified plan |
| `docs/api_response_ambiguous_diagnostic.json` | diagnostic opt-in plan |
| `docs/*stations*.csv`, `docs/duplicate_*` | record-level data evidence |
| `scripts/` | reproducible verifier, benchmark and report generators |

Working tree: 15 tracked files modified and 22 new files/directories added; the
prior local commit is `aa88663`. Nothing was pushed; the final state is
intentionally left uncommitted for review.

### Remaining improvements (not claimed as done)

- Run `pip-audit` / Dependabot against `requirements.txt` in an environment
  that has network access; no automated dependency scan was performed here.
- Add a dedicated OSRM instance and a caching proxy before production traffic.
- A paid geocoding/POI provider could raise the 62.69% match rate; none was used
  because no API key was supplied.
- Model partial refuelling, traffic, taxes and real-time prices if the brief
  expands beyond the supplied static CSV.
- Optionally add CI to run the 57 tests and the independent verifier on every
  push.

**Final state: ready for review. No GitHub push, no Teamtailor action, and no
final submission have been made — waiting for explicit approval.**
