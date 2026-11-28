"""Flag geocoded stations whose provider-matched city/state differs from CSV."""

import os, sys, collections
sys.path.insert(0, r"C:/Users/User/OpenBot/Agents/agent-04a04fb2-bc5b-413b-9ca1-b4135b5c2357/fuel_optimizer")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from fuel_api.models import FuelStation
from fuel_api.services.geocoding_qc import matched_city_consistent, valid_coordinates_for_state

updates = []
for s in FuelStation.objects.exclude(latitude=None):
    errors = []
    if not valid_coordinates_for_state(s.state, s.latitude, s.longitude):
        errors.append("Coordinates outside valid USA state range")
    consistent = matched_city_consistent(s.matched_address, s.city, s.state)
    if consistent is False:
        errors.append(
            f"Matched address city/state differs from CSV ({s.city}, {s.state})"
        )
    if not errors:
        continue
    old = s.geocode_error
    s.geocode_error = "; ".join(errors)
    if "Coordinates outside" in s.geocode_error:
        s.latitude = None
        s.longitude = None
        s.geocode_status = "no_match"
        s.match_quality = "invalid"
    else:
        s.geocode_status = "ambiguous"
        s.match_quality = "city_mismatch" if s.match_quality != "exact" else "ambiguous"
    s._old_error = old
    updates.append(s)

fields = ["latitude", "longitude", "geocode_status", "match_quality", "geocode_error"]
for start in range(0, len(updates), 100):
    FuelStation.objects.bulk_update(updates[start:start + 100], fields)

print("FLAGGED", len(updates))
print("STATUS", dict(collections.Counter(FuelStation.objects.values_list("geocode_status", flat=True))))
print("QUALITY", dict(collections.Counter(FuelStation.objects.values_list("match_quality", flat=True))))
print("WITH COORDS", FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False).count())
