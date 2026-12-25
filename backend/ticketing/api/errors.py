from dataclasses import asdict

from django.http import Http404
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler
from rest_framework.views import set_rollback

from ..errors import Problem


def exception_handler(error: Exception, context: dict) -> Response | None:
    """One error shape for the whole API: {"error": {code, message, violations}}."""
    if isinstance(error, Problem):
        set_rollback()
        return _body(error.status, error.code, error.message, [asdict(v) for v in error.violations])
    response = drf_handler(error, context)
    if response is None:
        return None  # a real bug: Django answers 500 and logs it
    if isinstance(error, Http404):
        return _body(404, "NOT_FOUND", "Not found.")
    detail = error.detail if isinstance(error, APIException) else str(error)
    if response.status_code == 400 and not isinstance(detail, str):
        detail = "The request is not valid: " + str(response.data)
    code = {401: "NOT_SIGNED_IN", 403: "FORBIDDEN", 429: "RATE_LIMITED"}.get(
        response.status_code, "INVALID"
    )
    result = _body(response.status_code, code, str(detail))
    if "WWW-Authenticate" in response:
        result["WWW-Authenticate"] = response["WWW-Authenticate"]
    return result


def _body(status: int, code: str, message: str, violations: list | None = None) -> Response:
    return Response(
        {"error": {"code": code, "message": message, "violations": violations or []}},
        status=status,
    )
