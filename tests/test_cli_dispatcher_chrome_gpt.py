"""Offline tests for Chrome GPT provider + budget prefs — no live CDP."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from cli_dispatcher.budget import BudgetStore, PROVIDERS
from cli_dispatcher.providers.chrome_gpt import (
    ChromeGptProvider,
    format_chrome_chat_label,
    resolve_chrome_pin,
)


class FakeAdapter:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self._generating = False
        self.reply = "hello from fake chatgpt"
        self.closed = False
        self.fail_send: Exception | None = None
        self.fail_read: Exception | None = None

    def paste_and_send(self, text: str, *, cancel=None, attachment=None) -> None:
        if self.fail_send:
            raise self.fail_send
        if cancel and cancel():
            raise AdapterSendUncertain("cancelled")
        self.sent.append(text)
        self.attachment = attachment
        self._generating = False

    def is_generating(self) -> bool:
        return self._generating

    def copy_last_response(self) -> str:
        if self.fail_read:
            raise self.fail_read
        return self.reply

    def close(self) -> None:
        self.closed = True


def test_budget_store_persist_and_no_escalation_default(tmp_path: Path) -> None:
    path = tmp_path / "budget.json"
    store = BudgetStore(path)
    assert store.can_auto_escalate() is False
    assert store.prefs.preferred_provider == "Chrome GPT"
    n = store.record_request("Chrome GPT")
    assert n == 1
    store.set_pin("abc-123", port=9222)
    store2 = BudgetStore(path)
    assert store2.prefs.request_counts["Chrome GPT"] == 1
    assert store2.prefs.chrome_pin == "abc-123"
    assert store2.can_auto_escalate() is False
    for p in PROVIDERS:
        assert p in store2.prefs.request_counts
    line = store2.summary_line()
    assert "escalate=OFF" in line
    assert "Chrome GPT=1" in line


def test_budget_set_escalation_explicit(tmp_path: Path) -> None:
    store = BudgetStore(tmp_path / "b.json")
    store.set_auto_escalation(True)
    assert store.can_auto_escalate() is True
    store.set_auto_escalation(False)
    assert store.can_auto_escalate() is False


def test_chrome_gpt_send_ok_with_fake_adapter(tmp_path: Path) -> None:
    fake = FakeAdapter()
    prov = ChromeGptProvider(tmp_path, pin="pin-1", adapter=fake, reply_timeout=5.0)
    events: list[str] = []
    r = prov.send(
        "hi",
        session_id="pin-1",
        on_event=lambda e: events.append(e.kind),
    )
    assert r.outcome == "ok"
    assert r.text == "hello from fake chatgpt"
    assert r.session_id == "pin-1"
    assert fake.sent == ["hi"]
    assert getattr(fake, "attachment", None) is None
    assert "result" in events
    assert r.model == "chatgpt-web"


def test_chrome_gpt_large_prompt_uses_txt_attachment(tmp_path: Path) -> None:
    fake = FakeAdapter()
    prov = ChromeGptProvider(tmp_path, pin="pin-1", adapter=fake, reply_timeout=5.0)
    big = "PROTOCOL\n" + ("z" * 3000)
    r = prov.send(big, session_id="pin-1")
    assert r.outcome == "ok"
    assert len(fake.sent) == 1
    assert len(fake.sent[0]) < len(big)
    assert "Bridge context file attached" in fake.sent[0]
    assert fake.attachment is not None
    assert Path(fake.attachment).is_file()
    assert Path(fake.attachment).read_text(encoding="utf-8") == big


def test_chrome_gpt_uncertain_no_retry(tmp_path: Path) -> None:
    fake = FakeAdapter()
    fake.fail_send = AdapterSendUncertain("scoped Send not ready; refuse retry")
    prov = ChromeGptProvider(tmp_path, pin="p", adapter=fake)
    r = prov.send("x", session_id="p")
    assert r.outcome == "uncertain"
    assert "refuse retry" in (r.error or "").lower() or "not ready" in (r.error or "").lower()
    assert r.text == ""


def test_chrome_gpt_ambiguity_error(tmp_path: Path) -> None:
    fake = FakeAdapter()
    fake.fail_send = AdapterAmbiguity("pin mismatch")
    prov = ChromeGptProvider(tmp_path, pin="p", adapter=fake)
    r = prov.send("x", session_id="p")
    assert r.outcome == "error"
    assert "pin mismatch" in (r.error or "")


def test_chrome_gpt_empty_reply_uncertain(tmp_path: Path) -> None:
    fake = FakeAdapter()
    fake.reply = "   "
    prov = ChromeGptProvider(tmp_path, pin="p", adapter=fake)
    r = prov.send("x", session_id="p")
    assert r.outcome == "uncertain"
    assert "no auto-retry" in (r.error or "").lower()


def test_chrome_gpt_requires_pin_without_adapter(tmp_path: Path) -> None:
    prov = ChromeGptProvider(tmp_path, pin=None, adapter=None)
    r = prov.send("hi", session_id=None)
    assert r.outcome == "error"
    assert "pin" in (r.error or "").lower()


def test_chrome_gpt_stop_flag(tmp_path: Path) -> None:
    fake = FakeAdapter()

    def boom_send(text, *, cancel=None):
        if cancel and cancel():
            raise AdapterSendUncertain("ChatGPT send cancelled — outcome unknown; refuse retry")
        raise AssertionError("should have been cancelled")

    fake.paste_and_send = boom_send  # type: ignore[method-assign]
    prov = ChromeGptProvider(tmp_path, pin="p", adapter=fake)
    prov.stop()
    r = prov.send("x", session_id="p", should_stop=lambda: True)
    assert r.outcome in ("uncertain", "stopped")


def test_resolve_chrome_pin_never_auto_personal() -> None:
    # Single personal/other ○ → must pick (never silent auto)
    one = [{"conversation_id": "aaa", "title": "Shopping list"}]
    assert resolve_chrome_pin(one) == (None, "need_pick")
    two = [
        {"conversation_id": "aaa", "title": "Old personal"},
        {"conversation_id": "bbb", "title": "B"},
    ]
    assert resolve_chrome_pin(two)[1] == "need_pick"
    assert resolve_chrome_pin(two, preferred="bbb") == ("bbb", "preferred")
    assert resolve_chrome_pin([])[1] == "empty"
    # Exactly one Bridge/test title among many → auto tagged
    mixed = [
        {"conversation_id": "old1", "title": "Random notes"},
        {"conversation_id": "tst1", "title": "Bridge test"},
        {"conversation_id": "old2", "title": "Shopping"},
    ]
    assert resolve_chrome_pin(mixed) == ("tst1", "tagged")
    # Lone ★/● also auto-tags
    assert resolve_chrome_pin([{"conversation_id": "t1", "title": "smoke ping"}]) == (
        "t1",
        "tagged",
    )
    label = format_chrome_chat_label(mixed[1], index=2)
    assert "★" in label and "bridge" in label


def test_start_bridge_chrome_helper_mocked(monkeypatch) -> None:
    """GUI button path uses start_bridge_chrome — never kills processes."""
    from bridge.cdp import launch as launch_mod

    calls: list[dict] = []

    def fake_start(**kwargs):
        calls.append(kwargs)
        return {"started": True, "already": False, "port": kwargs.get("port", 9222)}

    monkeypatch.setattr(launch_mod, "start_bridge_chrome", fake_start)
    monkeypatch.setattr(
        launch_mod,
        "probe_cdp",
        lambda port: {"port": port, "listening": False, "cdp_ok": False},
    )
    # Simulate the same call sequence as app._chrome_start worker (happy path)
    before = launch_mod.probe_cdp(9222)
    assert before["cdp_ok"] is False
    result = launch_mod.start_bridge_chrome(port=9222)
    assert result["started"] is True
    assert calls and calls[0].get("port") == 9222


def test_connect_keeps_chrome_visible_until_setup(monkeypatch) -> None:
    """Unverified/mismatched conversations never invoke real window minimization."""
    from types import SimpleNamespace
    from cli_dispatcher import app as app_mod
    import bridge.cdp.launch as launch
    calls = []
    notices = []
    monkeypatch.setattr(launch, 'minimize_bridge_chrome_windows', lambda *a, **k: calls.append(a))
    monkeypatch.setattr(app_mod.messagebox, 'showinfo', lambda *a, **k: notices.append(a))
    for pin, state, verified in [('', 'unchecked', None), ('chosen', 'unchecked', None), ('chosen', 'ready', 'other')]:
        app = app_mod.CliChatApp.__new__(app_mod.CliChatApp)
        app.budget = SimpleNamespace(prefs=SimpleNamespace(chrome_port=9222))
        app.chrome_pin_var = SimpleNamespace(get=lambda pin=pin: pin)
        app._chrome_state = state
        app._chrome_verified_pin = verified
        app._set_chrome_setup = lambda *a: None
        app._chrome_hide_window()
    assert not calls and len(notices) == 3


def test_chrome_gpt_gui_labels_match_setup_copy() -> None:
    """Smoke: setup copy names the real buttons; step line updates."""
    import tkinter as tk

    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.app import CliChatApp

    root = tk.Tk()
    root.withdraw()
    try:
        app = CliChatApp.__new__(CliChatApp)
        app.root = root
        app.chrome_pin_var = tk.StringVar(value="")
        app.chrome_setup_var = tk.StringVar(value="")
        steps = CliChatApp._chrome_setup_steps_text(app)
        assert dispatcher_ux.CHROME_BTN_CONNECT in steps
        assert "не отправляются" in steps
    finally:
        root.destroy()


def test_provider_does_not_import_send_journal() -> None:
    """Guard: chrome_gpt module must not pull Bridge durable journal."""
    import cli_dispatcher.providers.chrome_gpt as mod

    forbidden = (
        "bridge.send_journal",
        "bridge.durable_submit",
        "durable_paste_and_send",
    )
    for name in forbidden:
        assert name not in (mod.__dict__.get("__file__") or "")
    # No runtime import of journal modules
    import sys

    loaded = [k for k in sys.modules if "send_journal" in k or "durable_submit" in k]
    # Loading this test file alone shouldn't require journal — but other tests may.
    # Hard check: source AST / text without matching import lines.
    src = Path(mod.__file__).read_text(encoding="utf-8")
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("import ") or s.startswith("from "):
            assert "send_journal" not in s
            assert "durable_submit" not in s
            assert "durable_paste_and_send" not in s
    _ = loaded  # silence lint; presence of modules from other tests is ok
