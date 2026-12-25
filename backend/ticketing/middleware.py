from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from . import clock


def server_time(get_response: Callable[[HttpRequest], HttpResponse]):
    """Every answer carries the server time, so the browser can count down on our clock.

    It is a header and not a body field so that two answers to the same Idempotency-Key
    stay byte-for-byte equal.
    """

    def middleware(request: HttpRequest) -> HttpResponse:
        response = get_response(request)
        response["X-Server-Time"] = str(int(clock.now().timestamp() * 1000))
        return response

    return middleware
