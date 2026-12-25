"""Seat changes: numbered in the database, then pushed to every open seat map."""

import logging
from datetime import datetime

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connection, transaction

from .models import SeatChange

log = logging.getLogger(__name__)
Change = dict[str, str | None]


def group(event_id: int) -> str:
    return f"seatmap.{event_id}"


def held(label: str, until: datetime) -> Change:
    return {"seat": label, "state": "held", "until": until.isoformat()}


def free(label: str) -> Change:
    return {"seat": label, "state": "free", "until": None}


def sold(label: str) -> Change:
    return {"seat": label, "state": "sold", "until": None}


def record(event_id: int, changes: list[Change], at: datetime) -> None:
    """Call this last in the transaction.

    The counter row is locked until commit, so version numbers follow commit order and have no
    holes: a browser that sees 7 after 5 knows for certain that it missed something.
    """
    if not changes:
        return
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO ticketing_seatmapversion (event_id, seq) VALUES (%s, 1) "
            "ON CONFLICT (event_id) DO UPDATE SET seq = ticketing_seatmapversion.seq + 1 "
            "RETURNING seq",
            [event_id],
        )
        (seq,) = cur.fetchone()
    SeatChange.objects.create(event_id=event_id, seq=seq, changes=changes, created_at=at)
    transaction.on_commit(lambda: publish(event_id, seq, changes))


def publish(event_id: int, seq: int, changes: list[Change]) -> None:
    """Best effort. A lost message is noticed by the browser through the version number."""
    try:
        async_to_sync(get_channel_layer().group_send)(
            group(event_id), {"type": "seats.changed", "seq": seq, "changes": changes}
        )
    except Exception:
        log.exception("Seat change %s of event %s was not pushed", seq, event_id)
