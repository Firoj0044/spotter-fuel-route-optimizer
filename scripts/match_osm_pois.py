import os, sys, json, re, collections
from django.utils import timezone

BASE = r"C:/Users/User/OpenBot/Agents/agent-04a04fb2-bc5b-413b-9ca1-b4135b5c2357/fuel_optimizer"
OSM_DIR = r"C:/hermes-work/temp/opencode/osm_fuel"
sys.path.insert(0, BASE)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from fuel_api.models import FuelStation
from fuel_api.services.geocoding_qc import QUALITY_RANK as RANK, normalize_name as clean, city_matches as city_ok

def load_index():
    idx = collections.defaultdict(list)
    count = 0
    for state in sorted(os.listdir(OSM_DIR)):
        if not state.endswith(".json"):
            continue
        code = state[:-5]
        elements = json.load(open(os.path.join(OSM_DIR, state), encoding="utf-8"))
        for e in elements:
            t = e.get("tags", {}) or {}
            if not t.get("name"):
                continue
            if t.get("place"):
                continue
            if t.get("amenity") != "fuel" and t.get("highway") != "services" and t.get("shop") != "convenience":
                continue
            lat = e.get("lat") or e.get("center", {}).get("lat")
            lon = e.get("lon") or e.get("center", {}).get("lon")
            if lat is None or lon is None:
                continue
            st = str(t.get("addr:state") or t.get("state") or code).strip().upper()[:2]
            item = {
                "lat": float(lat), "lon": float(lon), "state": st,
                "city": t.get("addr:city") or t.get("city") or "",
                "name": clean(t.get("name")),
                "raw_name": t.get("name"),
                "id": f'{e.get("type")}/{e.get("id")}',
            }
            idx[st].append(item)
            count += 1
    print("OSM POIs", count, "states", len(idx), flush=True)
    return idx

idx = load_index()
stations = list(FuelStation.objects.order_by("id"))
updates = []
stats = collections.Counter()
for s in stations:
    # Never downgrade a verified exact address match from Census.
    if s.match_quality == "exact":
        continue
    name = clean(s.name)
    if len(name) < 4:
        continue
    candidates = []
    for p in idx.get(s.state, []):
        score = 0
        quality = ""
        if p["name"] == name:
            score, quality = 10, "poi_exact"
        elif len(name) >= 6 and len(p["name"]) >= 6 and (name in p["name"] or p["name"] in name):
            score, quality = 7, "poi_fuzzy"
        else:
            continue
        ck = city_ok(p["city"], s.city)
        if ck is False:
            continue
        if ck is None:
            # Fuzzy name with no city evidence is too weak to use.
            if quality == "poi_fuzzy":
                continue
            score -= 2
            quality = "ambiguous"
        candidates.append((score, quality, p))
    if not candidates:
        continue
    candidates.sort(key=lambda x: x[0], reverse=True)
    score, quality, p = candidates[0]
    if quality == "ambiguous" or (len(candidates) > 1 and candidates[0][0] == candidates[1][0]):
        quality = "ambiguous"
    current_rank = RANK.get(s.match_quality, 0)
    if RANK.get(quality, 0) <= current_rank:
        continue
    s.latitude = p["lat"]
    s.longitude = p["lon"]
    s.geocode_status = "matched" if quality in ("poi_exact", "poi_fuzzy") else "ambiguous"
    s.match_quality = quality
    s.geocode_provider = "OpenStreetMap Overpass"
    s.matched_address = f'{p["raw_name"]}, {p["city"]}, {s.state} ({p["id"]})'[:300]
    s.geocode_error = ""
    s.geocoded_at = timezone.now()
    s.geocode_attempts = (s.geocode_attempts or 0) + 1
    updates.append(s)
    stats[quality] += 1

fields = ["latitude","longitude","geocode_status","match_quality","geocode_provider","matched_address","geocode_error","geocode_attempts","geocoded_at"]
if os.environ.get("DRY_RUN") == "1":
    print("DRY RUN - no DB writes", flush=True)
else:
    for start in range(0, len(updates), 100):
        FuelStation.objects.bulk_update(updates[start:start+100], fields)
print("WOULD UPDATE", len(updates), dict(stats), flush=True)
print("WITH COORDS", FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False).count(), flush=True)
print("STATUS", dict(collections.Counter(FuelStation.objects.values_list("geocode_status", flat=True))), flush=True)
