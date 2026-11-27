"""CSV import: USA-only rows, whole-row deduplication, state median prices."""

from pathlib import Path

import pandas as pd
from django.db import transaction

from fuel_api.models import FuelStation, StateFuelPrice

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI",
    "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN",
    "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA",
    "WV", "WI", "WY",
}

RAW_COLUMNS = [
    "OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State",
    "Rack ID", "Retail Price",
]


def normalize_state(value) -> str:
    return str(value or "").strip().upper()[:2]


def import_fuel_csv(path: str | Path) -> dict:
    """Import a fuel-price CSV and (re)build the median price table."""
    path = Path(path)
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    frame.columns = [str(column).strip() for column in frame.columns]
    missing = [column for column in RAW_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"CSV is missing columns: {', '.join(missing)}")

    frame = frame[RAW_COLUMNS].copy()
    rows_read = int(len(frame))

    # Only genuine whole-row duplicates are removed. The same OPIS id with a
    # different rack/price is deliberately kept.
    frame = frame.drop_duplicates(keep="first")
    duplicate_rows_skipped = rows_read - int(len(frame))

    frame["State"] = frame["State"].map(normalize_state)
    us = frame[frame["State"].isin(US_STATES)].copy()
    invalid_state_skipped = int(len(frame) - len(us))

    us["Retail Price"] = pd.to_numeric(us["Retail Price"], errors="coerce")
    us = us[us["Retail Price"].notna()].copy()
    invalid_price_skipped = int(len(frame) - len(us) - invalid_state_skipped)

    stations = []
    for row in us.to_dict("records"):
        stations.append(
            FuelStation(
                opis_id=int(float(row["OPIS Truckstop ID"])),
                name=row["Truckstop Name"].strip(),
                address=row["Address"].strip(),
                city=row["City"].strip(),
                state=row["State"].strip(),
                rack_id=row["Rack ID"].strip(),
                price_per_gallon=float(row["Retail Price"]),
            )
        )

    medians = us.groupby("State")["Retail Price"].median()
    price_rows = [
        StateFuelPrice(
            state=state,
            median_price=float(value),
            sample_count=int((us["State"] == state).sum()),
        )
        for state, value in medians.items()
    ]
    price_rows.append(
        StateFuelPrice(
            state="US",
            median_price=float(us["Retail Price"].median()),
            sample_count=int(len(us)),
        )
    )

    with transaction.atomic():
        FuelStation.objects.all().delete()
        StateFuelPrice.objects.all().delete()
        FuelStation.objects.bulk_create(stations, batch_size=1000, ignore_conflicts=True)
        StateFuelPrice.objects.bulk_create(price_rows)

    return {
        "rows_read": rows_read,
        "imported": int(len(stations)),
        "duplicate_rows_skipped": duplicate_rows_skipped,
        "invalid_state_skipped": invalid_state_skipped,
        "invalid_price_skipped": invalid_price_skipped,
        "state_price_rows": len(price_rows),
    }


def median_price_for_state(state: str) -> float:
    code = normalize_state(state)
    row = StateFuelPrice.objects.filter(state=code).first()
    if row is None:
        row = StateFuelPrice.objects.filter(state="US").first()
    if row is None:
        raise ValueError("No fuel price data is available in the database")
    return float(row.median_price)
