# FINAL_QUALITY_REPORT.md — Smart Fuel Route Optimizer

**Date:** 2026-11-28
**Scope:** final production-quality review of the existing Django project only. No demo project, no UI redesign, no GitHub push.
**Case route:** Chicago, IL, USA → Houston, TX, USA.

## 1. Verdict

The default optimizer now uses **only verified, address-consistent stations**. Ambiguous, non-exact and city/state-mismatch records remain in the database for inspection, but they are never used by normal route planning.

No station, station ID, OPIS ID, rack ID or price was deleted or invented. No city centroid or random coordinate was assigned. Two OSM rows that used `addr:city="i"` were found to be false positives and were changed from `poi_exact` to `ambiguous`; their coordinates and IDs were not changed, and they are now excluded from default planning.

| Check | Result |
|---|---|
| Default candidate set | 896 verified, address-consistent stations |
| Ambiguous/low-confidence stations in default plan | **0** |
| Chicago → Houston distance | 1,079.513081 mi (live OSRM and cached OSRM agree exactly) |
| Optimal verified-only cost | **$326.87** (full precision $326.8718123785) |
| Fuel consumed | 107.951308 gal |
| Fuel purchased | 107.951308 gal |
| Initial/ending fuel | 0.0 / 0.0 gal |
| Maximum segment distance | **316.269 mi** (all legs ≤ 500 mi) |
| Django tests | **57 passed** (after adding edge/concurrency regressions) |
| GitHub push | Not done; local work only |

## 2. Station classification — exact counts

The four requested labels overlap; they are not four disjoint buckets.

| Disjoint bucket | Count | In default optimizer? |
|---|---:|---|
| Verified, address-consistent | 896 | Yes |
| Ambiguous / low-confidence | 3,809 | No |
| Unmatched, no coordinates | 2,800 | No |
| **Total** | **7,505** | — |

Verified breakdown: 84 `exact` + 613 `poi_exact` + 199 `poi_fuzzy` = **896**.
Ambiguous breakdown: 2,762 `ambiguous` + 837 `non_exact` + 210 `city_mismatch` = **3,809**.

The **210 city/state mismatch records are a subset of the 3,809 ambiguous records**, not an extra 210 added on top. All 210 are already excluded by the default verified-only filter. There is no overlap between verified and ambiguous, and no unmatched row has coordinates.

A final strict city-evidence check reduced the raw `matched` count from 898 to 896. The two affected rows were OSM POI matches whose provider city was the single character `i`:

- id 259, OPIS 1546, SHELL (Dilley, TX)
- id 4251, OPIS 68803, SHELL (Madisonville, TX)

Both had the same OSM node as `matched_address` and were downgraded to `ambiguous`.

## 3. Code and API changes

1. `fuel_api/services/geocoding_qc.py`
   - Added explicit `VERIFIED_QUALITIES` and `AMBIGUOUS_QUALITIES`.
   - Added `normalize_candidate_mode`, `is_verified_station`, `is_ambiguous_station` and `verified_address_consistent`.
   - `city_matches` now returns `None` when the provider city is shorter than three characters, so values such as `i` cannot act as city evidence.
2. `fuel_api/services/fuel_optimizer.py`
   - `find_candidates(..., station_quality="verified")` is verified-only by default.
   - `station_quality="ambiguous"` is an explicit diagnostic mode; it is never used unless requested.
3. `fuel_api/serializers.py` and `fuel_api/views.py`
   - Optional request field `station_quality`, choices `verified` (default) and `ambiguous`.
   - Response includes `candidate_set` showing the selected mode and whether the plan is verified-only.
4. `fuel_api/management/commands/enforce_verified_addresses.py`
   - Reproducible audit command with `--dry-run`; it downgrades verified rows that lack positive city/state evidence.
5. Tests and documentation
   - Tests added for verified-only default filtering, opt-in ambiguous mode, mode validation and strict city evidence.
   - `README.md` and `FULL_GEOCODING_REPORT.md` updated; the stale statement that ambiguous stations were usable by default was removed.

Optional diagnostic request:

```json
{
  "start_location": "Chicago, IL, USA",
  "destination": "Houston, TX, USA",
  "station_quality": "ambiguous"
}
```

Omitting `station_quality` gives the verified-only production plan.

## 4. Duplicate-coordinate investigation

Duplicates were grouped by the same `(latitude, longitude)` used for the API display, six decimals. Exact-float grouping gives the same result.

| Metric | Count |
|---|---:|
| Geocoded records | 4,705 |
| Unique coordinate pairs | 2,872 |
| Duplicate coordinate pairs | 668 |
| Records sharing a duplicate coordinate | 2,501 |
| Extra records beyond the first in each group | 1,833 |

Classification of the 668 groups / 2,501 records:

| Classification | Groups | Records | Interpretation |
|---|---:|---:|---|
| Distinct low-confidence geocoding collapse | 430 | 1,889 | Incorrectly duplicated geocoding results; different OPIS ids/cities collapsed onto one point. Excluded from default. |
| Same station, low-confidence coordinate | 113 | 293 | Same OPIS and identity; duplicate rack rows, but coordinate itself is low confidence. Excluded from default. |
| Same OPIS, low-confidence name variants | 27 | 72 | Same OPIS with text variants such as `TRAVEL CENTER` / `TRAVEL CENTERS`. Excluded from default. |
| Distinct verified stations co-located | 47 | 117 | Legitimate co-located/corner locations; all positively matched and city-consistent. Usable. |
| Same OPIS, verified name variants | 12 | 28 | Legitimate duplicate name forms at one verified location. Usable. |
| Same verified station rack rows | 39 | 102 | Legitimate rack/price rows for one OPIS id. Usable. |

The strongest incorrect-duplication example is the group at `37.378651, -79.15388`: **61** distinct `QUARLES` OPIS ids in 38 different Virginia cities were all assigned one OSM node. All 61 are `ambiguous` and are therefore withheld from default optimization. Nothing was deleted.

Full group-by-group evidence: `docs/duplicate_coordinate_groups.csv` and `docs/duplicate_coordinate_summary.json`.

## 5. Chicago → Houston final verified-only result

Request: `POST /api/route/` with no `station_quality`, so the verified-only default applies.

| Measure | Value |
|---|---:|
| Route distance (display / exact) | 1,079.5 / 1,079.513081 mi |
| Duration | 1,185.9 min |
| Geometry points | 11,344 |
| Optimal stops | 5 (equal-cost zero-value collinear stop removed deterministically) |
| Total fuel consumed | 107.95 gal (exact 107.951308) |
| Total fuel purchased | 107.951308 gal |
| Total cost | **$326.87** (exact $326.8718123785) |
| Initial / ending fuel | 0.0 / 0.0 gal |
| Longest leg | **316.269 mi** |

### Selected stops and full-precision legs

| Source | OPIS | Name / City | Price | Miles | Gallons | Cost |
|---|---:|---|---:|---:|---:|---:|
| Departure median (IL) | — | Origin — IL median | $3.449000 | 9.022 | 0.902230 | $3.111792 |
| 7501 | 73127 | Gas N Wash, Chicago, IL | $3.399000 | 141.785 | 14.178474 | $48.192634 |
| 3029 | 66122 | Road Ranger #139, Tuscola, IL | $3.229000 | 49.556 | 4.955568 | $16.001528 |
| 7065 | 72592 | QuikTrip #7191, Effingham, IL | $2.999000 | 316.269 | 31.626907 | $94.849095 |
| 6987 | 72503 | QuikTrip #7151, West Memphis, AR | $2.999000 | 274.082 | 27.408189 | $82.197158 |
| 7464 | 73074 | Racetrac #2641, Texarkana, TX | $2.857333 | 288.799 | 28.879940 | $82.519606 |
| **Total** | | | | **1,079.513** | **107.951308** | **$326.871813** |

The summed leg gallons/cost above use six-decimal display rounding; the authoritative unrounded values are 107.951308 gal and $326.8718123785.

Price checks against `data/fuel-prices-for-be-assessment.csv`:

- OPIS 72592 has racks at 3.199 and 2.999; the cheapest 2.999 rack was used.
- OPIS 73074 raw CSV price is 2.85733333; the DB stores 2.857333. This disclosed 6-decimal rounding changes the total by less than $0.001 and is not fabricated data.

## 6. Independent optimization verification

A separate audit script recomputed the result without importing the app's `find_candidates` or `optimize_route` functions. It read the live DB and used independently written haversine, projection and DAG dynamic-programming code.

| Independent check | Result |
|---|---:|
| Full verified station pool | 896 |
| Verified stations in route bounding box | 184 |
| Verified stations within 25-mile corridor | 38 |
| Feasible chains ending at Houston | 269,524,178,176 |
| Independent global minimum cost | $326.8718123785 |
| API chain cost recomputed independently | $326.8718123785 |
| Live OSRM distance vs cached distance | identical, delta 0.0 |
| Maximum leg | 316.269 mi |
| Consumed / purchased / ending fuel | 107.951308 / 107.951308 / 0.0 gal |

An earlier run included station 186 (Pilot #171, Oakwood, IL) at the same
$3.399 price as station 7501, giving a zero-cost tie: `7501 → 3029` costs
exactly the same as `7501 → 186 → 3029`. The optimizer now resolves equal-cost
chains deterministically by **fewest stops, then earliest station along the
route**, so the redundant collinear stop is removed and both the API and the
independent verifier select the same 5-stop chain at the same global minimum.
This is a tie-breaking rule, not a pricing change — every stop still exists in
the CSV at its original price.

Evidence files:

- `docs/api_response_verified_only.json`
- `docs/api_response_ambiguous_diagnostic.json`
- `docs/independent_verification_verified_only.json`
- `docs/all_stations_geocoded.csv`
- `docs/unmatched_stations.csv`
- `docs/geocoding_quality_report.csv`
- `docs/duplicate_coordinate_groups.csv`
- `docs/duplicate_coordinate_summary.json`

## 7. Tests

Command:

```powershell
.\.venv\Scripts\python.exe manage.py test fuel_api -v 1
```

Result: **57 tests passed in ~2.9 s**, no system-check issues. Tests cover geometry, fuel accounting, optimizer feasibility, API modes, geocoding QC, persistence, routing, CSV import, malformed input, timeout handling, deterministic ties, safe 500 errors and four concurrent requests sharing one cache row. All external HTTP is mocked.

## 8. Remaining limitations

- 2,800 records still have no coordinates; free geocoders could not resolve their highway-intersection addresses. They were not assigned invented points.
- 3,809 low-confidence records are retained for inspection but excluded from default planning.
- The first leg is priced at the departure state median (IL $3.449) because the CSV has no origin station.
- OSRM demo has no SLA; the route is cached, and the live check matched the cached distance exactly.
- CSV prices have up to eight decimals while the DB stores six; the effect is below $0.001.
- No traffic, taxes, brand differences or real-time prices are modelled.

## 9. Browser preview and delivery state

- Map preview: `http://127.0.0.1:8000/map/` — verified in a real browser after
  restarting the dev server with the final code. The map UI was not redesigned.
- Live browser check: Chicago → Houston returned 5 stops, $326.87, 1,079.5 mi,
  an empty error status, one MapLibre canvas and **33 OpenFreeMap tile/style
  requests, all HTTP 200**. No "access blocked" or blank-basemap error.
- The earlier `--noreload` server was serving the pre-tie-fix 6-stop response;
  it was stopped and restarted so the preview matches the saved API JSON.
- No push to GitHub was performed. `master` is locally ahead of `origin/master`
  by the earlier audit commit only; all final-review changes remain local and
  await approval.
