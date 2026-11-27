# Smart Fuel Route Optimizer

Django REST API that plans a USA road trip and returns the route map plus the
most cost-effective fuel stops under a 500-mile range at 10 MPG.

## Stack

- Latest stable Django (6.1 LTS line) + Django REST Framework
- SQLite for local development; models are PostgreSQL-compatible
- pandas for CSV cleanup, NumPy for vectorized geometry projection, requests for HTTP
- MapLibre GL JS with OpenFreeMap vector tiles (`https://tiles.openfreemap.org/styles/liberty`),
  a free public service with no API key or registration; MapLibre assets are vendored.
  Attribution: OpenFreeMap © OpenMapTiles, data from OpenStreetMap contributors.
  OSM standard raster tiles are not used: their policy requires end-to-end Referer,
  which a server-side proxy cannot provide.
- Free APIs: US Census geocoder (addresses) and OSRM demo router (driving route)

## Setup

```powershell
cd fuel_optimizer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python manage.py makemigrations fuel_api
python manage.py migrate
python manage.py import_fuel_data
python manage.py geocode_stations
python manage.py test fuel_api -v 2
python manage.py runserver
```

Set `GEOCODER_USER_AGENT` in `.env` to your own contact address before running
the Census/Nominatim geocoders.

## API

`POST http://127.0.0.1:8000/api/route/`

```json
{
  "start_location": "Chicago, IL, USA",
  "destination": "Houston, TX, USA"
}
```

The response contains:

- `route`: `distance_miles`, `duration_minutes`, full GeoJSON `geometry`, `provider`
- `start` / `destination`: query, resolved display name, state, coordinates
- `fuel_stops`: name, address, price, gallons to buy, cost, leg distances, coordinates
- `total_gallons`, `total_fuel_cost`, `currency`, `assumptions`

An interactive map is served at `http://127.0.0.1:8000/map/`.
`postman_collection.json` contains ready-made requests.

## How it works

1. **Geocoding is separate from routing.** Station addresses go to the Census
   `addressbatch` endpoint in chunks. User input goes to Census
   `onelineaddress`, then to a throttled Nominatim fallback. Successes and
   failures are cached; no coordinate is invented.
2. **Routing is cached.** One OSRM call per coordinate pair is stored in
   `RouteCache`; repeated requests return `cache:osrm` with no external call.
   The OSRM request uses `overview=full&geometries=geojson`.
3. **Candidate selection.** Geocoded stations inside the route bounding box are
   projected onto the route with NumPy-vectorized haversine math; only stations
   within 25 miles are kept. Dense OSRM geometry is evenly simplified to at most
   1,500 points for this projection; the API still returns full geometry.
   The cheapest rack record wins when the same OPIS id has several racks.
4. **Optimization.** A DAG shortest-path dynamic program chooses the stop
   sequence minimizing cost. Each leg is at most 500 miles. The vehicle departs
   full (50 gallons), each stop refills the tank, and the first leg is valued at
   the departure state's median price (fallback: national median).

## Performance

The projection is vectorized, so a cached long route answers in about one
second locally. The first call for a new route also pays the OSRM round trip.
Keep a dedicated OSRM instance for production; the public demo endpoint is rate
limited and must not be hammered.

## Known limitations

- The supplied CSV has 8,151 rows, of which 7,505 are USA rows after removing
  26 whole-row duplicates and 620 Canadian province rows.
- Many western-US addresses are free-form highway exits or intersections that
  Census cannot geocode. Consequently very long coast-to-coast trips can return
  HTTP 422 because no fuel chain covers the western leg. This is a data-coverage
  limit, not a fabricated result.
- The plan assumes full refills, partial refuels are not modeled.

## Tests

`python manage.py test fuel_api -v 2` uses mocks for all external APIs, so it
never calls Census, Nominatim or OSRM.
