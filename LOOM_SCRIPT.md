# Loom script (target: under 5 minutes)

Do not record until the server is running with imported and geocoded data.

| Time | What to show |
| --- | --- |
| 0:00-0:25 | Intro: name, "Smart Fuel Route Optimizer", Django REST API, USA only, 500-mile range, 10 MPG. |
| 0:25-1:15 | Code overview: `fuel_api/models.py`, `services/fuel_data.py` (dedup + medians), `services/geocoding.py`, `services/routing.py` (cache), `services/fuel_optimizer.py` (NumPy projection + DP). |
| 1:15-1:35 | Setup: requirements, migrations, `import_fuel_data`, `geocode_stations`, `test`. |
| 1:35-3:40 | Postman: import `postman_collection.json`, POST Chicago -> Houston. Show 200, route distance, full GeoJSON size, 5 stops, per-stop price/gallons/cost, total cost, and `provider: cache:osrm` on a second call. |
| 3:40-4:25 | Browser: open `/map/`, run the same route, show line + markers + summary; click a stop popup. |
| 4:25-4:50 | Tests: `python manage.py test fuel_api -v 2` result, then mention known western-US geocode coverage limit. |

Keep the recording under 5:00. Export the Loom link and attach it with the
GitHub repository link to the Teamtailor question.
