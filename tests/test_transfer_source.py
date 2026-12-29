"""Extension source selection and shared delivery ids. No Chrome and no live send."""
import json
from pathlib import Path

import pytest

@pytest.fixture(autouse=True)
def disarmed():
    from cli_dispatcher.automatic_send_auth import reset_process_state
    reset_process_state()
    yield
    reset_process_state()


from cli_dispatcher.delivery_dedupe import remember, seen
from cli_dispatcher.transfer_source import extension_poll, inbox_view, read_source, write_source
from experiments.chrome_handoff.native_store import NativeStore

PIN = "0000c003-0000-4000-8000-00000000c003"


def test_missing_choice_is_the_extension(tmp_path):
    assert read_source(tmp_path / "missing.json") == "extension"


def test_choice_is_only_the_extension(tmp_path):
    path = tmp_path / "transfer_source.json"
    assert write_source(path, "extension") == "extension"
    assert read_source(path) == "extension"
    with pytest.raises(ValueError):
        write_source(path, "project")
    assert json.loads(path.read_text(encoding="utf-8"))["source"] == "extension"


def test_shared_ledger_blocks_the_second_source_and_is_not_the_floor(tmp_path):
    ledger = tmp_path / "delivery_seen.json"
    floor = tmp_path / "network_floor.json"
    assert remember(ledger, PIN, "response-a") is True
    assert remember(ledger, PIN, "response-a") is False
    assert seen(ledger, PIN, "response-a") is True
    assert seen(ledger, PIN, "response-b") is False
    assert not floor.exists()


def test_extension_poll_does_not_require_anchor_floor_or_send(tmp_path):
    config = tmp_path / "config.json"
    inbox = tmp_path / "inbox.sqlite3"
    config.write_text(json.dumps(dict(pin=PIN, inbox=str(inbox))), encoding="utf-8")
    assert inbox_view(config)["installed"] is True
    assert inbox_view(config)["recording"] is False
    store = NativeStore(inbox, PIN)
    store.receive(dict(kind="hello", chat_id=PIN, document_id="doc-a"))
    view = inbox_view(config)
    poll = extension_poll(view)
    assert view["recording"] is True and view["pin_match"] is True
    assert poll["observing"] is False
    assert poll["baseline_required"] is False
    assert poll["ordering_status"] == "extension"
    assert poll["live_available"] is False
    assert poll["source_ready"] is True
    assert not (tmp_path / "network_floor.json").exists()


def test_extension_gate_ignores_a_missing_floor_and_uses_the_shared_ledger(tmp_path):
    from experiments.chrome_handoff.bridge_gate import dispatch_once
    from cli_dispatcher.automatic_send_auth import arm_once
    from tests.test_extension_handoff_mvp import inbox, pair

    store, event = inbox(tmp_path)
    event_id = store.receive(event)["event_id"]
    chosen = pair()
    chosen.delivery_ledger = tmp_path / "delivery_seen.json"

    class Cursor:
        def verify(self):
            return False

        def deliver_auto(self, *_args, **_kwargs):
            raise AssertionError("no delivery")

    arm_once()
    assert dispatch_once(
        store, event_id, Cursor(), journal=chosen.journal, ledger=chosen.delivery_ledger,
        owner_live_go=True, approved_event_id=event_id,
    ) == "cursor_unverified"
    import json
    with store.connect() as db:
        row = db.execute("SELECT state,result FROM events WHERE id=?", (event_id,)).fetchone()
    assert row["state"] == "captured" and json.loads(row["result"])["dispatch_reason"] == "cursor_unverified"
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(dict(pin=PIN, inbox=str(store.path))), encoding="utf-8")
    assert inbox_view(cfg)["last_issue"]["reason"] == "cursor_unverified"
    assert seen(chosen.delivery_ledger, PIN, event["response_id"]) is False
    assert remember(chosen.delivery_ledger, PIN, event["response_id"]) is True
    arm_once()
    assert dispatch_once(
        store, event_id, Cursor(), journal=chosen.journal, ledger=chosen.delivery_ledger,
        owner_live_go=True, approved_event_id=event_id,
    ) == "already_seen_by_other_source"


def test_command_from_before_a_chat_switch_is_not_delivered_to_the_new_chat(tmp_path):
    import time
    from cli_dispatcher.automatic_send_auth import arm_on
    from experiments.chrome_handoff.bridge_gate import dispatch_once
    from tests.test_extension_handoff_mvp import inbox, pair

    store, event = inbox(tmp_path)
    event_id = store.receive(event)["event_id"]
    sent = []

    class Cursor:
        bound_at_ms = 0

        def verify(self):
            return True

        def deliver_auto(self, text, permit=None, trace_id=""):
            sent.append(text)
            self.last_result = "sent"

    cursor = Cursor()
    chosen = pair()
    arm_on()
    cursor.bound_at_ms = int(time.time() * 1000) + 5000
    assert dispatch_once(
        store, event_id, cursor, journal=chosen.journal, ledger=chosen.delivery_ledger,
        owner_live_go=True, approved_event_id=event_id,
    ) == "cursor_retargeted"
    assert sent == []
    with store.connect() as db:
        state = db.execute("SELECT state FROM events WHERE id=?", (event_id,)).fetchone()["state"]
    assert state == "captured"
    cursor.bound_at_ms = 1
    assert dispatch_once(
        store, event_id, cursor, journal=chosen.journal, ledger=chosen.delivery_ledger,
        owner_live_go=True, approved_event_id=event_id,
    ) == "sent"
    assert sent == ["Only offline test"]


def test_saved_label_does_not_open_service_chrome(tmp_path):
    from cli_dispatcher.auto_transfer_chats import AutoChatCatalog

    catalog = AutoChatCatalog(tmp_path / "chats.json")
    assert catalog.remember("https://chatgpt.com/c/" + PIN, "M") == PIN
    view = catalog.view()
    assert view["chrome_available"] is False and view["gpt"][0]["pin"] == PIN
    with pytest.raises(ValueError, match="расширением"):
        catalog.refresh()
    with pytest.raises(ValueError, match="расширением"):
        catalog.open_gpt("gpt:" + PIN)


def test_disarmed_poll_does_not_open_the_inbox_or_cursor(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService

    service = DesktopService(tmp_path / "state", [], lambda *_args: pytest.fail("provider"), "", is_fixture=True)
    monkeypatch.setattr(service, "_extension_config", lambda: tmp_path / "missing.json")
    monkeypatch.setattr(service, "_automatic", lambda: pytest.fail("cursor"))
    state = service.get_auto_transfer_live_state()
    assert state["transfer_source"] == "extension"
    assert state["dispatch"] == "disarmed"
    assert state["live_available"] is False


def test_project_task_blocks_extension_dispatch(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService

    service = DesktopService(tmp_path / "state", [], lambda *_args: pytest.fail("provider"), "", is_fixture=True)
    monkeypatch.setattr(service, "_extension_config", lambda: tmp_path / "missing.json")
    monkeypatch.setattr(service, "_dispatch_extension_inbox", lambda: pytest.fail("dispatch"))
    service.busy = True
    state = service.get_auto_transfer_live_state()
    assert state["project_busy"] is True and state["dispatch"] == "project_busy"


def test_one_armed_poll_delivers_once_and_the_next_poll_does_not(tmp_path, monkeypatch):
    from bridge.send_journal import set_journal_path
    from cli_dispatcher.automatic_send_auth import arm_once
    from cli_dispatcher.desktop_service import DesktopService
    from tests.test_extension_handoff_mvp import inbox

    store, event = inbox(tmp_path)
    store.receive(event)
    config = tmp_path / "config.json"
    config.write_text(json.dumps(dict(pin=PIN, inbox=str(store.path))), encoding="utf-8")
    service = DesktopService(tmp_path / "state", [], lambda *_args: pytest.fail("provider"), "", is_fixture=True)
    monkeypatch.setattr(service, "_extension_config", lambda: config)
    calls = []

    class Cursor:
        last_result = "sent"

        def verify(self):
            return True

        def deliver_auto(self, body, permit=None, trace_id=None):
            calls.append((body, trace_id))
            self.last_result = "sent"

    monkeypatch.setattr(service, "_automatic", lambda: Cursor())
    set_journal_path(tmp_path / "journal.sqlite3")
    try:
        arm_once()
        first = service.get_auto_transfer_live_state()
        assert calls == [("Only offline test", "response-a")]
        assert first["dispatch"] == "sent"
        second = service.get_auto_transfer_live_state()
        assert calls == [("Only offline test", "response-a")]
        assert second["dispatch"] == "disarmed"
    finally:
        set_journal_path(None)


def test_switch_on_delivers_each_fresh_command_until_it_is_turned_off(tmp_path, monkeypatch):
    import hashlib
    import json
    import time

    from bridge.send_journal import set_journal_path
    from cli_dispatcher.automatic_send_auth import reset_process_state, status
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from tests.test_extension_handoff_mvp import inbox

    store, event = inbox(tmp_path)
    store.receive(event)
    stale = dict(event, response_id="response-old", text="@cursor\nOld command")
    stale["sha256"] = hashlib.sha256(stale["text"].encode()).hexdigest()
    stale_id = store.receive(stale)["event_id"]
    with store.connect() as db:
        row = db.execute("SELECT envelope FROM events WHERE id=?", (stale_id,)).fetchone()
        envelope = json.loads(row["envelope"])
        envelope["native_received_at_ms"] = int(time.time() * 1000) - 20000
        db.execute("UPDATE events SET envelope=? WHERE id=?", (json.dumps(envelope), stale_id))
    config = tmp_path / "config.json"
    config.write_text(json.dumps(dict(pin=PIN, inbox=str(store.path))), encoding="utf-8")
    service = DesktopService(tmp_path / "state", [], lambda *_args: pytest.fail("provider"), "", is_fixture=True)
    monkeypatch.setattr(service, "_extension_config", lambda: config)
    # This fixture represents a verified destination regardless of the host's
    # installed or running Cursor builds.
    monkeypatch.setattr("bridge.cdp.launch.diagnose_cursor", lambda _port: {"state": "ready"})
    calls = []

    class Cursor:
        pin = ""
        _busy = False
        checked = True
        last_result = "sent"

        def verify(self):
            return True

        def view(self):
            return {"automatic_send": status()}

        def deliver_auto(self, body, permit=None, trace_id=None):
            calls.append((body, trace_id))
            self.last_result = "sent"

    monkeypatch.setattr(service, "_automatic", lambda: Cursor())
    set_journal_path(tmp_path / "journal.sqlite3")
    try:
        armed = DesktopApi(service).arm_automatic_send()
        assert armed["ok"], armed.get("error")
        assert armed["data"]["automatic_send"]["mode"] == "on"
        first = service.get_auto_transfer_live_state()
        assert calls == [("Only offline test", "response-a")]
        assert first["dispatch"] == "pin_content_or_age_unproven"
        assert status()["mode"] == "on"
        now = int(time.time() * 1000)
        fresh = dict(
            event, response_id="response-b", text="@cursor\nSecond command",
            completed_at_ms=now - 600, detected_at_ms=now - 100,
        )
        fresh["sha256"] = hashlib.sha256(fresh["text"].encode()).hexdigest()
        store.receive(fresh)
        second = service.get_auto_transfer_live_state()
        assert calls == [("Only offline test", "response-a"), ("Second command", "response-b")]
        assert second["dispatch"] == "sent" and status()["mode"] == "on"
        stopped = DesktopApi(service).stop_automatic_send()
        assert stopped["ok"], stopped.get("error")
        assert stopped["data"]["automatic_send"]["mode"] == "disarmed"
        third = service.get_auto_transfer_live_state()
        assert calls == [("Only offline test", "response-a"), ("Second command", "response-b")]
        assert third["dispatch"] == "disarmed"
        reset_process_state()
        assert status()["mode"] == "disarmed"
        assert service.get_auto_transfer_live_state()["dispatch"] == "disarmed"
    finally:
        set_journal_path(None)
