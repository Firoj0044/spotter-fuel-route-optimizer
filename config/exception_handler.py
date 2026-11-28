"""Sanitize unexpected API errors so stack traces never reach a client."""

import logging

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger("fuel_api.errors")


def safe_exception_handler(exc, context):
    """Use DRF's handler for known errors; return a generic body for the rest."""
    response = drf_exception_handler(exc, context)
    if response is not None:
        return response

    logger.exception("Unhandled API error", exc_info=exc)
    return Response(
        {"success": False, "error": "Internal server error"},
        status=500,
    )
