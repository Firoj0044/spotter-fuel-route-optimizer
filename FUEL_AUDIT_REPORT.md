# FUEL_AUDIT_REPORT.md — Smart Fuel Route Optimizer

**Audit date:** 2026-11-27  
**Test case:** Chicago, IL, USA → Houston, TX, USA  
**Method:** Fresh live API call, independent direct OSRM routing call, original CSV row matching, independent Census geocoding, and a separate exhaustive search over the same candidate stations. No UI changes were made.

> **Later change:** station geocoding coverage was expanded after this audit. The
> Chicago → Houston route and its cost therefore changed because more real
> stations became candidate stops. This report remains the audit of the state it
> tested; see `FULL_GEOCODING_REPORT.md` for the updated dataset and route.

## 1. Verdict

No critical mathematical or data error was found in the displayed route, fuel arithmetic, station prices, coordinates, segment feasibility, or optimizer choice. The displayed numbers are correct under the model's stated assumption: **the vehicle starts with 0 gallons and ends with 0 gallons**.

One reporting ambiguity was found and fixed: the API previously exposed `total_gallons` (fuel **consumed**) but did not explicitly state initial/ending fuel or fuel **purchased**. The API now returns a `fuel_accounting` object with both quantities. No displayed number changed.

## 2. Route distance

| Source | Miles |
|---|---:|
| API `route.distance_miles` (rounded for display) | 1079.5 |
| Exact value used by optimizer (`cache:osrm`) | 1079.513081 |
| Independent live OSRM call with the same coordinates | 1079.513 |
| Haversine sum of the returned 11,344-point geometry | 1080.252 |

The small 0.739-mile difference between OSRM's reported distance and the geometry haversine sum is normal: OSRM snaps to road segments and returns rounded geometry. The route distance is verified.

## 3. Gallons, fuel accounting and cost

- Exact distance ÷ 10 MPG = **107.951308 gallons consumed** → displayed as **107.95**.
- Initial fuel: **0.0 gallons** (assumption now explicit in the API).
- Ending fuel: **0.0 gallons**.
- Fuel purchased: **107.951308 gallons** = fuel consumed.
- Full-precision total cost: **$334.527519** → displayed as **$334.53**.
- If the vehicle instead started with a full 50-gallon tank and ended empty, only **57.951308 gallons** would need to be purchased on this trip; that alternative is **not** used because the CSV has no price at the origin and the exercise does not specify starting fuel.

**Important:** fuel consumed and fuel purchased are tracked separately now. They happen to be equal only because the model starts and ends empty.

## 4. Requested fuel-stop table

Prices are the exact CSV/DB values used in the calculation; the UI shows them rounded to 2 decimals. `Gallons Purchased`, `Leg Distance` and `Individual Cost` come from the API's full-precision `cost_breakdown`.

| Station | Address | Price | Gallons Purchased | Leg Distance | Individual Cost |
|---|---|---:|---:|---:|---:|
| Departure (origin assumption, IL median) | Origin — no CSV station | $3.449000 | 4.918584 | 49.186 mi | $16.964195 |
| SAVE (OPIS 243) | US-41 & SR-10, Lake Village, IN | $3.179000 | 21.875031 | 218.750 mi | $69.540723 |
| LITTLE NASHVILLE (OPIS 2640) | I-64, EXIT 50 & SR-127, Nashville, IL | $3.299000 | 29.276658 | 292.767 mi | $96.583694 |
| DK #13904 (OPIS 71945) | I-40 EXIT 233 & SR-261, Palestine, AR | $3.015667 | 23.001096 | 230.011 mi | $69.363646 |
| RACETRAC #2641 (OPIS 73074) | HWY 59 & FM 989, Texarkana, TX | $2.857333 | 6.662700 | 66.627 mi | $19.037551 |
| Quiktrip #7906 (OPIS 72695) | I-20, EXIT 617 & US-59, Marshall, TX | $2.837333 | 22.217241 | 222.172 mi | $63.037710 |
| **Total** | | | **107.951308** | **1079.513** | **$334.527519** |

The five stop cards in the UI show rounded values ($3.18, $3.30, $3.02, $2.86, $2.84 and 21.88, 29.28, 23.00, 6.66, 22.22 gallons), so their rounded sum can differ by a few cents from the full-precision total. The full-precision breakdown above is the authoritative calculation.

## 5. CSV and coordinate verification

Every selected station was matched in `data/fuel-prices-for-be-assessment.csv` by name, address, city, state and OPIS id. No coordinate or price was invented.

| Station | OPIS | CSV price (raw) | Stored price | Displayed |
|---|---:|---:|---:|---:|
| SAVE | 243 | 3.179 | 3.179 | $3.18 |
| LITTLE NASHVILLE | 2640 | 3.399 / **3.299** (two racks; cheaper rack chosen) | 3.299 | $3.30 |
| DK #13904 | 71945 | 3.01566666 | 3.015667 | $3.02 |
| RACETRAC #2641 | 73074 | 2.85733333 | 2.857333 | $2.86 |
| Quiktrip #7906 | 72695 | 2.83733333 | 2.837333 | $2.84 |

The database stores prices with 6 decimals; raw CSV rows have up to 8 decimals. This rounding changes the total by less than $0.001 and is not a fabricated value.

The CSV contains **no coordinate column**. Coordinates come from US Census geocoding of the CSV address. An independent Census `onelineaddress` check for all five addresses returned the same coordinates, with **0.000 miles** difference from the stored coordinates.

## 6. Segment and reachability checks

| Segment | Miles | ≤ 500 mi? |
|---|---:|---|
| Origin → SAVE | 49.186 | Yes |
| SAVE → LITTLE NASHVILLE | 218.750 | Yes |
| LITTLE NASHVILLE → DK #13904 | 292.767 | Yes |
| DK #13904 → RACETRAC #2641 | 230.011 | Yes |
| RACETRAC #2641 → Quiktrip #7906 | 66.627 | Yes |
| Quiktrip #7906 → Houston | 222.172 | Yes |

Longest leg: **292.767 miles**. Final leg: **222.172 miles**. Destination is reachable. Tank capacity (50 gallons = 500 miles at 10 MPG) is never exceeded because every leg is capped at 500 miles.

## 7. Optimization proof and alternatives

The app projected all geocoded stations within 25 miles of the route and found **23 candidates**. I independently enumerated **7,846,960 feasible stop chains** over those candidates using the same cost rule (`leg_miles / 10 × price at the leg's source`). The minimum cost found independently was **$334.527519**, exactly matching the API. The selected five-stop chain is therefore globally optimal for this candidate set.

Alternative feasible stops found along the same corridor:

| Position (mile) | Alternative | Price | Why not selected |
|---:|---|---:|---|
| 267.933 | Knapp Truck Stop | $3.299 | Same price as selected LITTLE NASHVILLE — a tie, same cost |
| 560.696 | LOVES TRAVEL STOP #275 | $3.315667 | More expensive than selected DK #13904 ($3.015667) |
| 636.921 | Several stations | $3.207333–$3.249 | More expensive; would raise cost |
| 824.435 | Station 299 | $3.109 | More expensive than neighbouring cheap stops |
| 857.330 | PUMP N PANTRY #15 | $2.899 | More expensive than selected Quiktrip ($2.837333) |
| 910.609+ | Stations 5929 / 2136 / 5694 | $2.959–$3.649 | More expensive or too late to improve the chain |

Some alternatives sit at the exact same projected mile post as a selected stop; adding them creates zero-mile legs and identical cost. The optimizer deterministically picks the cheapest OPIS record at that location.

## 8. Algorithm explanation

1. Project every geocoded station within a 25-mile corridor onto the route geometry; keep the cheapest rack per OPIS id.
2. Build DAG nodes: origin (price = departure state median from CSV), each candidate station (price = CSV price), and destination (price unused).
3. Add an edge between two nodes if the distance along the route is ≤ 500 miles.
4. Edge cost = `leg_miles / 10 × price_at_source_node`. This represents buying exactly the fuel for that leg at the leg's source.
5. Dynamic programming finds the minimum-cost path from origin to destination.
6. `cost_breakdown` records each leg's exact miles, gallons, price and cost; `fuel_accounting` records consumed vs purchased fuel.

## 9. Discovered issues and fixes

| Issue | Severity | Action |
|---|---|---|
| API exposed `total_gallons` (consumed) without explicit initial/ending fuel or purchased fuel | Reporting ambiguity | Fixed: added `fuel_accounting` with `initial_fuel_gallons`, `ending_fuel_gallons`, `total_fuel_consumed_gallons`, `total_fuel_purchased_gallons`; assumptions text updated |
| CSV prices have up to 8 decimals; DB stores 6 | Minor rounding | Disclosed in this report; impact < $0.001; no data fabricated |
| API `station_id` is a database id, not the CSV OPIS id | Documentation clarity | OPIS ids listed explicitly in this report |
| Only 588 of 7,505 USA stations geocoded successfully | Limitation | Routes with no feasible chain return HTTP 422 rather than invented coordinates |
| OSRM demo has no SLA | Limitation | One external call per coordinate pair is cached (`RouteCache`) |

No critical mathematical or data error required a numerical correction.

## 10. Tests

Command: `python manage.py test fuel_api -v 2`

Result: **Found 24 test(s) … Ran 24 tests … OK**. `System check identified no issues (0 silenced)`. Tests were re-run after the `fuel_accounting` change and pass.

## 11. Actual API response

Live request:

```http
POST http://127.0.0.1:8000/api/route/
Content-Type: application/json

{"start_location":"Chicago, IL, USA","destination":"Houston, TX, USA"}
```

Key response fields (geometry shortened here; full response saved in `docs/api_response_audit.json`):

```json
{
  "success": true,
  "route": {
    "distance_miles": 1079.5,
    "duration_minutes": 1185.9,
    "provider": "cache:osrm"
  },
  "vehicle": {"max_range_miles": 500, "miles_per_gallon": 10, "fuel_capacity_gallons": 50},
  "fuel_stops": [
    {"station_id": 60, "name": "SAVE", "address": "US-41 & SR-10", "city": "Lake Village", "state": "IN", "price_per_gallon": 3.18, "gallons_required": 21.88, "cost_usd": 69.54},
    {"station_id": 409, "name": "LITTLE NASHVILLE", "address": "I-64, EXIT 50 & SR-127", "city": "Nashville", "state": "IL", "price_per_gallon": 3.3, "gallons_required": 29.28, "cost_usd": 96.58},
    {"station_id": 6597, "name": "DK #13904", "address": "I-40 EXIT 233 & SR-261", "city": "Palestine", "state": "AR", "price_per_gallon": 3.02, "gallons_required": 23.0, "cost_usd": 69.36},
    {"station_id": 7464, "name": "RACETRAC #2641", "address": "HWY 59 & FM 989", "city": "Texarkana", "state": "TX", "price_per_gallon": 2.86, "gallons_required": 6.66, "cost_usd": 19.04},
    {"station_id": 7146, "name": "Quiktrip #7906", "address": "I-20, EXIT 617 & US-59", "city": "Marshall", "state": "TX", "price_per_gallon": 2.84, "gallons_required": 22.22, "cost_usd": 63.04}
  ],
  "fuel_accounting": {
    "initial_fuel_gallons": 0.0,
    "ending_fuel_gallons": 0.0,
    "total_fuel_consumed_gallons": 107.951308,
    "total_fuel_purchased_gallons": 107.951308
  },
  "total_gallons": 107.95,
  "total_fuel_cost": 334.53,
  "currency": "USD"
}
```

Full response: `docs/api_response_audit.json` (all 11,344 geometry points). Shortened sample: `docs/api_response_sample.json`.

## 12. Remaining limitations

- Only 588 of 7,505 imported USA stations have usable coordinates; western highway-intersection addresses often cannot be geocoded. The app returns HTTP 422 instead of inventing coordinates.
- The first leg is priced at the departure state's CSV median because no origin station is supplied.
- OSRM demo has no uptime guarantee; caching keeps external calls to one per coordinate pair.
- No traffic, taxes, real-time prices or fuel-brand differences are modelled.
- Live map preview: `http://127.0.0.1:8000/map/`. A public tunnel is temporary and was not relied on for this audit.
