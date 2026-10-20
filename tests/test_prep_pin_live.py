"""Offline tests for pin-live prep (no real CDP clicks/sends)."""

from __future__ import annotations

from bridge.adapters.base import AdapterAmbiguity
from bridge.cdp.discover import ChatTarget
from bridge import prep_pin_live as prep


def _cg(title: str = "Bridge test", url: str = "https://chatgpt.com/c/abc-123") -> ChatTarget:
    return ChatTarget(
        port=9222,
        target_id="T1",
        title=title,
        url=url,
        ws_url="ws://127.0.0.1:9/devtools/page/T1",
        kind="chatgpt",
    )


def test_select_refuses_when_busy_other_agent(monkeypatch):
    class FakeAd:
        def __init__(self):
            self._cdp = self

        def evaluate(self, js):
            if "already" in js or "found: true" in js or "const want" in js:
                return {"found": True, "already": False, "busyStop": True}
            raise AssertionError("must not click")

        def is_generating(self):
            return True

    r = prep.select_cursor_agent_safe(FakeAd())  # type: ignore[arg-type]
    assert r["ok"] is False
    assert r["reason"] == "refuse_interrupt_busy_agent"


def test_select_skips_click_when_already(monkeypatch):
    class FakeAd:
        def __init__(self):
            self._cdp = self
            self.clicked = False

        def evaluate(self, js):
            if "el.click" in js:
                self.clicked = True
                return {"ok": True}
            return {"found": True, "already": True, "busyStop": False}

        def is_generating(self):
            return False

    ad = FakeAd()
    r = prep.select_cursor_agent_safe(ad)  # type: ignore[arg-type]
    assert r["ok"] is True
    assert r.get("already") is True
    assert ad.clicked is False


def test_select_clicks_when_idle(monkeypatch):
    class FakeAd:
        def __init__(self):
            self._cdp = self
            self.n = 0

        def evaluate(self, js):
            self.n += 1
            if "el.click" in js:
                return {"ok": True, "text": "Bridge test protocol"}
            return {"found": True, "already": False, "busyStop": False}

        def is_generating(self):
            return False

    monkeypatch.setattr(prep.time, "sleep", lambda _s: None)
    r = prep.select_cursor_agent_safe(FakeAd())  # type: ignore[arg-type]
    assert r["ok"] is True
    assert r.get("clicked") is True


def test_seed_refuses_non_bridge_title():
    t = _cg(title="Personal notes")
    r = prep.ensure_chatgpt_bridge_seed(t)
    assert r["ok"] is False
    assert r["reason"] == "refuse_non_bridge_title"


def test_seed_skips_when_send_present(monkeypatch):
    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def _page_state(self):
            return {"body": f"x\n[[BRIDGE:SEND]]\n", "streaming": False, "composerDraft": ""}

        def paste_and_send(self, _t):
            raise AssertionError("must not send")

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is True
    assert r["already"] is True


def test_seed_refuses_draft(monkeypatch):
    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def _page_state(self):
            return {"body": "hi", "streaming": False, "composerDraft": "user typing"}

        def paste_and_send(self, _t):
            raise AssertionError("must not send")

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is False
    assert r["reason"] == "composer_draft"


def test_diagnose_sets_preset(monkeypatch):
    monkeypatch.setattr(
        prep,
        "probe_cdp",
        lambda port: {"cdp_ok": True, "listening": True, "port": port},
    )
    monkeypatch.setattr(prep, "list_chatgpt_chats", lambda _p=9222: [_cg()])
    monkeypatch.setattr(prep, "list_cursor_workbenches", lambda _p=9226: [])
    monkeypatch.setattr(
        prep,
        "diagnose_cursor",
        lambda _p=9226: {"state": "ready"},
    )

    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def is_generating(self):
            return False

        def _page_state(self):
            return {
                "body": "ChatGPT сказал:\ntest ping 1\n[[BRIDGE:SEND]]",
                "streaming": False,
                "composerDraft": "",
            }

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    # no workbench → blocker
    rep = prep.diagnose_pin_prep()
    assert rep.preset["max_relays"] == 2
    assert rep.preset["mode"] == "live"
    assert rep.chatgpt and rep.chatgpt.get("has_send") is True
