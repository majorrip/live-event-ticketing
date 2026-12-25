import logging

from config.celery import app

log = logging.getLogger(__name__)


def enqueue(task: str, *args: object, countdown: float = 0) -> None:
    """Queue a background job. If Redis is down the request must still succeed: every job that
    matters is also found again by a periodic sweep."""
    try:
        app.send_task(task, args=args, countdown=countdown)
    except Exception:
        log.exception("Could not queue %s%s; the sweep will pick it up", task, args)
