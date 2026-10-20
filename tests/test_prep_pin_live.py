"""Offline tests for pin-live prep (no real CDP clicks/sends)."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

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

        def read_composer_draft(self):
            return ""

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

        def read_composer_draft(self):
            return ""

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
            return {"found": True, "already": self.n > 1, "busyStop": False}

        def is_generating(self):
            return False

        def read_composer_draft(self):
            return ""

    monkeypatch.setattr(prep.time, "sleep", lambda _s: None)
    r = prep.select_cursor_agent_safe(FakeAd())  # type: ignore[arg-type]
    assert r["ok"] is True
    assert r.get("clicked") is True


def _run_find_js(nodes: list[dict]) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to execute agent-find JS")
    js = prep._FIND_AGENT_JS_TMPL.format(want=json.dumps("Bridge test protocol"))
    harness = r"""
const nodes = %s;
function el(o) {
  return {
    innerText: o.text || '',
    className: o.cls || '',
    getAttribute: (n) => {
      if (n === 'aria-label') return o.aria == null ? null : o.aria;
      if (n === 'aria-selected') return o.ariaSelected == null ? null : o.ariaSelected;
      if (n === 'aria-current') return o.ariaCurrent == null ? null : o.ariaCurrent;
      if (n === 'data-state') return o.dataState == null ? null : o.dataState;
      return null;
    },
  };
}
const rows = nodes.map(el);
global.document = {
  querySelectorAll: (sel) => (sel === 'button' ? [] : rows),
};
console.log(JSON.stringify(%s));
""" % (json.dumps(nodes), js)
    result = subprocess.run(
        [node, "-e", harness],
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


def test_find_agent_treats_aria_current_page_as_selected():
    """Sidebar row is current via aria-current, not aria-selected (live Cursor DOM)."""
    found = _run_find_js(
        [
            {
                "text": "Bridge test protocol\n10h",
                "ariaCurrent": "page",
            },
            {
                "text": "Other agent",
                "ariaSelected": "true",
            },
        ]
    )
    assert found["found"] is True
    assert found["already"] is True
    assert found["text"] == "Bridge test protocol"


def test_find_agent_not_selected_without_current_flag():
    found = _run_find_js(
        [
            {"text": "Bridge test protocol", "cls": "ui-sidebar-menu-button-trigger"},
            {"text": "Personal chat", "ariaCurrent": "page"},
        ]
    )
    assert found["found"] is True
    assert found["already"] is False


def test_seed_refuses_non_bridge_title():
    t = _cg(title="Personal notes")
    r = prep.ensure_chatgpt_bridge_seed(t)
    assert r["ok"] is False
    assert r["reason"] == "refuse_non_bridge_title"


def _body_turns(*turns: tuple[str, str]) -> str:
    chunks = []
    for role, text in turns:
        label = "Вы сказали:" if role == "user" else "ChatGPT сказал:"
        chunks.append(f"{label}\n{text}")
    return "\n".join(chunks) + "\n"


def _fake_cg(monkeypatch, body: str):
    sent: list[str] = []

    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, target, *_a, **_k):
            self.pin_url = target.url

        def _page_state(self):
            return {"body": body, "hasComposer": True, "streaming": False, "composerDraft": ""}

        def paste_and_send(self, text):
            sent.append(text)

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    return sent


def test_seed_skips_when_last_assistant_has_send(monkeypatch):
    body = _body_turns(("assistant", f"test ping 1\n[[BRIDGE:SEND]]"))
    sent = _fake_cg(monkeypatch, body)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is True
    assert r["already"] is True
    assert r["sent"] is False
    assert r["pin"] == "abc-123"
    assert sent == []


def test_seed_refuses_when_only_older_turn_has_send(monkeypatch):
    body = _body_turns(
        ("assistant", "old ping\n[[BRIDGE:SEND]]"),
        ("user", "later"),
        ("assistant", "new reply without marker"),
    )
    sent = _fake_cg(monkeypatch, body)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is False
    assert r["already"] is False
    assert r["sent"] is False
    assert r["reason"] == "last_assistant_unmarked"
    assert r["pin"] == "abc-123"
    assert sent == []


def test_seed_refuses_new_reply_without_marker(monkeypatch):
    body = _body_turns(("assistant", "hello without marker"))
    sent = _fake_cg(monkeypatch, body)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is False
    assert r["reason"] == "last_assistant_unmarked"
    assert r["sent"] is False
    assert sent == []


def test_seed_refuses_draft(monkeypatch):
    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def _page_state(self):
            return {"body": "hi", "hasComposer": True, "streaming": False, "composerDraft": "user typing"}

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
                "hasComposer": True,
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
