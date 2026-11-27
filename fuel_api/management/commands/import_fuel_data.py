from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel_api.services.fuel_data import import_fuel_csv


class Command(BaseCommand):
    help = "Import USA fuel rows from the supplied CSV and rebuild state medians."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            default=str(Path(settings.BASE_DIR) / "data" / "fuel-prices-for-be-assessment.csv"),
        )

    def handle(self, *args, **options):
        stats = import_fuel_csv(options["file"])
        for key, value in stats.items():
            self.stdout.write(f"{key}: {value}")
