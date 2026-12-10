from __future__ import annotations

import asyncio
import json

import pytest

import app.main as main_module
from app.sse import SSEBroadcaster


@pytest.mark.asyncio
async def test_broadcaster_fanout_slow_client_drop_and_cleanup() -> None:
    broadcaster = SSEBroadcaster(max_queue_size=2)
    assert broadcaster.subscriber_count == 0

    async with broadcaster.subscribe() as q_fast, broadcaster.subscribe() as q_slow:
        assert broadcaster.subscriber_count == 2

        # Push 3 events into queue of size 2 without draining q_slow
        broadcaster.publish("snapshot", {"seq": 1})
        broadcaster.publish("snapshot", {"seq": 2})
        broadcaster.publish("snapshot", {"seq": 3})

        # Slow client dropped oldest (seq 1) and retained latest (seq 2, seq 3)
        ev1 = q_slow.get_nowait()
        ev2 = q_slow.get_nowait()
        assert ev1 == ("snapshot", {"seq": 2})
        assert ev2 == ("snapshot", {"seq": 3})
        assert q_slow.empty()

        # Fast client also received events
        assert q_fast.get_nowait() == ("snapshot", {"seq": 2})
        assert q_fast.get_nowait() == ("snapshot", {"seq": 3})

    # Subscribers cleaned up on exit
    assert broadcaster.subscriber_count == 0


@pytest.mark.asyncio
async def test_sse_stream_endpoint_headers_snapshot_alert_and_heartbeat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broadcaster = SSEBroadcaster(max_queue_size=8)
    monkeypatch.setattr(main_module.service, "broadcaster", broadcaster)
    monkeypatch.setattr(main_module, "SSE_HEARTBEAT_SECONDS", 0.05)

    response_status: int | None = None
    response_headers: dict[str, str] = {}
    chunks: list[str] = []
    disconnect_event = asyncio.Event()
    done_event = asyncio.Event()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/stream",
        "raw_path": b"/api/stream",
        "query_string": b"",
        "headers": [(b"accept", b"text/event-stream")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }

    async def receive() -> dict:
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        nonlocal response_status
        if message["type"] == "http.response.start":
            response_status = message["status"]
            for k, v in message.get("headers", []):
                response_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            body = message.get("body", b"")
            if body:
                chunks.append(body.decode("utf-8"))
                joined = "".join(chunks)
                if (
                    "event: snapshot" in joined
                    and "eastmoney+tencent" in joined
                    and "event: alert" in joined
                    and ": ping" in joined
                ):
                    done_event.set()
                    disconnect_event.set()

    app_task = asyncio.create_task(main_module.app(scope, receive, send))

    # Wait until subscriber attaches
    for _ in range(50):
        if broadcaster.subscriber_count >= 1:
            break
        await asyncio.sleep(0.01)
    assert broadcaster.subscriber_count == 1

    broadcaster.publish("snapshot", {"source": "eastmoney+tencent", "quotes": []})
    broadcaster.publish(
        "alert",
        {
            "id": 99,
            "level": "STRONG",
            "direction": "BUY",
            "title": "沪深300组强共振护盘",
        },
    )

    await asyncio.wait_for(done_event.wait(), timeout=2.0)
    await asyncio.wait_for(app_task, timeout=2.0)

    assert response_status == 200
    assert "text/event-stream" in response_headers.get("content-type", "")
    assert "no-cache" in response_headers.get("cache-control", "")
    assert response_headers.get("x-accel-buffering") == "no"

    raw_stream = "".join(chunks)
    assert ": ping\n\n" in raw_stream

    # Parse SSE frames
    frames: list[tuple[str, dict]] = []
    for block in raw_stream.split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        ev_name = ""
        ev_data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                ev_data = line.split(":", 1)[1].strip()
        if ev_name and ev_data:
            frames.append((ev_name, json.loads(ev_data)))

    snapshots = [p for e, p in frames if e == "snapshot"]
    alerts = [p for e, p in frames if e == "alert"]
    assert any(s.get("source") == "eastmoney+tencent" for s in snapshots)
    assert len(alerts) == 1
    assert alerts[0]["level"] == "STRONG"
    assert alerts[0]["title"] == "沪深300组强共振护盘"

    # Subscriber cleaned up after disconnect
    assert broadcaster.subscriber_count == 0
