"""Offline: Dispatcher correlated-reply settle (no live Chrome Send)."""
from __future__ import annotations

import time

import pytest

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.discover import ChatTarget
from cli_dispatcher.project_protocol import parse_coordinator_response
from cli_dispatcher.providers.chrome_adapter import DispatcherChatGPTAdapter
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider


PIN = "PINNED-ID-111"


def _adapter(*, generating=False) -> DispatcherChatGPTAdapter:
    ad = DispatcherChatGPTAdapter.__new__(DispatcherChatGPTAdapter)
    ad.pinned_conversation_id = PIN
    ad._pending_outbound = "outbound-hello"
    ad._dispatcher_ack = "node:ack-1"
    ad.reply_stable_samples = 3
    ad.reply_stable_gap = 0.01
    ad.reply_stable_budget = 0.5
    ad._gen = generating

    def is_generating():
        return bool(ad._gen)

    ad.is_generating = is_generating  # type: ignore[method-assign]
    return ad


class SeqCdp:
    def call(self, method, params=None, **kwargs):
        assert method == 'Emulation.setFocusEmulationEnabled'
        return {}

    def __init__(self, sequence):
        self.sequence = list(sequence)
        self.i = 0
        self.calls = 0
        self.expressions = []

    def evaluate(self, expression, await_promise=False, timeout=5.0):
        self.calls += 1
        self.expressions.append(expression)
        if self.i >= len(self.sequence):
            item = self.sequence[-1]
        else:
            item = self.sequence[self.i]
            self.i += 1
        return item() if callable(item) else item


def test_partial_then_stable_reply_accepted():
    ad = _adapter()
    ad._cdp = SeqCdp(
        [
            {"ok": True, "ready": False, "streaming": True, "text": "{", "turnId": "node:ack-1"},
            {"ok": True, "ready": False, "streaming": True, "text": '{"action":', "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": '{"action":"execute","instruction":"x","reason":"y"}', "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": '{"action":"execute","instruction":"x","reason":"y"}', "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": '{"action":"execute","instruction":"x","reason":"y"}', "turnId": "node:ack-1"},
        ]
    )
    text = ad.copy_last_response()
    assert '"action":"execute"' in text
    assert ad._cdp.calls >= 5


def test_text_change_during_read_resets_stability():
    ad = _adapter()
    ad.reply_stable_budget = 1.0
    final = '{"action":"complete","instruction":"","reason":"done"}'
    ad._cdp = SeqCdp(
        [
            {"ok": True, "ready": True, "streaming": False, "text": "partial-A", "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": "partial-B", "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": final, "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": final, "turnId": "node:ack-1"},
            {"ok": True, "ready": True, "streaming": False, "text": final, "turnId": "node:ack-1"},
        ]
    )
    assert ad.copy_last_response() == final


def test_finished_stable_reply_returns_without_resend_path():
    ad = _adapter()
    body = {"ok": True, "ready": True, "streaming": False, "text": "DONE", "turnId": "node:ack-1"}
    ad._cdp = SeqCdp([body, body, body])
    assert ad.copy_last_response() == "DONE"
    assert ad._cdp.calls == 3


def test_settle_timeout_is_ambiguous_not_success():
    ad = _adapter()
    ad.reply_stable_budget = 0.08
    ad.reply_stable_gap = 0.02
    # Always ready but never repeats enough times before budget (text keeps changing).
    n = {"n": 0}

    def changing():
        n["n"] += 1
        return {
            "ok": True,
            "ready": True,
            "streaming": False,
            "text": f"grow-{n['n']}",
            "turnId": "node:ack-1",
        }

    ad._cdp = SeqCdp([changing])
    t0 = time.monotonic()
    with pytest.raises(AdapterAmbiguity, match="correlated reply unstable"):
        ad.copy_last_response()
    assert time.monotonic() - t0 < 1.0


def test_wrong_correlation_hard_stops():
    ad = _adapter()
    ad._cdp = SeqCdp(
        [{"ok": False, "reason": "reply_operation_changed"}]
    )
    with pytest.raises(AdapterAmbiguity, match="reply_operation_changed"):
        ad.copy_last_response()
    assert ad._cdp.calls == 1


def test_no_ack_refuses_stale_reply():
    ad = _adapter()
    ad._dispatcher_ack = None
    ad._cdp = SeqCdp([{"ok": True, "ready": True, "text": "x"}])
    with pytest.raises(AdapterAmbiguity, match="no acknowledged outbound"):
        ad.copy_last_response()
    assert ad._cdp.calls == 0


def test_malformed_json_is_returned_opaque_parser_rejects():
    """Settle layer does not parse JSON; coordinator protocol fail-closes separately."""
    ad = _adapter()
    bad = "JSON\n{not-json"
    body = {"ok": True, "ready": True, "streaming": False, "text": bad, "turnId": "node:ack-1"}
    ad._cdp = SeqCdp([body, body, body])
    text = ad.copy_last_response()
    assert text == bad
    decision = parse_coordinator_response(text)
    assert not decision.ok and decision.error == "malformed JSON"


def test_provider_waits_through_partial_without_second_submit():
    class FakeAdapter:
        def __init__(self):
            self.submits = 0
            self.reads = 0
            self.pinned_conversation_id = PIN

        def paste_and_send(self, text, *, cancel=None, attachment=None):
            self.submits += 1

        def is_generating(self):
            return False

        def copy_last_response(self):
            self.reads += 1
            if self.reads < 4:
                raise AdapterAmbiguity("ChatGPT: correlated reply unstable")
            return '{"action":"complete","instruction":"","reason":"ok"}'

    fake = FakeAdapter()
    prov = ChromeGptProvider(pin=PIN, adapter=fake, poll_interval=0.001, reply_timeout=2.0)
    prov.set_pin(PIN, port=9222)
    result = prov.send("hello", session_id=PIN)
    assert result.outcome == "ok"
    assert result.text.startswith("{")
    assert fake.submits == 1
    assert fake.reads == 4


def test_hard_pin_error_does_not_retry_submit():
    class FakeAdapter:
        def __init__(self):
            self.submits = 0

        def paste_and_send(self, text, *, cancel=None, attachment=None):
            self.submits += 1

        def is_generating(self):
            return False

        def copy_last_response(self):
            raise AdapterAmbiguity("Dispatcher reply: {'ok': False, 'reason': 'conversation_mismatch'}")

    fake = FakeAdapter()
    result = ChromeGptProvider(pin=PIN, adapter=fake, reply_timeout=1.0).send("hello", session_id=PIN)
    assert result.outcome == "uncertain"
    assert fake.submits == 1


def test_streaming_flag_in_reply_js_keeps_ready_false():
    """reply_js source must gate ready on !streaming (regression against sleep-only settle)."""
    from cli_dispatcher.providers.chrome_adapter import reply_js

    src = reply_js(PIN, "node:1", "wanted")
    assert "streaming" in src
    assert "ready:!!text&&!streaming" in src.replace(" ", "")


def test_send_uncertain_still_not_retried_on_click_loss(monkeypatch):
    """Regression: AdapterSendUncertain after one click must not call paste again."""
    calls = {"n": 0}

    class Boom(DispatcherChatGPTAdapter):
        def paste_and_send(self, text, *, cancel=None, attachment=None):
            calls["n"] += 1
            raise AdapterSendUncertain("ChatGPT phase=click_send: CDP result lost; refuse retry")

    ad = Boom.__new__(Boom)
    ad.pinned_conversation_id = PIN
    result = ChromeGptProvider(pin=PIN, adapter=ad, reply_timeout=1.0).send("x", session_id=PIN)
    assert result.outcome == "uncertain"
    assert calls["n"] == 1
