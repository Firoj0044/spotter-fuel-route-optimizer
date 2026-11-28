"""Request validation for the route-planning endpoint."""

import re

from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    """Validate the two required locations and the optional quality mode."""

    start_location = serializers.CharField(max_length=500, min_length=1)
    destination = serializers.CharField(max_length=500, min_length=1)
    station_quality = serializers.ChoiceField(
        choices=["verified", "ambiguous"],
        required=False,
        default="verified",
        help_text=(
            "Default 'verified' uses only address-consistent stations. "
            "'ambiguous' is diagnostic only and is not used for normal planning."
        ),
    )

    def validate(self, attrs):
        """Reject control characters and a same-origin/same-destination trip."""
        for field in ("start_location", "destination"):
            value = attrs[field]
            if re.search(r"[\x00-\x1f\x7f]", value):
                raise serializers.ValidationError(
                    {field: "Control characters are not allowed."}
                )
        if (
            attrs["start_location"].strip().casefold()
            == attrs["destination"].strip().casefold()
        ):
            raise serializers.ValidationError(
                {"destination": "Destination must differ from the start location."}
            )
        return attrs
