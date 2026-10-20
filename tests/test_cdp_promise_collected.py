"""Regression: CDP Promise was collected must not become a silent retry."""

from __future__ import annotations

import inspect
import time

import pytest

from bridge.adapters.base import AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import _SEND_JS_TMPL as CG_SEND
from bridge.adapters.cdp_cursor import (
    _CLICK_SEND_JS,
    _INSERT_JS_TMPL,
    CursorCdpAdapter,
)
from bridge.cdp.errors import (
    CdpProtocolError,
    is_promise_collected_error,
    is_promise_collected_message,
)
from bridge.engine import BridgeEngine, BridgeState
from bridge.safety import SafetyConfig


def test_promise_collected_helpers():
    err = CdpProtocolError(
        "Runtime.evaluate",
        {"code": -32000, "message": "Promise was collected"},
        await_promise=True,
    )
    assert err.is_promise_collected
    assert err.code == -32000
    assert "awaitPromise=True" in str(err)
    assert is_promise_collected_message("Promise was collected")
    assert is_promise_collected_error(err)
    assert is_promise_collected_error(RuntimeError("Runtime.evaluate: {'message': 'Promise was collected'}"))
    assert not is_promise_collected_error(RuntimeError("timeout"))


def test_cursor_send_js_is_sync_no_promises():
    """Page must not return a Promise — that + awaitPromise caused live -32000."""
    for src, label in (
        (_INSERT_JS_TMPL, "insert"),
        (_CLICK_SEND_JS, "click"),
        (CG_SEND, "chatgpt"),
    ):
        assert "async" not in src, label
        assert "await " not in src, label
        assert "new Promise" not in src, label
        assert "setTimeout" not in src, label
        assert src.lstrip().startswith("(()") or "(() =>" in src[:80], label


def test_cursor_paste_and_send_uses_await_promise_false():
    src = inspect.getsource(CursorCdpAdapter.paste_and_send)
    assert "await_promise=False" in src
    assert "AdapterSendUncertain" in src
    assert src.count("evaluate(") >= 2  # insert + click
    assert "while " not in src
    assert "for " not in src  # no retry loop


def test_cursor_promise_collected_on_click_raises_uncertain_no_ok():
    ad = CursorCdpAdapter.__new__(CursorCdpAdapter)
    ad.settle_seconds = 0.0
    ad._last_snap = {}
    calls = {"n": 0}

    class FakeCdp:
        def evaluate(self, expression, await_promise=True, timeout=30.0):
            calls["n"] += 1
            assert await_promise is False
            if calls["n"] == 1:
                return {"ok": True, "phase": "insert", "inserted": True, "sendNow": True}
            raise CdpProtocolError(
                "Runtime.evaluate",
                {"code": -32000, "message": "Promise was collected"},
                await_promise=False,
            )

    ad._cdp = FakeCdp()
    ad.is_generating = lambda: False  # type: ignore[method-assign]
    ad._snap = lambda: {"streaming": True, "busyReason": "visible_stop", "sendNow": False, "hasPrompt": True, "last": ""}  # type: ignore[method-assign]

    with pytest.raises(AdapterSendUncertain, match="refuse retry"):
        ad.paste_and_send("test ping 1")
    assert calls["n"] == 2  # insert + one click attempt — no retry


def test_engine_send_uncertain_pauses_without_relay_or_retry():
    class Src:
        name = "ChatGPT"
        role = None

        def focus(self):
            return None

        def is_generating(self):
            return False

        def copy_last_response(self):
            return "test ping 1\n[[BRIDGE:SEND]]"

        def paste_and_send(self, text):
            raise AssertionError("source must not send")

        def describe(self):
            return "src"

    class Dst:
        name = "Cursor"
        role = None
        sends = 0

        def focus(self):
            return None

        def is_generating(self):
            return False

        def copy_last_response(self):
            raise AssertionError("dst must not read")

        def paste_and_send(self, text):
            self.sends += 1
            raise AdapterSendUncertain("Promise was collected — refuse retry")

        def describe(self):
            return "dst"

    logs: list[tuple[str, str, str]] = []

    class Log:
        def log(self, who, kind, detail=""):
            logs.append((who, kind, detail))

    src, dst = Src(), Dst()
    eng = BridgeEngine(
        src,
        dst,
        safety=SafetyConfig(max_relays=2, poll_interval_seconds=0.05, settle_seconds=0.01),
        logger=Log(),  # type: ignore[arg-type]
    )
    eng.start()
    deadline = time.monotonic() + 3.0
    while eng.state != BridgeState.PAUSED and time.monotonic() < deadline:
        time.sleep(0.05)
    eng.stop()
    assert eng.state in (BridgeState.PAUSED, BridgeState.STOPPED)
    assert eng.relays == 0
    assert dst.sends == 1  # one attempt, no engine retry loop on same tick
    assert any(k == "SEND_UNCERTAIN" for _, k, _ in logs)
    assert not any(k == "OK" for _, k, _ in logs)


def test_engine_does_not_treat_uncertain_as_ambiguity_only():
    """SEND_UNCERTAIN is a distinct log kind for operators."""
    src = inspect.getsource(BridgeEngine._run)
    assert "SEND_UNCERTAIN" in src
    assert "AdapterSendUncertain" in inspect.getsource(BridgeEngine)
