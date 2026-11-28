"""Regenerate FULL_GEOCODING_REPORT.md and the three CSV deliverables."""

from django.core.management.base import BaseCommand

class Command(BaseCommand):
    help = "Write geocoding counts, full station list and quality CSVs."

    def handle(self, *args, **options):
        import scripts.generate_geocoding_reports  # noqa: F401  (runs generation)

        self.stdout.write(self.style.SUCCESS("Geocoding deliverables written"))
