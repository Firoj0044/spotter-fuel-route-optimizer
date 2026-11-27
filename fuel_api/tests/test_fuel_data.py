import tempfile
from pathlib import Path

from django.test import TestCase

from fuel_api.models import FuelStation, StateFuelPrice
from fuel_api.services.fuel_data import import_fuel_csv, median_price_for_state

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"


class FuelDataTests(TestCase):
    def write_csv(self, rows):
        handle = tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8", newline=""
        )
        handle.write(HEADER)
        handle.writelines(rows)
        handle.close()
        return Path(handle.name)

    def test_imports_usa_rows_only(self):
        path = self.write_csv([
            '1,STOP A,EXIT 1,Alpha,IL,10,3.00\n',
            '1,STOP A,EXIT 1,Alpha,IL,10,3.00\n',
            '2,STOP B,EXIT 2,Beta,ON,11,2.50\n',
            '3,STOP C,EXIT 3,Gamma,TX,12,4.00\n',
        ])
        stats = import_fuel_csv(path)
        self.assertEqual(stats["rows_read"], 4)
        self.assertEqual(stats["duplicate_rows_skipped"], 1)
        self.assertEqual(stats["invalid_state_skipped"], 1)
        self.assertEqual(stats["imported"], 2)
        self.assertEqual(FuelStation.objects.count(), 2)

    def test_same_opis_different_rack_is_kept(self):
        path = self.write_csv([
            '7,STOP A,I-10,Austin,TX,100,2.90\n',
            '7,STOP A,I-10,Austin,TX,101,3.10\n',
        ])
        import_fuel_csv(path)
        self.assertEqual(FuelStation.objects.filter(opis_id=7).count(), 2)

    def test_state_and_us_medians_are_built(self):
        path = self.write_csv([
            '1,A,EXIT,One,IL,1,2.00\n',
            '2,B,EXIT,Two,IL,2,4.00\n',
            '3,C,EXIT,Three,TX,3,3.00\n',
        ])
        import_fuel_csv(path)
        self.assertEqual(StateFuelPrice.objects.get(state="IL").median_price, 3.0)
        self.assertEqual(StateFuelPrice.objects.get(state="US").median_price, 3.0)
        self.assertEqual(StateFuelPrice.objects.count(), 3)

    def test_median_falls_back_to_us(self):
        StateFuelPrice.objects.create(state="US", median_price=3.25, sample_count=5)
        self.assertEqual(median_price_for_state("ZZ"), 3.25)
