"""Offline tests: conversation pin, draft guard, reply correlation."""

from __future__ import annotations

import pytest

from bridge.adapters.base import AdapterAmbiguity
from bridge.adapters.chatgpt_guard import (
    correlate_assistant_to_outbound,
    drafts_conflict,
    extract_conversation_id,
)
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.discover import ChatTarget
from bridge.markers import SEND_MARKER


def _target(url: str, tid: str = "T1") -> ChatTarget:
    return ChatTarget(
        port=9222,
        target_id=tid,
        title="Bridge only",
        url=url,
        ws_url=f"ws://127.0.0.1:9/devtools/page/{tid}",
        kind="chatgpt",
    )


class FakeCdp:
    """Minimal SyncCdp stand-in driven by mutable page state."""

    instances: list["FakeCdp"] = []

    def __init__(self, ws_url: str, *, enable_runtime: bool = True) -> None:
        self.ws_url = ws_url
        self.state: dict = {
            "href": "https://chatgpt.com/c/PINNED-ID-111",
            "conversationId": "PINNED-ID-111",
            "streaming": False,
            "draft": "",
            "body": "",
            "isConversation": True,
            "title": "Bridge only",
            "hasComposer": True,
        }
        self.last_send_js: str | None = None
        self.send_result: dict = {"ok": True, "href": self.state["href"], "id": "PINNED-ID-111"}
        FakeCdp.instances.append(self)

    def evaluate(self, expression: str, await_promise: bool = True, timeout: float = 30.0):
        if "const pinned" in expression or "pinned =" in expression or "const pinned =" in expression:
            self.last_send_js = expression
            # Simulate JS guards using current state (same logic as send JS)
            pinned = "PINNED-ID-111"
            if "PINNED-ID-111" in expression:
                # extract pinned from js dumps
                import re

                m = re.search(r'const pinned = ("(?:\\.|[^"\\])*")', expression)
                if m:
                    pinned = __import__("json").loads(m.group(1))
            cur = self.state.get("conversationId") or ""
            if pinned and cur != pinned:
                return {
                    "ok": False,
                    "reason": "conversation_mismatch",
                    "href": self.state["href"],
                    "id": cur,
                    "pinned": pinned,
                }
            draft = self.state.get("draft") or ""
            # outbound text
            tm = __import__("re").search(r'const text = ("(?:\\.|[^"\\])*")', expression)
            text = __import__("json").loads(tm.group(1)) if tm else ""
            if draft and " ".join(draft.split()) != " ".join(text.split()):
                return {"ok": False, "reason": "composer_draft", "draft": draft[:120]}
            return dict(self.send_result)
        # page state
        return {
            "href": self.state["href"],
            "conversationId": self.state["conversationId"],
            "title": self.state["title"],
            "streaming": self.state["streaming"],
            "draft": self.state["draft"],
            "hasComposer": True,
            "isConversation": bool(self.state.get("conversationId")),
            "body": self.state["body"],
        }

    def close(self) -> None:
        return

    def click_aria_label(self, label: str, timeout: float = 20.0) -> bool:
        return False


@pytest.fixture(autouse=True)
def _fake_cdp(monkeypatch):
    FakeCdp.instances.clear()
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.SyncCdp", FakeCdp)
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
    cdp = FakeCdp.instances[-1]
    cdp.state["href"] = "https://chatgpt.com/c/OTHER-CHAT-999"
    cdp.state["conversationId"] = "OTHER-CHAT-999"
    with pytest.raises(AdapterAmbiguity, match="conversation mismatch"):
        ad.is_generating()
    with pytest.raises(AdapterAmbiguity, match="conversation mismatch"):
        ad.paste_and_send("hello")


def test_foreign_draft_blocks_send():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = FakeCdp.instances[-1]
    cdp.state["draft"] = "личная заметка пользователя"
    with pytest.raises(AdapterAmbiguity, match="user draft"):
        ad.paste_and_send("test pong 1")


def test_foreign_assistant_turn_refused_without_correlation():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = FakeCdp.instances[-1]
    cdp.state["body"] = (
        "Вы сказали:\nold\nChatGPT сказал:\nunrelated personal reply\n"
        "Нравится стиль\n"
    )
    # bootstrap seed without SEND → refuse
    with pytest.raises(AdapterAmbiguity, match="bootstrap seed refused|no \\[\\[BRIDGE:SEND\\]\\]"):
        ad.copy_last_response()


def test_bootstrap_ignores_older_send_marker():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = FakeCdp.instances[-1]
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
    cdp = FakeCdp.instances[-1]
    seed = f"test ping 1\n{SEND_MARKER}"
    cdp.state["body"] = f"Вы сказали:\nboot\nChatGPT сказал:\n{seed}\n"
    assert ad.copy_last_response() == seed
    # second uncorrelated read refused
    with pytest.raises(AdapterAmbiguity, match="uncorrelated|no pending outbound"):
        ad.copy_last_response()


def test_correlated_reply_after_send():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = FakeCdp.instances[-1]
    cdp.state["draft"] = ""
    ad.paste_and_send("test pong 1")
    assert ad._pending_outbound == "test pong 1"
    # foreign last assistant alone is not enough — need pairing
    cdp.state["body"] = (
        "Вы сказали:\nother\nChatGPT сказал:\nnoise\n"
        "Вы сказали:\ntest pong 1\nChatGPT сказал:\nbridge ack ok\n"
    )
    assert ad.copy_last_response() == "bridge ack ok"


def test_send_js_mismatch_reason_surfaces():
    ad = ChatGPTCdpAdapter(_target("https://chatgpt.com/c/PINNED-ID-111"))
    cdp = FakeCdp.instances[-1]
    cdp.state["conversationId"] = "PINNED-ID-111"
    cdp.send_result = {
        "ok": False,
        "reason": "conversation_mismatch_before_click",
        "href": "https://chatgpt.com/c/SWITCHED",
        "id": "SWITCHED",
        "pinned": "PINNED-ID-111",
    }
    with pytest.raises(AdapterAmbiguity, match="conversation mismatch"):
        ad.paste_and_send("x")