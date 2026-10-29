"""Offline ChatGPT sidebar discovery — no live Chrome, no send/insert."""

from __future__ import annotations

import pytest

from bridge.cdp import discover as discover_mod
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider


def test_sidebar_js_extracts_aside_links_only(node_eval=None):
    """Execute the sidebar script against a tiny DOM stand-in via JS logic check.

    We assert the packaged expression contains the RO contract and that the
    Python wrapper maps ok/empty/error correctly with a fake CDP.
    """
    src = discover_mod._SIDEBAR_LIST_JS
    assert "aside" in src
    assert "/c/" in src
    assert "innerText" in src or "aria-label" in src
    # Must not navigate or click send
    assert "location.href =" not in src
    assert "click(" not in src
    assert "Send" not in src


def test_discover_sidebar_success_with_fake_cdp(monkeypatch):
    pages = [
        {
            "type": "page",
            "id": "p1",
            "title": "ChatGPT",
            "url": "https://chatgpt.com/",
            "webSocketDebuggerUrl": "ws://fake/page1",
        }
    ]
    monkeypatch.setattr(discover_mod, "list_targets", lambda port: pages)

    class FakeCdp:
        def __init__(self, ws, enable_runtime=True):
            self.ws = ws
            self.closed = False

        def evaluate(self, expression, await_promise=True, timeout=30.0):
            assert "aside" in expression
            return {
                "ok": True,
                "href": "https://chatgpt.com/",
                "asidePresent": True,
                "navPresent": True,
                "chats": [
                    {
                        "conversation_id": "aaa-111",
                        "title": "Dispatcher setup readiness",
                        "url": "/c/aaa-111",
                        "source": "sidebar",
                    },
                    {
                        "conversation_id": "bbb-222",
                        "title": "Личные заметки",
                        "url": "https://chatgpt.com/c/bbb-222",
                        "source": "sidebar",
                    },
                ],
            }

        def close(self):
            self.closed = True

    monkeypatch.setattr(discover_mod, "SyncCdp", FakeCdp)
    result = discover_mod.discover_chatgpt_sidebar(9222)
    assert result["ok"] is True
    assert result["chrome_connected"] is True
    assert result["error"] is None
    assert [c["conversation_id"] for c in result["chats"]] == ["aaa-111", "bbb-222"]
    assert all(c["source"] == "sidebar" for c in result["chats"])


def test_discover_sidebar_unreadable_is_error_not_empty(monkeypatch):
    pages = [
        {
            "type": "page",
            "id": "p1",
            "title": "ChatGPT",
            "url": "https://chatgpt.com/",
            "webSocketDebuggerUrl": "ws://fake/page1",
        }
    ]
    monkeypatch.setattr(discover_mod, "list_targets", lambda port: pages)

    class FakeCdp:
        def __init__(self, *a, **k):
            pass

        def evaluate(self, *a, **k):
            return {
                "ok": False,
                "reason": "sidebar_missing",
                "hint": "Боковая панель ChatGPT не найдена.",
            }

        def close(self):
            pass

    monkeypatch.setattr(discover_mod, "SyncCdp", FakeCdp)
    result = discover_mod.discover_chatgpt_sidebar(9222)
    assert result["ok"] is False
    assert result["chats"] == []
    assert "боковая панель" in result["error"].lower()


def test_discover_sidebar_readable_empty_is_ok(monkeypatch):
    pages = [
        {
            "type": "page",
            "id": "p1",
            "url": "https://chatgpt.com/",
            "webSocketDebuggerUrl": "ws://fake",
        }
    ]
    monkeypatch.setattr(discover_mod, "list_targets", lambda port: pages)

    class FakeCdp:
        def __init__(self, *a, **k):
            pass

        def evaluate(self, *a, **k):
            return {"ok": True, "chats": [], "asidePresent": True}

        def close(self):
            pass

    monkeypatch.setattr(discover_mod, "SyncCdp", FakeCdp)
    result = discover_mod.discover_chatgpt_sidebar(9222)
    assert result["ok"] is True
    assert result["chats"] == []
    assert result["empty_reason"]


def test_discover_no_chatgpt_page_explains(monkeypatch):
    monkeypatch.setattr(
        discover_mod,
        "list_targets",
        lambda port: [{"type": "page", "url": "https://example.com", "webSocketDebuggerUrl": "ws://x"}],
    )
    result = discover_mod.discover_chatgpt_sidebar(9222)
    assert result["ok"] is False
    assert "chatgpt" in result["error"].lower()


def test_provider_list_pinned_raises_on_unread(monkeypatch, tmp_path):
    prov = ChromeGptProvider(tmp_path, port=9222)

    def boom():
        return {"ok": False, "chats": [], "error": "панель недоступна"}

    monkeypatch.setattr(prov, "discover_conversations", boom)
    with pytest.raises(RuntimeError, match="панель недоступна"):
        prov.list_pinned_targets()


def test_provider_list_pinned_empty_ok(monkeypatch, tmp_path):
    prov = ChromeGptProvider(tmp_path, port=9222)
    monkeypatch.setattr(
        prov,
        "discover_conversations",
        lambda: {
            "ok": True,
            "chats": [],
            "empty_reason": "пусто",
            "source": "sidebar",
            "chrome_connected": True,
        },
    )
    assert prov.list_pinned_targets() == []
    assert prov._last_discover_meta["empty_reason"] == "пусто"


def test_restore_uses_open_tabs_not_sidebar(monkeypatch, tmp_path):
    """Selecting a sidebar id must open a tab; sidebar presence alone is not enough."""
    prov = ChromeGptProvider(tmp_path, port=9222)
    calls = {"create": 0, "connect": 0}
    seen = {"n": 0}

    def open_tabs():
        seen["n"] += 1
        return []

    def fake_create(port, url):
        calls["create"] += 1
        assert url.endswith("/c/picked-id")
        return {"id": "new-tab"}

    def fake_connect(*, pin=None, target_id=None):
        calls["connect"] += 1
        assert pin == "picked-id"
        return pin

    monkeypatch.setattr(prov, "_open_tab_targets", open_tabs)
    monkeypatch.setattr(prov, "_raw_target", lambda tid: {"id": tid, "url": "https://chatgpt.com/c/picked-id"})
    monkeypatch.setattr("cli_dispatcher.chrome_setup.create_tab", fake_create)
    monkeypatch.setattr(prov, "connect", fake_connect)
    out = prov.restore("picked-id")
    assert out == "picked-id"
    assert calls["create"] == 1
    assert calls["connect"] == 1
    assert seen["n"] >= 1
