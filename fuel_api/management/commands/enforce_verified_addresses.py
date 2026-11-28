"""Downgrade verified rows that do not have positive city/state evidence."""

from django.core.management.base import BaseCommand

from fuel_api.models import FuelStation
from fuel_api.services.geocoding_qc import (
    VERIFIED_QUALITIES,
    verified_address_consistent,
)


class Command(BaseCommand):
    help = (
        "Re-check saved verified matches; rows without usable city/state "
        "evidence become ambiguous and are excluded from default planning."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report affected rows without writing to the database.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        checked = 0
        downgraded = []
        for station in FuelStation.objects.filter(
            geocode_status="matched", match_quality__in=VERIFIED_QUALITIES
        ):
            checked += 1
            if verified_address_consistent(
                station.geocode_status,
                station.match_quality,
                station.matched_address,
                station.city,
                station.state,
            ):
                continue
            downgraded.append(station)
            if not dry_run:
                station.geocode_status = "ambiguous"
                station.match_quality = "ambiguous"
                note = "Downgraded: verified match lacks positive city/state evidence"
                station.geocode_error = "; ".join(
                    part for part in [station.geocode_error, note] if part
                )
                station.save(
                    update_fields=[
                        "geocode_status", "match_quality", "geocode_error"
                    ]
                )

        self.stdout.write(f"Checked verified records: {checked}")
        self.stdout.write(f"Downgraded records: {len(downgraded)}")
        for station in downgraded:
            self.stdout.write(
                f"  id={station.id} opis_id={station.opis_id} "
                f"{station.name} ({station.city}, {station.state}) "
                f"matched_address={station.matched_address!r}"
            )
        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run: no database writes"))
        else:
            self.stdout.write(self.style.SUCCESS("Verified address consistency enforced"))
