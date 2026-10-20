"""Phased ChatGPT send: Node DOM fixtures + Python adapter integration."""

from __future__ import annotations

import inspect
import json
import shutil
import subprocess

import pytest

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.chatgpt_send_js import (
    CLICK_SEND_JS_TMPL,
    INSERT_JS_TMPL,
    PROBE_SEND_JS_TMPL,
    click_send_js,
    insert_js,
    probe_send_js,
)
from bridge.cdp.discover import ChatTarget
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.safety import SafetyConfig
from bridge.send_journal import SendJournal, SendResult
from chatgpt_phased_fake_cdp import PhasedFakeCdp
from test_send_journal import _ChatGptSrc, _UncertainOnFirstSend, _engine, _wait_paused


def _target(url: str = "https://chatgpt.com/c/PINNED-ID-111") -> ChatTarget:
    return ChatTarget(
        port=9222,
        target_id="T1",
        title="Bridge only",
        url=url,
        ws_url="ws://127.0.0.1:9/devtools/page/T1",
        kind="chatgpt",
    )


def _fast(ad: ChatGPTCdpAdapter) -> ChatGPTCdpAdapter:
    ad.send_button_timeout = 0.08
    ad.ack_timeout = 0.08
    ad.send_poll_interval = 0.001
    return ad


@pytest.fixture(autouse=True)
def _patch_cdp(monkeypatch):
    PhasedFakeCdp.instances.clear()
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.SyncCdp", PhasedFakeCdp)
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.time.sleep", lambda *_a, **_k: None)


def test_adapter_success_requires_ack_not_click_only():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.lose_ack_until = 999
    with pytest.raises(AdapterSendUncertain, match="ack timeout"):
        ad.paste_and_send("test pong 1", ack_timeout=0.02, poll_interval=0.001)
    assert cdp.click_count == 1


def test_adapter_delayed_button_then_single_click():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.probe_calls_before_ready = 2
    ad.paste_and_send("test pong 1", poll_interval=0.001)
    assert cdp.click_count == 1


def test_adapter_lost_click_response_is_uncertain():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.lose_click_response = True
    with pytest.raises(AdapterSendUncertain):
        ad.paste_and_send("x", poll_interval=0.001)
    assert cdp.click_count == 1


def test_duplicate_old_user_text_still_needs_new_id():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.user_turns = [{"id": "old", "text": "dup"}]
    ad.paste_and_send("dup", poll_interval=0.001)
    assert cdp.click_count == 1
    assert len(cdp.user_turns) == 2 and cdp.user_turns[-1]["id"] != "old"


def test_ambiguous_composers_refuse():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.composer_count = 2
    with pytest.raises(AdapterAmbiguity, match="insert failed|ambiguous"):
        ad.paste_and_send("x", poll_interval=0.001)


def test_button_disappears_before_click():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.scoped_send_count = 0
    with pytest.raises(AdapterAmbiguity, match="not ready|scoped"):
        ad.paste_and_send("x", send_button_timeout=0.02, poll_interval=0.001)
    assert cdp.click_count == 0


def test_composer_replaced_before_click():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.replace_composer_after_insert = True
    with pytest.raises(AdapterAmbiguity, match="composer_replaced|scoped click"):
        ad.paste_and_send("x", poll_interval=0.001)
    assert cdp.click_count == 0


def test_stop_before_click_cancels_without_second_click():
    ad = _fast(ChatGPTCdpAdapter(_target()))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.probe_calls_before_ready = 5
    seen = {"n": 0}

    def cancel():
        seen["n"] += 1
        return seen["n"] > 1

    with pytest.raises(AdapterSendUncertain, match="cancelled"):
        ad.paste_and_send("x", cancel=cancel, poll_interval=0.001)
    assert cdp.click_count == 0


def test_engine_unknown_send_blocks_resume(isolated_send_journal):
    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    eng = _engine(src, dst, isolated_send_journal)
    eng.start()
    _wait_paused(eng)
    eng.resume()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    journal = SendJournal.open(isolated_send_journal)
    rec = journal.find_blocking_operation()
    assert rec is not None and rec.result == SendResult.UNCERTAIN.value
    journal.close()
    assert dst.sends == 1 and eng.relays == 0


def test_chatgpt_paste_and_send_uses_phased_evaluates_no_retry_loop():
    src = inspect.getsource(ChatGPTCdpAdapter)
    assert "await_promise=False" in src
    assert src.count("_evaluate_send_phase") >= 4
    assert "dispatchEvent" not in src
    assert "while " in src  # bounded poll loops only


def test_js_snippets_have_no_async_promises():
    for label, src in (
        ("insert", INSERT_JS_TMPL),
        ("probe", PROBE_SEND_JS_TMPL),
        ("click", CLICK_SEND_JS_TMPL),
    ):
        assert "async" not in src, label
        assert "await " not in src, label
        assert "new Promise" not in src, label
        assert "setTimeout" not in src, label
