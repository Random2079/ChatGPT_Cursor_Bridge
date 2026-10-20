"""Offline tests: conversation pin, draft guard, reply correlation."""

from __future__ import annotations

import pytest

from bridge.adapters.base import AdapterAmbiguity
from bridge.adapters.chatgpt_guard import (
    correlate_assistant_to_outbound,
    drafts_conflict,
    extract_conversation_id,
)
from bridge.adapters.base import AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.discover import ChatTarget
from bridge.markers import SEND_MARKER
from chatgpt_phased_fake_cdp import PhasedFakeCdp


def _target(url: str, tid: str = "T1") -> ChatTarget:
    return ChatTarget(
        port=9222,
        target_id=tid,
        title="Bridge only",
        url=url,
        ws_url=f"ws://127.0.0.1:9/devtools/page/{tid}",
        kind="chatgpt",
    )


@pytest.fixture(autouse=True)
def _fake_cdp(monkeypatch):
    PhasedFakeCdp.instances.clear()
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.SyncCdp", PhasedFakeCdp)
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.time.sleep", lambda *_a, **_k: None)


def test_extract_conversation_id():
    assert extract_conversation_id("https://chatgpt.com/c/abc-123?x=1") == "abc-123"
    assert extract_conversation_id("https://chatgpt.com/") is None


def test_drafts_conflict():
    assert not drafts_conflict("", "hello")
    assert not drafts_conflict("hello", "hello")
    assert drafts_conflict("user typing", "hello")


def test_correlate_assistant_to_outbound():
    users = ["seed", "test pong 1"]
    assists = ["ping [[BRIDGE:SEND]]", "ack"]
    assert correlate_assistant_to_outbound(users, assists, "test pong 1") == "ack"
    assert correlate_assistant_to_outbound(users, assists, "missing") is None
    assert correlate_assistant_to_outbound(users, ["only one"], "test pong 1") is None


def test_pin_on_bind():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    assert ad.pinned_conversation_id == "PINNED-ID-111"
    assert ad.pinned_target_id == "T1"


def test_url_mismatch_blocks_read_and_send():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.state["href"] = "https://chatgpt.com/c/OTHER-CHAT-999"
    cdp.state["conversationId"] = "OTHER-CHAT-999"
    with pytest.raises(AdapterAmbiguity, match="conversation mismatch"):
        ad.is_generating()
    with pytest.raises(AdapterAmbiguity, match="conversation mismatch"):
        ad.paste_and_send("hello")


def test_foreign_draft_blocks_send():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.state["draft"] = "личная заметка пользователя"
    with pytest.raises(AdapterAmbiguity, match="user draft"):
        ad.paste_and_send("test pong 1")


def test_foreign_assistant_turn_refused_without_correlation():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.state["body"] = (
        "Вы сказали:\nold\nChatGPT сказал:\nunrelated personal reply\n"
        "Нравится стиль\n"
    )
    # bootstrap seed without SEND → refuse
    with pytest.raises(AdapterAmbiguity, match="bootstrap seed refused|no \\[\\[BRIDGE:SEND\\]\\]"):
        ad.copy_last_response()


def test_bootstrap_ignores_older_send_marker():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.state["body"] = (
        "Вы сказали:\nold\n"
        "ChatGPT сказал:\nold ping\n[[BRIDGE:SEND]]\n"
        "Вы сказали:\nlater\n"
        "ChatGPT сказал:\nnew reply without marker\n"
    )
    with pytest.raises(AdapterAmbiguity, match="bootstrap seed refused|no \\[\\[BRIDGE:SEND\\]\\]"):
        ad.copy_last_response()


def test_bootstrap_seed_with_send_ok_once():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    seed = f"test ping 1\n{SEND_MARKER}"
    cdp.state["body"] = f"Вы сказали:\nboot\nChatGPT сказал:\n{seed}\n"
    assert ad.copy_last_response() == seed
    # second uncorrelated read refused
    with pytest.raises(AdapterAmbiguity, match="uncorrelated|no pending outbound"):
        ad.copy_last_response()


def test_correlated_reply_after_send():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = PhasedFakeCdp.instances[-1]
    cdp.state["draft"] = ""
    ad.paste_and_send("test pong 1")
    assert ad._pending_outbound == "test pong 1"
    # foreign last assistant alone is not enough — need pairing
    cdp.state["body"] = (
        "Вы сказали:\nother\nChatGPT сказал:\nnoise\n"
        "Вы сказали:\ntest pong 1\nChatGPT сказал:\nbridge ack ok\n"
    )
    assert ad.copy_last_response() == "bridge ack ok"


def test_pin_change_after_insert_is_uncertain():
    ad = ChatGPTCdpAdapter(
        _target("https://chatgpt.com/c/PINNED-ID-111"),
        send_button_timeout=0.05,
        ack_timeout=0.05,
        send_poll_interval=0.001,
    )
    cdp = PhasedFakeCdp.instances[-1]
    cdp.pin_after_insert = "SWITCHED"
    with pytest.raises(AdapterSendUncertain, match="conversation mismatch"):
        ad.paste_and_send("x")
