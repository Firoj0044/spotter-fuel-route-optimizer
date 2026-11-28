# FULL_GEOCODING_REPORT.md — Smart Fuel Route Optimizer

**Date:** 2026-11-28
**Project:** existing Django project (`fuel_optimizer`) — no separate demo, no deleted stations, no changed IDs.

## 1. Exact counts

| Metric | Count |
|---|---:|
| Total station records in DB | 7,505 |
| Geocoded with valid coordinates (all quality levels) | 4,705 |
| Verified, address-consistent (default optimizer set) | 896 |
| Ambiguous / low-confidence matches (default-excluded) | 3,809 |
| Unmatched (no coordinates) | 2,800 |
| City/state consistency flags (subset of ambiguous) | 210 |
| Exact matches | 84 |
| Non-exact Census matches | 837 |
| POI exact / fuzzy matches | 812 |
| Invalid coordinates | 0 |
| Duplicate coordinate pairs | 668 |
| Records sharing a duplicate coordinate | 2,501 |

**Successful match rate: 62.69% (4,705 / 7,505).**

The four requested labels are not four disjoint buckets. The disjoint split is
**896 verified + 3,809 ambiguous/low-confidence +
2,800 unmatched = 7,505**. The 210
city/state mismatches are already included in the ambiguous count; they are
called out separately because they are known-bad coordinates.

This is **not** 7,505 / 7,505. No coordinate was invented, no city centroid was
substituted, and no random point was assigned. Records that could not be
verified remain `no_match` with null latitude/longitude.

## 2. Database audit

- Original CSV: `data/fuel-prices-for-be-assessment.csv` — **8,151 raw rows**.
- 26 genuine whole-row duplicates removed → 8,125 rows.
- 620 rows with a non-USA state skipped → **7,505 station records** in the DB.
- Distinct racks/prices for the same OPIS id are deliberately kept.
- All original station IDs (`id`) and `opis_id` values were preserved; nothing
  was deleted. Before this work **588** stations had coordinates and
  **6,917** did not.
- New persistent fields added via migration `0002`: `geocode_provider`,
  `match_quality`, `matched_address`, `geocode_attempts`, `geocoded_at`.

## 3. Geocoding method

1. **Primary US Census Batch Geocoder** — one batch containing all 7,505
   eligible records, endpoint `https://geocoding.geo.census.gov/geocoder/locations/addressbatch`,
   benchmark `Public_AR_Current`. (The `returntype/addressbatch` URL in the task
   returns 404; the working official endpoint is `/locations/addressbatch`.)
   Parsed X=longitude, Y=latitude, match type, matched address and match status.
2. **Normalized variant passes** (same official batch endpoint) for unresolved
   rows: highway abbreviations (`I-`/`US-`/`SR-` → Interstate/US Highway/State
   Road), exit stripping, highway-pair reordering, exit+city, station name+city.
3. **OpenStreetMap Overpass** (`maps.mail.ru` mirror) — per-state fuel/service POIs
   matched to station name + city, used only for genuine POI name matches;
   ties or missing city are flagged `ambiguous`.
4. **QC before saving** — lat/lon range check and USA state bounding boxes
   (AK and HI handled separately); out-of-range results discarded.

## 4. Results by provider (geocoded records only)

| Provider | Count |
|---|---:|
| OpenStreetMap Overpass | 3,574 |
| US Census Batch | 511 |
| US Census Batch (county_road) | 4 |
| US Census Batch (exit_city) | 7 |
| US Census Batch (highways_city) | 120 |
| US Census Batch (name_city) | 19 |
| US Census Batch (no_exit) | 82 |
| US Census Batch (normalized) | 191 |
| US Census Batch (reversed) | 56 |
| US Census Batch (state_highway) | 141 |

## 5. Results by match quality (geocoded records only)

| Quality | Count |
|---|---:|
| ambiguous | 2,762 |
| city_mismatch | 210 |
| exact | 84 |
| non_exact | 837 |
| poi_exact | 613 |
| poi_fuzzy | 199 |

## 6. Results by state

| State | Records | Geocoded | Rate |
|---|---:|---:|---:|
| AL | 170 | 119 | 70.0% |
| AR | 125 | 78 | 62.4% |
| AZ | 163 | 79 | 48.5% |
| CA | 16 | 9 | 56.2% |
| CO | 103 | 69 | 67.0% |
| CT | 27 | 7 | 25.9% |
| DE | 18 | 10 | 55.6% |
| FL | 220 | 163 | 74.1% |
| GA | 311 | 219 | 70.4% |
| IA | 233 | 170 | 73.0% |
| ID | 65 | 33 | 50.8% |
| IL | 748 | 494 | 66.0% |
| IN | 238 | 139 | 58.4% |
| KS | 132 | 43 | 32.6% |
| KY | 122 | 49 | 40.2% |
| LA | 196 | 82 | 41.8% |
| MA | 44 | 21 | 47.7% |
| MD | 64 | 38 | 59.4% |
| ME | 30 | 23 | 76.7% |
| MI | 327 | 206 | 63.0% |
| MN | 175 | 156 | 89.1% |
| MO | 250 | 125 | 50.0% |
| MS | 141 | 80 | 56.7% |
| MT | 44 | 20 | 45.5% |
| NC | 195 | 140 | 71.8% |
| ND | 59 | 34 | 57.6% |
| NE | 111 | 64 | 57.7% |
| NH | 23 | 14 | 60.9% |
| NJ | 112 | 55 | 49.1% |
| NM | 107 | 57 | 53.3% |
| NV | 71 | 42 | 59.2% |
| NY | 158 | 88 | 55.7% |
| OH | 263 | 155 | 58.9% |
| OK | 182 | 84 | 46.2% |
| OR | 29 | 8 | 27.6% |
| PA | 217 | 151 | 69.6% |
| RI | 2 | 1 | 50.0% |
| SC | 182 | 137 | 75.3% |
| SD | 62 | 33 | 53.2% |
| TN | 162 | 101 | 62.3% |
| TX | 790 | 554 | 70.1% |
| UT | 98 | 62 | 63.3% |
| VA | 205 | 143 | 69.8% |
| VT | 16 | 13 | 81.2% |
| WA | 97 | 48 | 49.5% |
| WI | 297 | 240 | 80.8% |
| WV | 39 | 19 | 48.7% |
| WY | 66 | 30 | 45.5% |

## 7. Limitations

- Highway-intersection addresses (e.g. `I-44, EXIT 283 & US-69`) are not street
  addresses; most cannot be resolved to a specific station by any free
  geocoder. They stay unmatched rather than being assigned a city centroid.
- Station names are frequently duplicated across a state; POI matches with a
  name tie or missing city are flagged `ambiguous`.
- Census `Non_Exact` matches are flagged `ambiguous` and are **excluded from
  default route optimization**. They remain in the database for inspection.
- Two OSM POI rows used `addr:city="i"`. Since a one-character city is not
  usable evidence, a final consistency pass downgraded them from `poi_exact`
  to `ambiguous`; no coordinates or IDs were invented or changed.
- **210** records resolved to a different city/state than the CSV
  row (for example a Mount Vernon, IL station matched to Herrin, IL). They are
  retained with `match_quality=city_mismatch`, counted inside the ambiguous
  group, and are **excluded from route optimization** so a bad coordinate
  cannot change the chosen stops.
- A paid provider (Google Geocoding, Bing, or a commercial POI dataset) with an
  API key would likely raise coverage substantially. **An API key has not been
  provided, so none was used.** If you supply one, I can add a provider pass.

## 8. Output files

- `docs/all_stations_geocoded.csv` — all 7,505 stations, original IDs preserved.
- `docs/unmatched_stations.csv` — 2,800 records still without coordinates.
- `docs/geocoding_quality_report.csv` — counts by status, provider, quality and state.

## 9. Map / optimizer

The default optimizer query accepts only `geocode_status=matched` records with
`match_quality` in `exact`, `poi_exact` or `poi_fuzzy`, i.e. the
**896** verified, address-consistent stations. Ambiguous,
non-exact and city/state-mismatch records are never used by default; they can be
inspected with the optional API field `station_quality="ambiguous"`, which is a
diagnostic mode only. Corridor filtering is unchanged: a station must
project within **25 miles** of the route geometry and each leg must be **at
most 500 miles**, so out-of-corridor stations cannot be selected.
