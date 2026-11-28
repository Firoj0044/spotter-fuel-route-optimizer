"""Small, explicit CORS policy for the JSON API and the same-origin map."""

from fnmatch import fnmatch

from django.conf import settings
from django.http import HttpResponse


class SimpleCorsMiddleware:
    """Answer preflight requests and add CORS headers for configured origins.

    A missing Origin header means a non-browser client (curl, Postman, server)
    and is allowed through unchanged. Wildcards in the allowlist are matched
    only against an actual Origin header.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin", "")
        allowed = bool(origin) and self._origin_allowed(origin)

        if request.method == "OPTIONS" and allowed:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        if allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = ", ".join(
                settings.CORS_ALLOWED_METHODS
            )
            response["Access-Control-Allow-Headers"] = ", ".join(
                settings.CORS_ALLOWED_HEADERS
            )
            response["Vary"] = "Origin"
        return response

    @staticmethod
    def _origin_allowed(origin: str) -> bool:
        """Return True when the browser origin matches the configured list."""
        for pattern in settings.CORS_ALLOWED_ORIGINS:
            if pattern == "*" or fnmatch(origin, pattern):
                return True
        return False
