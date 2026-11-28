import os, sys, csv, io, re, json, time, datetime, collections, requests

BASE = r"C:/Users/User/OpenBot/Agents/agent-04a04fb2-bc5b-413b-9ca1-b4135b5c2357/fuel_optimizer"
sys.path.insert(0, BASE)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from django.utils import timezone
from fuel_api.models import FuelStation

URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
UA = {"User-Agent": "SmartFuelRouteGeocoder/2.0 (contact: hire@example.com)"}
BENCHMARK = "Public_AR_Current"
MAX_BATCH = 10000
QUALITY_RANK = {"exact": 4, "poi_exact": 4, "poi_fuzzy": 3, "non_exact": 2, "ambiguous": 1}


def norm(a):
    s = str(a or "").strip().replace(",", " ")
    s = re.sub(r"\bEXIT\s*([0-9]+[A-Za-z]?)\b", r"\1", s, flags=re.I)
    s = re.sub(r"\bI-(\d+)\b", r"INTERSTATE \1", s, flags=re.I)
    s = re.sub(r"\BUS-(\d+)\b", r"US HWY \1", s, flags=re.I)
    s = re.sub(r"\BSR-(\d+)\b", r"STATE RD \1", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def exit_num(a):
    m = re.search(r"\bEXIT\s*([0-9]+[A-Za-z]?)", str(a or ""), re.I)
    return m.group(1) if m else ""


def highways(a):
    s = str(a or "").replace(",", " ")
    s = re.sub(r"\bEXIT\s*[0-9]+[A-Za-z]?\b", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" &,")
    return s


def variants(station):
    a, city, state = station["address"], station["city"], station["state"]
    s = str(a).strip().replace(",", " ")
    s = re.sub(r"\s+", " ", s).strip()
    ex = exit_num(a)
    hw = highways(a)
    parts = [p.strip() for p in re.split(r"\s+&\s+", s) if p.strip()]
    out = {
        "normalized": norm(a),
        "no_exit": re.sub(r"\bEXIT\s*[0-9]+[A-Za-z]?\b", "", s, flags=re.I).strip(" &,"),
        "highways": hw,
        "highways_city": (f"{hw}, {city}, {state}" if hw else ""),
        "exit_city": (f"EXIT {ex}, {city}, {state}" if ex else ""),
        "state_highway": re.sub(r"\bSR-([0-9]+)\b", r"STATE HIGHWAY \1", s, flags=re.I),
        "county_road": re.sub(r"\bCR-([0-9]+)\b", r"COUNTY ROAD \1", s, flags=re.I),
        "name_city": f'{station["name"]}, {city}, {state}',
    }
    if len(parts) >= 2:
        out["reversed"] = " & ".join(reversed(parts))
    return {k: v for k, v in out.items() if v}


def valid_coords(state, lat, lon):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    if state == "AK":
        return 51 <= lat <= 72 and -180 <= lon <= -129
    if state == "HI":
        return 18 <= lat <= 23 and -161 <= lon <= -154
    return 24 <= lat <= 50 and -125 <= lon <= -66


def parse_block(text):
    out = {}
    for line in csv.reader(io.StringIO(text)):
        if len(line) < 3:
            continue
        rid = line[0].strip()
        status = line[2].strip()
        if len(line) >= 6 and status.lower().startswith("match") and line[5].strip():
            try:
                lon, lat = [float(x.strip()) for x in line[5].split(",")[:2]]
            except ValueError:
                continue
            out[rid] = {
                "status": status,
                "match_type": line[3].strip(),
                "matched_address": line[4].strip(),
                "latitude": lat,
                "longitude": lon,
            }
        else:
            out[rid] = {"status": status or "No_Match"}
    return out


def census_request(rows, tag):
    result = {}
    for start in range(0, len(rows), MAX_BATCH):
        chunk = rows[start:start + MAX_BATCH]
        buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n")
        for rid, address, city, state in chunk:
            if city is None and state is None:
                w.writerow([rid, address, "", "", ""])
            else:
                w.writerow([rid, address, city, state, ""])
        for attempt in range(4):
            try:
                resp = requests.post(
                    URL,
                    data={"benchmark": BENCHMARK},
                    files={"addressFile": ("addresses.csv", buf.getvalue(), "text/csv")},
                    headers=UA,
                    timeout=(10, 300),
                )
                resp.raise_for_status()
                result.update(parse_block(resp.text))
                print(f"Census {tag} chunk {start//MAX_BATCH+1}: {len(chunk)} rows -> {len(result)} results", flush=True)
                break
            except Exception as exc:
                print(f"Census {tag} retry {attempt+1}: {exc!r}", flush=True)
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
    return result


stations = list(FuelStation.objects.order_by("id").values(
    "id", "opis_id", "name", "address", "city", "state",
    "latitude", "longitude", "geocode_status", "match_quality", "geocode_attempts",
))
print("stations", len(stations), flush=True)

best = {}
# Primary: one batch containing all 7,505 eligible records.
primary = [(str(s["id"]), s["address"], s["city"], s["state"]) for s in stations]
res = census_request(primary, "primary")
for s in stations:
    r = res.get(str(s["id"]))
    if r and r.get("latitude") is not None:
        if valid_coords(s["state"], r["latitude"], r["longitude"]):
            q = "exact" if r.get("match_type", "").lower() == "exact" else "non_exact"
            best[s["id"]] = dict(r, quality=q, provider="US Census Batch", tag="primary")

# Variant passes for unresolved stations.
remaining = [s for s in stations if s["id"] not in best]
print("remaining after primary", len(remaining), flush=True)
for tag in ["normalized", "no_exit", "highways", "highways_city", "exit_city", "state_highway", "county_road", "reversed", "name_city"]:
    if not remaining:
        break
    rows = []
    for s in remaining:
        v = variants(s).get(tag)
        if not v:
            continue
        if tag in ("highways_city", "exit_city", "name_city"):
            rows.append((f'{s["id"]}|{tag}', v, None, None))
        else:
            rows.append((f'{s["id"]}|{tag}', v, s["city"], s["state"]))
    if not rows:
        continue
    res = census_request(rows, tag)
    newly = 0
    for s in remaining:
        r = res.get(f'{s["id"]}|{tag}')
        if not r or r.get("latitude") is None or not valid_coords(s["state"], r["latitude"], r["longitude"]):
            continue
        q = "exact" if r.get("match_type", "").lower() == "exact" else "non_exact"
        cur = best.get(s["id"])
        if cur is None or QUALITY_RANK.get(q, 0) > QUALITY_RANK.get(cur["quality"], 0):
            best[s["id"]] = dict(r, quality=q, provider=f"US Census Batch ({tag})", tag=tag)
            newly += 1
    remaining = [s for s in remaining if s["id"] not in best]
    print(f"tag {tag}: +{newly}, remaining {len(remaining)}", flush=True)

# Persist updates without touching IDs, OPIS ids or any price/address field.
now = timezone.now()
updates = []
for s in stations:
    r = best.get(s["id"])
    obj = FuelStation.objects.get(id=s["id"])
    obj.geocode_attempts = (s["geocode_attempts"] or 0) + 1
    if r:
        obj.latitude = r["latitude"]
        obj.longitude = r["longitude"]
        obj.geocode_status = "matched" if r["quality"] == "exact" else "ambiguous"
        obj.match_quality = r["quality"]
        obj.geocode_provider = r["provider"]
        obj.matched_address = r.get("matched_address", "")[:300]
        obj.geocode_error = ""
        obj.geocoded_at = now
    else:
        obj.geocode_status = "no_match" if (s["latitude"] is None) else s["geocode_status"]
        obj.geocode_error = "No Census batch match after normalized variants"
        obj.geocoded_at = now
    updates.append(obj)
fields = [
    "latitude", "longitude", "geocode_status", "match_quality", "geocode_provider",
    "matched_address", "geocode_error", "geocode_attempts", "geocoded_at",
]
for start in range(0, len(updates), 100):
    FuelStation.objects.bulk_update(updates[start:start + 100], fields)
with open(r"C:/hermes-work/temp/opencode/census_best.json", "w", encoding="utf-8") as f:
    json.dump({str(k): v for k, v in best.items()}, f, indent=2, default=str)
print("PERSISTED", len(updates), flush=True)
print("WITH COORDS", FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False).count(), flush=True)
print("STATUS", dict(collections.Counter(FuelStation.objects.values_list("geocode_status", flat=True))), flush=True)
