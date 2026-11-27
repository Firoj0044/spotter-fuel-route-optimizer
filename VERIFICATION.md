# Verification record (2026-11-27)

Live request: `POST http://127.0.0.1:8000/api/route/` with
`{"start_location":"Chicago, IL, USA","destination":"Houston, TX, USA"}`.
Full response: `docs/api_response_sample.json` (geometry shortened to point count and endpoints).

## Route and feasibility

| Check | Value |
| --- | --- |
| HTTP | 200, `success: true` |
| Routing provider | `cache:osrm` (one external OSRM call cached) |
| API distance | 1079.5 miles |
| Independent haversine sum of returned geometry | 1080.3 miles (OSRM snapping/rounding) |
| Vehicle | 500-mile range, 10 MPG, 50-gallon capacity implied |
| Longest leg | 292.767 miles |
| Final leg | 222.172 miles |
| Destination reachable | Yes, every leg <= 500 |

## Fuel stops vs the supplied CSV

Each stop was checked against `data/fuel-prices-for-be-assessment.csv` by OPIS id,
name, address, city, state and price (CSV prices compared at six decimals, the
precision stored in the database; CSV city strings stripped of trailing spaces).

| Stop | CSV rows matched | Price shown | Geocode status | Coordinates |
| --- | --- | --- | --- | --- |
| SAVE, Lake Village IN (id 60) | 1 | $3.18 | matched | 41.144877, -87.454366 |
| LITTLE NASHVILLE, Nashville IL (id 409) | 1 | $3.30 | matched | 38.215091, -89.380017 |
| DK #13904, Palestine AR (id 6597) | 1 | $3.02 | matched | 34.971935, -90.906496 |
| RACETRAC #2641, Texarkana TX (id 7464) | 1 | $2.86 | matched | 33.388264, -94.108998 |
| Quiktrip #7906, Marshall TX (id 7146) | 1 | $2.84 | matched | 32.53954, -94.34947 |

Coordinates are not present in the CSV; they come from Census/Photon geocoding of
the CSV address and are cached with status `matched`. No coordinate or price was invented.

Leg chain: stop 2 in 218.8 = stop 1 out 218.8; stop 3 in 292.8 = stop 2 out 292.8;
stop 4 in 230.0 = stop 3 out 230.0; stop 5 in 66.6 = stop 4 out 66.6.

## Cost breakdown (full precision from the API)

| Segment | Miles | Gallons | $/gal | Cost |
| --- | ---: | ---: | ---: | ---: |
| Departure (IL median) | 49.186 | 4.918584 | 3.449 | $16.964195 |
| SAVE | 218.750 | 21.875031 | 3.179 | $69.540723 |
| LITTLE NASHVILLE | 292.767 | 29.276658 | 3.299 | $96.583694 |
| DK #13904 | 230.011 | 23.001096 | 3.015667 | $69.363646 |
| RACETRAC #2641 | 66.627 | 6.662700 | 2.857333 | $19.037551 |
| Quiktrip #7906 | 222.172 | 22.217241 | 2.837333 | $63.037710 |

Sum of costs = **$334.53**, API `total_fuel_cost` = **$334.53**.
Sum of gallons = **107.95**, API `total_gallons` = **107.95** = 1079.5 / 10.

Displayed cards round prices, gallons and legs, so their rounded numbers can differ
by a few cents from the full-precision total; `cost_breakdown` in the API preserves
the precision used for the total.

## Tests and layout

- `python manage.py test`: **24 tests, OK** (Django system check: no issues).
- Browser checks at ~1366 px (desktop), 820 px (tablet) and 390 px (mobile):
  form collapses to one column on mobile, map keeps 100% width and 320-620 px height,
  fuel-stop cards use an auto-fit grid, and no horizontal page overflow was observed.

## Map provider

MapLibre GL JS (vendored locally) with OpenFreeMap vector tiles
`https://tiles.openfreemap.org/styles/liberty`. OpenFreeMap's public instance is free,
needs no API key or registration, allows commercial use, and requires attribution
(shown by MapLibre and in the page footer). OSM standard raster tiles were removed
because their policy requires an end-to-end HTTP Referer, which a server-side proxy
cannot supply; repeated 502/503 responses were observed from that proxy.

## Remaining limitations

- Only 588 of 7,505 imported USA stations geocoded successfully; highway intersections
  in the west often cannot be matched. Routes where no station chain exists return 422
  rather than invented coordinates.
- OSRM demo has no SLA and may rate-limit; `RouteCache` keeps external calls to one per
  coordinate pair.
- First-leg fuel is priced at the departure state's median because the CSV has no price
  at the origin; no traffic, fuel-tax or real-time price modelling is included.
- The ngrok URL used for remote preview is temporary; the permanent address is the
  GitHub repository and the local server at `127.0.0.1:8000/map/`.
