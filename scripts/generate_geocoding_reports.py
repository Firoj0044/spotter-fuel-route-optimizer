"""Generate the four required geocoding deliverables from the live Django DB."""

import os
import sys
import csv
import collections
import datetime

BASE = r"C:/Users/User/OpenBot/Agents/agent-04a04fb2-bc5b-413b-9ca1-b4135b5c2357/fuel_optimizer"
sys.path.insert(0, BASE)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()
from fuel_api.models import FuelStation
from fuel_api.services.geocoding_qc import valid_coordinates_for_state, verified_address_consistent

OUT = os.path.join(BASE, "docs")
os.makedirs(OUT, exist_ok=True)

FIELDS = [
    "id", "opis_id", "name", "address", "city", "state",
    "latitude", "longitude", "geocode_status", "geocode_provider",
    "match_quality", "matched_address", "geocode_attempts", "geocoded_at",
]

stations = list(FuelStation.objects.order_by("id").values(*FIELDS))
total = len(stations)

with_coords = []
without_coords = []
invalid = []
coordinate_counts = collections.Counter()

for s in stations:
    lat, lon = s["latitude"], s["longitude"]
    if lat is not None and lon is not None:
        coordinate_counts[(round(lat, 6), round(lon, 6))] += 1
        if not valid_coordinates_for_state(s["state"], lat, lon):
            invalid.append(s)
        with_coords.append(s)
    else:
        without_coords.append(s)

duplicates = {key: count for key, count in coordinate_counts.items() if count > 1}
duplicate_records = sum(count for count in duplicates.values())
ambiguous = [s for s in stations if s["geocode_status"] == "ambiguous"]
matched = [s for s in stations if s["geocode_status"] == "matched"]
verified = [
    s for s in stations
    if verified_address_consistent(
        s["geocode_status"], s["match_quality"], s["matched_address"],
        s["city"], s["state"],
    )
]
exact = [s for s in stations if s["match_quality"] == "exact"]
non_exact = [s for s in stations if s["match_quality"] == "non_exact"]
city_mismatch = [s for s in stations if s["match_quality"] == "city_mismatch"]

# 1. all_stations_geocoded.csv -- every station, original IDs preserved.
def write_csv(name, rows, fields=FIELDS):
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path

all_path = write_csv("all_stations_geocoded.csv", stations)
unmatched_path = write_csv("unmatched_stations.csv", without_coords)

# 2. geocoding_quality_report.csv -- summary rows.
quality_rows = []
def add(section, metric, value, extra=""):
    quality_rows.append({
        "section": section, "metric": metric, "value": value, "details": extra,
    })

add("totals", "Total station records", total)
add("totals", "Successfully geocoded (valid coords)", len(with_coords))
add("totals", "Unmatched (no coords)", len(without_coords))
add("totals", "Match rate %", f"{len(with_coords) / total * 100:.2f}")
add("totals", "Verified / address-consistent", len(verified))
add("totals", "Ambiguous / low-confidence matches", len(ambiguous))
add("totals", "City/state consistency flags (subset of ambiguous)", len(city_mismatch))
add("totals", "Exact matches", len(exact))
add("totals", "Invalid coordinates", len(invalid))
add("totals", "Duplicate coordinate pairs", len(duplicates))
add("totals", "Records sharing duplicate coords", duplicate_records)

for status, count in sorted(collections.Counter(s["geocode_status"] for s in stations).items()):
    add("by_status", status, count)
for provider, count in sorted(collections.Counter(s["geocode_provider"] or "(none)" for s in stations).items()):
    add("by_provider", provider, count)
for quality, count in sorted(collections.Counter(s["match_quality"] or "(none)" for s in stations).items()):
    add("by_match_quality", quality, count)
for state, count in sorted(collections.Counter(s["state"] for s in stations).items()):
    geo = sum(1 for x in with_coords if x["state"] == state)
    add("by_state", state, f"{geo}/{count}", f"{geo / count * 100:.1f}% geocoded")

quality_path = write_csv(
    "geocoding_quality_report.csv",
    quality_rows,
    fields=["section", "metric", "value", "details"],
)

# 3. FULL_GEOCODING_REPORT.md
provider_counts = collections.Counter(s["geocode_provider"] or "(none)" for s in with_coords)
quality_counts = collections.Counter(s["match_quality"] or "(none)" for s in with_coords)
state_lines = []
for state, count in sorted(collections.Counter(s["state"] for s in stations).items()):
    geo = sum(1 for x in with_coords if x["state"] == state)
    state_lines.append(f"| {state} | {count} | {geo} | {geo / count * 100:.1f}% |")

report = f"""# FULL_GEOCODING_REPORT.md — Smart Fuel Route Optimizer

**Date:** {datetime.date.today().isoformat()}
**Project:** existing Django project (`fuel_optimizer`) — no separate demo, no deleted stations, no changed IDs.

## 1. Exact counts

| Metric | Count |
|---|---:|
| Total station records in DB | {total:,} |
| Geocoded with valid coordinates (all quality levels) | {len(with_coords):,} |
| Verified, address-consistent (default optimizer set) | {len(verified):,} |
| Ambiguous / low-confidence matches (default-excluded) | {len(ambiguous):,} |
| Unmatched (no coordinates) | {len(without_coords):,} |
| City/state consistency flags (subset of ambiguous) | {len(city_mismatch):,} |
| Exact matches | {len(exact):,} |
| Non-exact Census matches | {len(non_exact):,} |
| POI exact / fuzzy matches | {sum(1 for s in stations if s["match_quality"] in ("poi_exact", "poi_fuzzy")):,} |
| Invalid coordinates | {len(invalid)} |
| Duplicate coordinate pairs | {len(duplicates):,} |
| Records sharing a duplicate coordinate | {duplicate_records:,} |

**Successful match rate: {len(with_coords) / total * 100:.2f}% ({len(with_coords):,} / {total:,}).**

The four requested labels are not four disjoint buckets. The disjoint split is
**{len(verified):,} verified + {len(ambiguous):,} ambiguous/low-confidence +
{len(without_coords):,} unmatched = {total:,}**. The {len(city_mismatch):,}
city/state mismatches are already included in the ambiguous count; they are
called out separately because they are known-bad coordinates.

This is **not** 7,505 / 7,505. No coordinate was invented, no city centroid was
substituted, and no random point was assigned. Records that could not be
verified remain `no_match` with null latitude/longitude.

## 2. Database audit

- Original CSV: `data/fuel-prices-for-be-assessment.csv` — **8,151 raw rows**.
- 26 genuine whole-row duplicates removed → 8,125 rows.
- 620 rows with a non-USA state skipped → **{total:,} station records** in the DB.
- Distinct racks/prices for the same OPIS id are deliberately kept.
- All original station IDs (`id`) and `opis_id` values were preserved; nothing
  was deleted. Before this work **588** stations had coordinates and
  **{total - 588:,}** did not.
- New persistent fields added via migration `0002`: `geocode_provider`,
  `match_quality`, `matched_address`, `geocode_attempts`, `geocoded_at`.

## 3. Geocoding method

1. **Primary US Census Batch Geocoder** — one batch containing all {total:,}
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
{chr(10).join(f"| {p} | {c:,} |" for p, c in sorted(provider_counts.items()))}

## 5. Results by match quality (geocoded records only)

| Quality | Count |
|---|---:|
{chr(10).join(f"| {q} | {c:,} |" for q, c in sorted(quality_counts.items()))}

## 6. Results by state

| State | Records | Geocoded | Rate |
|---|---:|---:|---:|
{chr(10).join(state_lines)}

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
- **{len(city_mismatch):,}** records resolved to a different city/state than the CSV
  row (for example a Mount Vernon, IL station matched to Herrin, IL). They are
  retained with `match_quality=city_mismatch`, counted inside the ambiguous
  group, and are **excluded from route optimization** so a bad coordinate
  cannot change the chosen stops.
- A paid provider (Google Geocoding, Bing, or a commercial POI dataset) with an
  API key would likely raise coverage substantially. **An API key has not been
  provided, so none was used.** If you supply one, I can add a provider pass.

## 8. Output files

- `docs/all_stations_geocoded.csv` — all {total:,} stations, original IDs preserved.
- `docs/unmatched_stations.csv` — {len(without_coords):,} records still without coordinates.
- `docs/geocoding_quality_report.csv` — counts by status, provider, quality and state.

## 9. Map / optimizer

The default optimizer query accepts only `geocode_status=matched` records with
`match_quality` in `exact`, `poi_exact` or `poi_fuzzy`, i.e. the
**{len(verified):,}** verified, address-consistent stations. Ambiguous,
non-exact and city/state-mismatch records are never used by default; they can be
inspected with the optional API field `station_quality="ambiguous"`, which is a
diagnostic mode only. Corridor filtering is unchanged: a station must
project within **25 miles** of the route geometry and each leg must be **at
most 500 miles**, so out-of-corridor stations cannot be selected.
"""

report_path = os.path.join(BASE, "FULL_GEOCODING_REPORT.md")
with open(report_path, "w", encoding="utf-8") as handle:
    handle.write(report)

print("TOTAL", total)
print("GEOCODED", len(with_coords))
print("UNMATCHED", len(without_coords))
print("AMBIGUOUS", len(ambiguous))
print("INVALID", len(invalid))
print("DUP_PAIRS", len(duplicates), "DUP_RECORDS", duplicate_records)
print("RATE", f"{len(with_coords) / total * 100:.2f}%")
for path in (report_path, all_path, unmatched_path, quality_path):
    print("WROTE", path)
