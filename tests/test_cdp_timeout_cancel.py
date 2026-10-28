"""Offline CDP timeout / cancel / late-reply / connection-drop — no live Chrome."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

import pytest

from bridge.adapters.base import AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.client import SyncCdp, _AsyncCdp
from cli_dispatcher.providers.chrome_adapter import (
    DispatcherChatGPTAdapter,
    dispatcher_phase_budget,
)


class _FakeWs:
    """Minimal websocket stand-in for _AsyncCdp (no network)."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self._q: asyncio.Queue = asyncio.Queue()
        self.closed = False
        self.auto_reply = True
        self.reply_delay = 0.0
        self.drop_after_send = False
        self._drop_event: asyncio.Event | None = None

    async def send(self, data: str) -> None:
        msg = json.loads(data)
        self.sent.append(msg)
        if self.drop_after_send:
            assert self._drop_event is not None
            self._drop_event.set()
            return
        if self.auto_reply:

            async def _reply() -> None:
                if self.reply_delay:
                    await asyncio.sleep(self.reply_delay)
                await self._q.put(
                    json.dumps(
                        {
                            "id": msg["id"],
                            "result": {
                                "result": {
                                    "type": "object",
                                    "value": {"ok": True, "phase": "fake"},
                                }
                            },
                        }
                    )
                )

            asyncio.create_task(_reply())

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.drop_after_send:
            assert self._drop_event is not None
            await self._drop_event.wait()
            raise StopAsyncIteration
        raw = await self._q.get()
        if raw is None:
            raise StopAsyncIteration
        return raw

    async def close(self) -> None:
        self.closed = True
        await self._q.put(None)


async def _attach_fake(cdp: _AsyncCdp, ws: _FakeWs) -> None:
    cdp.ws = ws
    if ws.drop_after_send:
        ws._drop_event = asyncio.Event()

    async def reader() -> None:
        try:
            async for raw in ws:
                msg = json.loads(raw)
                mid = msg.get("id")
                fut = cdp._pending.get(mid) if mid is not None else None
                if fut is not None and not fut.done():
                    fut.set_result(msg)
        finally:
            for _mid, fut in list(cdp._pending.items()):
                if not fut.done():
                    fut.set_exception(ConnectionError("CDP connection closed"))

    cdp._reader = asyncio.create_task(reader())


def test_async_evaluate_passes_timeout_to_wait():
    async def body() -> None:
        cdp = _AsyncCdp("ws://fake")
        ws = _FakeWs()
        ws.auto_reply = False
        await _attach_fake(cdp, ws)
        t0 = time.monotonic()
        with pytest.raises(asyncio.TimeoutError):
            await cdp.evaluate("1+1", await_promise=False, timeout=0.15)
        assert time.monotonic() - t0 < 1.0
        assert cdp._pending == {}

    asyncio.run(body())


def test_async_timeout_cancels_pending_late_reply_ignored():
    async def body() -> None:
        cdp = _AsyncCdp("ws://fake")
        ws = _FakeWs()
        ws.auto_reply = False
        await _attach_fake(cdp, ws)

        async def late_reply() -> None:
            await asyncio.sleep(0.35)
            if not ws.sent:
                return
            mid = ws.sent[-1]["id"]
            fut = cdp._pending.get(mid)
            raw = json.dumps(
                {"id": mid, "result": {"result": {"value": {"ok": True, "late": True}}}}
            )
            if fut is not None and not fut.done():
                fut.set_result(json.loads(raw))
            await ws._q.put(raw)

        asyncio.create_task(late_reply())
        with pytest.raises(asyncio.TimeoutError):
            await cdp.evaluate("late()", await_promise=False, timeout=0.08)
        await asyncio.sleep(0.45)
        assert cdp._pending == {}

    asyncio.run(body())


def test_async_connection_drop_fails_pending():
    async def body() -> None:
        cdp = _AsyncCdp("ws://fake")
        ws = _FakeWs()
        ws.auto_reply = False
        ws.drop_after_send = True
        await _attach_fake(cdp, ws)
        with pytest.raises(ConnectionError, match="CDP connection closed"):
            await cdp.evaluate("drop()", await_promise=False, timeout=2.0)
        assert cdp._pending == {}

    asyncio.run(body())


def test_sync_submit_cancels_on_thread_timeout():
    sync = object.__new__(SyncCdp)
    sync._closed = False
    sync._loop = asyncio.new_event_loop()
    started = threading.Event()
    cancelled = threading.Event()

    def _run() -> None:
        asyncio.set_event_loop(sync._loop)
        sync._loop.run_forever()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

    async def slow() -> str:
        started.set()
        try:
            await asyncio.sleep(5.0)
            return "should-not-finish"
        except asyncio.CancelledError:
            cancelled.set()
            raise

    try:
        with pytest.raises(TimeoutError, match="timed out"):
            sync._submit(slow(), timeout=0.12)
        assert started.wait(1.0)
        assert cancelled.wait(1.0)
    finally:
        sync._loop.call_soon_threadsafe(sync._loop.stop)
        thread.join(timeout=2)


def test_sync_evaluate_forwards_timeout_into_async_evaluate(monkeypatch):
    seen: dict[str, Any] = {}

    async def fake_evaluate(self, expression, await_promise=True, timeout=20.0):
        seen["timeout"] = timeout
        seen["expression"] = expression
        return {"ok": True}

    sync = object.__new__(SyncCdp)
    sync._closed = False
    sync._loop = asyncio.new_event_loop()
    sync._cdp = _AsyncCdp("ws://fake")

    def _run() -> None:
        asyncio.set_event_loop(sync._loop)
        sync._loop.run_forever()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    monkeypatch.setattr(_AsyncCdp, "evaluate", fake_evaluate)
    try:
        out = sync.evaluate("EXPR", await_promise=False, timeout=1.25)
        assert out == {"ok": True}
        assert seen["timeout"] == 1.25
        assert seen["expression"] == "EXPR"
    finally:
        sync._loop.call_soon_threadsafe(sync._loop.stop)
        thread.join(timeout=2)


def test_dispatcher_ack_floor_and_insert_budget_separate():
    assert dispatcher_phase_budget("ack", 0.001) == pytest.approx(0.35)
    assert dispatcher_phase_budget("probe_send", 1.5) == pytest.approx(1.5)
    assert dispatcher_phase_budget("baseline", 9.0) == pytest.approx(2.0)
    big = "x" * 70_000
    insert_budget = dispatcher_phase_budget("insert", 2.0, big)
    assert insert_budget == 5.0  # 2 + 70_000//20_000
    assert dispatcher_phase_budget("insert", 2.0, "x" * 200_000) == 8.0  # hard cap
    assert dispatcher_phase_budget("insert", 2.0, "hi") == 2.0


def test_bridge_insert_cap_allows_dispatcher_budget():
    ad = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    ad.pinned_conversation_id = "PIN"
    seen = []

    class FakeCdp:
        def evaluate(self, expression, await_promise=True, timeout=30.0):
            seen.append(timeout)
            return {"ok": True}

    ad._cdp = FakeCdp()
    ad._evaluate_send_phase("return 1", phase="insert", cancel=None, timeout=5.5)
    ad._evaluate_send_phase("return 1", phase="ack", cancel=None, timeout=5.5)
    assert seen == [5.5, 2.0]


def test_bridge_timeout_diagnostic_includes_phase_and_budget():
    ad = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    ad.pinned_conversation_id = "PIN"

    class Boom:
        def evaluate(self, *a, **k):
            raise TimeoutError()

    ad._cdp = Boom()
    with pytest.raises(AdapterSendUncertain) as ei:
        ad._evaluate_send_phase("x", phase="insert", cancel=None, timeout=2.0)
    msg = str(ei.value)
    assert "phase=insert" in msg
    assert "budget=2.00s" in msg
    assert "TimeoutError" in msg
    assert "refuse retry" in msg


def test_dispatcher_insert_budget_forwarded(monkeypatch):
    ad = DispatcherChatGPTAdapter.__new__(DispatcherChatGPTAdapter)
    seen = []

    def fake_super(self, expression, *, phase, cancel=None, timeout=2.0):
        seen.append((phase, timeout, len(expression)))
        return {"ok": True, "confirmed": True, "turnId": "t1"}

    monkeypatch.setattr(ChatGPTCdpAdapter, "_evaluate_send_phase", fake_super)
    big = "BRIDGE_CG_PHASE=insert " + ("я" * 40_000)
    ad._evaluate_send_phase(big, phase="insert", timeout=2.0)
    assert seen[0][0] == "insert"
    assert seen[0][1] > 2.0
    assert seen[0][1] <= 8.0


def test_cancel_flag_still_uncertain_without_evaluate():
    ad = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    ad.pinned_conversation_id = "PIN"
    calls = {"n": 0}

    class FakeCdp:
        def evaluate(self, *a, **k):
            calls["n"] += 1
            return {"ok": True}

    ad._cdp = FakeCdp()
    with pytest.raises(AdapterSendUncertain, match="cancelled"):
        ad._evaluate_send_phase("x", phase="insert", cancel=lambda: True, timeout=2.0)
    assert calls["n"] == 0
