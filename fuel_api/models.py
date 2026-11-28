from django.db import models


class FuelStation(models.Model):
    """One fuel-price row. Different racks at the same OPIS id are kept."""

    opis_id = models.PositiveIntegerField(db_index=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=300)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.CharField(max_length=40, blank=True, default="")
    price_per_gallon = models.DecimalField(max_digits=10, decimal_places=6)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    geocode_status = models.CharField(max_length=20, default="pending", db_index=True)
    geocode_error = models.TextField(blank=True, default="")
    geocode_provider = models.CharField(max_length=50, blank=True, default="", db_index=True)
    match_quality = models.CharField(max_length=20, blank=True, default="", db_index=True)
    matched_address = models.CharField(max_length=300, blank=True, default="")
    geocode_attempts = models.PositiveIntegerField(default=0)
    geocoded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "opis_id", "name", "address", "city", "state", "rack_id",
                    "price_per_gallon",
                ],
                name="unique_whole_fuel_row",
            )
        ]
        indexes = [
            models.Index(fields=["latitude", "longitude"]),
            models.Index(fields=["state", "geocode_status"]),
            models.Index(
                fields=["geocode_status", "match_quality", "latitude", "longitude"],
                name="fuelapi_verified_corridor_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.state}) ${self.price_per_gallon}"


class StateFuelPrice(models.Model):
    """Median CSV rack price per state, plus one nationwide ``US`` row."""

    state = models.CharField(max_length=2, primary_key=True)
    median_price = models.DecimalField(max_digits=10, decimal_places=6)
    sample_count = models.PositiveIntegerField(default=0)


class GeocodedLocation(models.Model):
    """Success or failure cache for user-typed start/destination queries."""

    query = models.CharField(max_length=500, unique=True)
    display_name = models.TextField(blank=True, default="")
    state = models.CharField(max_length=2, blank=True, default="")
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    status = models.CharField(max_length=20, db_index=True)
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)


class RouteCache(models.Model):
    """One OSRM response per coordinate pair; keeps external calls low."""

    cache_key = models.CharField(max_length=200, unique=True)
    geometry = models.JSONField()
    distance_miles = models.FloatField()
    duration_minutes = models.FloatField()
    provider = models.CharField(max_length=50, default="osrm")
    created_at = models.DateTimeField(auto_now_add=True)
