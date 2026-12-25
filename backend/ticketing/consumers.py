"""One WebSocket per open seat map. It only ever sends; clients cannot change seats here."""

from typing import Any

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from . import clock, live
from .api.present import map_version
from .api.views import visible_events

SIGNED_OUT, NOT_ALLOWED = 4401, 4404


class SeatMapConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self) -> None:
        self.event_id: int = self.scope["url_route"]["kwargs"]["event_id"]
        user = self.scope["user"]
        await self.accept()  # accept first, or the browser never sees the close code
        if not user.is_authenticated:
            await self.close(SIGNED_OUT)
            return
        allowed = await database_sync_to_async(
            lambda: visible_events(user).filter(pk=self.event_id).exists()
        )()
        if not allowed:
            await self.close(NOT_ALLOWED)
            return
        # Join before reading the version: nothing can fall between the two.
        await self.channel_layer.group_add(live.group(self.event_id), self.channel_name)
        await self.send_version("hello")

    async def disconnect(self, code: int) -> None:
        await self.channel_layer.group_discard(live.group(self.event_id), self.channel_name)

    async def receive_json(self, content: Any, **kwargs: Any) -> None:
        # The browser pings every few seconds. The answer proves the line is alive and carries
        # the current version, so a lost last message is noticed too.
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_version("pong")

    async def send_version(self, kind: str) -> None:
        seq = await database_sync_to_async(map_version)(self.event_id)
        now = await database_sync_to_async(clock.now)()
        await self.send_json(
            {"type": kind, "seq": seq, "server_time": int(now.timestamp() * 1000)}
        )

    async def seats_changed(self, message: dict[str, Any]) -> None:
        await self.send_json(
            {"type": "seats", "seq": message["seq"], "changes": message["changes"]}
        )
