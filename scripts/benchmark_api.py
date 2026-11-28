"""Benchmark the fully cached POST /api/route/ path (no external HTTP)."""

import json
import math
import os
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.db import connections  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

settings.ALLOWED_HOSTS = ["testserver", "127.0.0.1", "localhost"]

PAYLOAD = {"start_location": "Chicago, IL, USA", "destination": "Houston, TX, USA"}
ITERATIONS = 25


def percentile(values, fraction):
    """Nearest-rank percentile for a small sample."""
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1))
    return ordered[rank]


def main() -> None:
    """Warm the caches, time repeated requests and save the measurements."""
    client = APIClient()
    warm = client.post("/api/route/", PAYLOAD, format="json")
    if warm.status_code != 200 or warm.json()["route"]["provider"] != "cache:osrm":
        raise RuntimeError("Run the Chicago -> Houston request once before benchmarking")

    timings = []
    response_bytes = 0
    # Query counting changes timing, so measure it in one separate request.
    with CaptureQueriesContext(connections["default"]) as captured:
        client.post("/api/route/", PAYLOAD, format="json")
    queries = list(captured)

    with patch(
        "fuel_api.services.geocoding.requests.get",
        side_effect=AssertionError("unexpected external geocoding call"),
    ), patch(
        "fuel_api.services.geocoding.requests.post",
        side_effect=AssertionError("unexpected external geocoding call"),
    ), patch(
        "fuel_api.services.routing.requests.get",
        side_effect=AssertionError("unexpected external routing call"),
    ):
        for _iteration in range(ITERATIONS):
            start = time.perf_counter()
            response = client.post("/api/route/", PAYLOAD, format="json")
            timings.append((time.perf_counter() - start) * 1000)
            if response.status_code != 200:
                raise RuntimeError(f"Benchmark request failed: {response.status_code}")
            response_bytes = len(response.content)

    result = {
        "endpoint": "POST /api/route/",
        "case": "Chicago, IL, USA -> Houston, TX, USA",
        "iterations": ITERATIONS,
        "external_http_calls": 0,
        "average_ms": round(statistics.fmean(timings), 2),
        "median_ms": round(statistics.median(timings), 2),
        "p95_ms": round(percentile(timings, 0.95), 2),
        "min_ms": round(min(timings), 2),
        "max_ms": round(max(timings), 2),
        "database_queries_per_request": len(queries),
        "query_sample": [item["sql"] for item in queries[:8]],
        "response_bytes": response_bytes,
        "python": sys.version.split()[0],
    }
    with (BASE / "docs" / "api_benchmark.json").open("w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
