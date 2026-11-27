from django.core.management.base import BaseCommand

from fuel_api.services.geocoding import geocode_stations


class Command(BaseCommand):
    help = "Geocode pending fuel stations through the US Census batch API."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None)

    def handle(self, *args, **options):
        stats = geocode_stations(limit=options["limit"])
        for key, value in stats.items():
            self.stdout.write(f"{key}: {value}")
