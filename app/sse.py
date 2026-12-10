from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Request

SSEFrame = tuple[str, dict[str, Any]]


def format_sse_event(event: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {data}\n\n"


class SSEBroadcaster:
    """In-memory pub/sub broadcaster with per-client bounded queues."""

    def __init__(self, max_queue_size: int = 16) -> None:
        self._max_queue_size = max(1, max_queue_size)
        self._subscribers: set[asyncio.Queue[SSEFrame]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[SSEFrame]]:
        queue: asyncio.Queue[SSEFrame] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)

    def publish(self, event: str, payload: dict[str, Any]) -> int:
        """Non-blocking broadcast; evicts oldest item if a slow client's queue is full."""
        delivered = 0
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait((event, payload))
                delivered += 1
            except asyncio.QueueFull:
                pass
        return delivered

    async def stream_events(
        self,
        request: Request,
        initial_snapshot: dict[str, Any] | None = None,
        heartbeat_seconds: float = 25.0,
    ) -> AsyncIterator[str]:
        async with self.subscribe() as queue:
            if initial_snapshot is not None:
                yield format_sse_event("snapshot", initial_snapshot)

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event, payload = await asyncio.wait_for(
                        queue.get(), timeout=heartbeat_seconds
                    )
                    yield format_sse_event(event, payload)
                except TimeoutError:
                    yield ": ping\n\n"
                except asyncio.CancelledError:
                    break
