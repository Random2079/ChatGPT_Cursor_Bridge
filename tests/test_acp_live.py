"""One-shot ACP text test against a mock. No Cursor CLI and no model call."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from bridge.send_journal import SendJournal, set_journal_path
from cli_dispatcher.acp_cursor import AcpCursorClient, AcpError
from cli_dispatcher.acp_live import AcpLiveTest, live_prompt
from cli_dispatcher.desktop_service import DesktopApi, DesktopService

MOCK = Path(__file__).resolve().parent / "acp_mock_server.py"


class Scripted:
    def __init__(self, result=None, error="", block=False, hold_start=None):
        self.result = result or {}
        self.error = error
        self.block = block
        self.hold_start = hold_start
        self.prompts = []
        self.sessions = 0
        self.closed = 0

    def start(self):
        if self.hold_start is not None:
            self.hold_start.set()
            while not getattr(self, "release", None) or not self.release.is_set():
                time.sleep(0.02)

    def new_session(self):
        self.sessions += 1
        return "sess-test"

    def load_session(self, *_args):
        raise AssertionError("session/load запрещён в одноразовом тесте")

    def prompt(self, text, timeout=30, should_stop=None):
        self.prompts.append(text)
        if self.block:
            while not (should_stop and should_stop()):
                time.sleep(0.02)
            raise AcpError("Остановлено")
        if self.error:
            raise AcpError(self.error)
        return self.result

    def cancel_session(self):
        return None

    def close(self):
        self.closed += 1


def journal_for(tmp_path):
    return SendJournal(tmp_path / "journal.sqlite3")


def rows(journal):
    return journal._ensure_open().execute(
        "SELECT operation_id, phase, result, send_payload FROM send_operations"
    ).fetchall()


def live_with(tmp_path, client):
    return AcpLiveTest(tmp_path / "acp", journal_for(tmp_path), lambda _directory: client)


def test_prepare_does_not_start_or_journal(tmp_path, monkeypatch):
    monkeypatch.setattr("cli_dispatcher.acp_live.hidden_agent_acp_command", lambda: (_ for _ in ()).throw(AssertionError("real cli")))
    client = Scripted()
    live = live_with(tmp_path, client)
    view = live.prepare()
    assert view["state"] == "prepared"
    assert view["preview"]["text"] == live_prompt(view["preview"]["operation_id"])
    assert "Не выполняй команды" in view["preview"]["text"]
    assert client.prompts == [] and client.sessions == 0
    assert rows(live.journal) == []
    with pytest.raises(ValueError, match="Подготовка уже есть"):
        live.prepare()


def test_consent_must_match_the_new_operation(tmp_path):
    client = Scripted()
    live = live_with(tmp_path, client)
    operation_id = live.prepare()["preview"]["operation_id"]
    with pytest.raises(ValueError, match="разрешение"):
        live.start(operation_id, False)
    with pytest.raises(ValueError, match="разрешение"):
        live.start("b" * 32, True)
    assert live.thread is None and client.prompts == [] and rows(live.journal) == []


def test_mock_reply_is_bound_to_one_operation_and_cannot_repeat(tmp_path, monkeypatch):
    monkeypatch.setattr("cli_dispatcher.acp_live.hidden_agent_acp_command", lambda: (_ for _ in ()).throw(AssertionError("real cli")))
    state = tmp_path / "mock.json"
    command = [sys.executable, "-u", str(MOCK), str(state)]

    def factory(directory):
        return AcpCursorClient(command, directory / "workspace", session_path=directory / "session.json")

    live = AcpLiveTest(tmp_path / "acp", journal_for(tmp_path), factory)
    operation_id = live.prepare()["preview"]["operation_id"]
    assert live.start(operation_id, True)["state"] == "sending"
    live.thread.join(8)
    view = live.view()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert view["state"] == "complete" and view["matched"] is True
    assert view["protocol_bound"] is True and view["text_bound"] is True
    assert view["stop_reason"] == "end_turn"
    assert [item["decision"] for item in view["permissions"]] == ["reject-once", "cancelled"]
    assert view["operation_id"] == operation_id
    assert view["answer"] == "Ответ: " + live_prompt(operation_id)
    assert saved["log"].count("session/prompt") == 1
    assert "session/load" not in saved["log"]
    assert "allow-once" not in state.read_text(encoding="utf-8")
    assert "allow-always" not in state.read_text(encoding="utf-8")
    recorded = rows(live.journal)
    assert recorded[0]["operation_id"] == operation_id
    assert recorded[0]["phase"] == "resolved" and recorded[0]["result"] == "ok"
    assert recorded[0]["send_payload"] == live_prompt(operation_id)
    with pytest.raises(ValueError, match="уже запускался"):
        live.prepare()
    with pytest.raises(ValueError, match="разрешение"):
        live.start(operation_id, True)
    assert saved["log"].count("session/prompt") == 1


def test_error_and_unmatched_reply_stay_uncertain_without_retry(tmp_path):
    failing = Scripted(error="mock failure")
    live = live_with(tmp_path, failing)
    operation_id = live.prepare()["preview"]["operation_id"]
    live.start(operation_id, True)
    live.thread.join(3)
    assert live.view()["state"] == "uncertain"
    assert len(failing.prompts) == 1 and rows(live.journal)[0]["result"] == "uncertain"
    with pytest.raises(ValueError):
        live.start(operation_id, True)
    with pytest.raises(ValueError):
        live.prepare()
    assert len(failing.prompts) == 1

    mismatched = Scripted(result={"text": "без идентификатора", "stopReason": "end_turn", "permissions": []})
    second = live_with(tmp_path / "second", mismatched)
    second_id = second.prepare()["preview"]["operation_id"]
    second.start(second_id, True)
    second.thread.join(3)
    assert second.view()["state"] == "uncertain" and second.view()["matched"] is False
    assert len(mismatched.prompts) == 1

    allowed = Scripted(result={
        "text": "Operation: " + "c" * 32,
        "stopReason": "end_turn",
        "permissions": [{"method": "session/request_permission", "decision": "allow-once"}],
        "actions": [],
        "session_id": "sess-1",
        "expected_session_id": "sess-1",
        "prompt_request_id": 4,
        "completed_request_id": 4,
        "bound": True,
    })
    third = AcpLiveTest(tmp_path / "third", journal_for(tmp_path / "third"), lambda _directory: allowed)
    third_id = third.prepare()["preview"]["operation_id"]
    allowed.result["text"] = "Operation: " + third_id
    third.start(third_id, True)
    third.thread.join(3)
    assert third.view()["state"] == "uncertain" and len(allowed.prompts) == 1


def test_stop_before_prompt_and_during_prompt_do_not_send_again(tmp_path):
    entered = threading.Event()
    client = Scripted(hold_start=entered)
    client.release = threading.Event()
    live = live_with(tmp_path, client)
    operation_id = live.prepare()["preview"]["operation_id"]
    live.start(operation_id, True)
    assert entered.wait(2)
    live.stop(operation_id)
    client.release.set()
    live.thread.join(3)
    assert live.view()["state"] == "uncertain"
    assert client.prompts == [] and client.sessions == 0
    assert rows(live.journal)[0]["result"] == "uncertain"

    blocked = Scripted(block=True)
    running = live_with(tmp_path / "running", blocked)
    running_id = running.prepare()["preview"]["operation_id"]
    running.start(running_id, True)
    for _ in range(50):
        if blocked.prompts:
            break
        time.sleep(0.02)
    running.stop(running_id)
    running.thread.join(3)
    assert running.view()["state"] == "uncertain" and len(blocked.prompts) == 1
    with pytest.raises(ValueError):
        running.prepare()


def test_cancelled_preview_can_be_replaced_but_a_crash_cannot(tmp_path):
    client = Scripted()
    live = live_with(tmp_path, client)
    first = live.prepare()["preview"]["operation_id"]
    assert live.stop(first)["state"] == "idle"
    second = live.prepare()["preview"]["operation_id"]
    assert second != first and client.prompts == []
    data = json.loads(live.path.read_text(encoding="utf-8"))
    data.update(state="sending", preview=None, attempts=[{
        "operation_id": second, "sent": True, "sha256": data["preview"]["sha256"],
        "text": data["preview"]["text"], "matched": False, "answer": "",
    }])
    live.path.write_text(json.dumps(data), encoding="utf-8")
    restored = AcpLiveTest(live.directory, live.journal, lambda _directory: client)
    assert restored.view()["state"] == "uncertain"
    with pytest.raises(ValueError, match="уже запускался"):
        restored.prepare()
    assert client.prompts == []


def test_service_preview_is_wired_and_live_cli_is_not_called(tmp_path, monkeypatch):
    monkeypatch.setattr("cli_dispatcher.acp_live.hidden_agent_acp_command", lambda: (_ for _ in ()).throw(AssertionError("real cli")))
    set_journal_path(tmp_path / "service-journal.sqlite3")
    service = DesktopService(tmp_path / "state", [], lambda *_: pytest.fail("no provider"), "",
                             is_fixture=False, chrome_session_id="chatgpt-pin")
    api = DesktopApi(service)
    state = tmp_path / "mock.json"
    command = [sys.executable, "-u", str(MOCK), str(state)]

    def factory(directory):
        return AcpCursorClient(command, directory / "workspace", session_path=directory / "session.json")

    service._acp_client_factory = factory
    try:
        # RELEASE.2: ACP is the only remaining transport (d15250c removed the CDP
        # route), so there is no pre-condition refusal to assert here. The real CLI
        # must still stay untouched: hidden_agent_acp_command is patched to raise.
        chosen = api.set_auto_transfer_cursor_transport("acp")
        assert chosen["ok"] and chosen["data"]["cursor_transport"] == "acp"
        assert chosen["data"]["acp_live"]["state"] == "idle" and chosen["data"]["acp_live_armed"] is False
        prepared = api.prepare_acp_live_test()
        assert prepared["ok"], prepared
        preview = prepared["data"]["acp_live"]["preview"]
        assert preview["text"] == live_prompt(preview["operation_id"])
        denied = api.start_acp_live_test(preview["operation_id"], False)
        assert not denied["ok"] and "разрешение" in denied["error"]["message"]
        assert service.acp_live.thread is None
        blocked = api.start_auto_transfer_live("old-task", True, "gpt", "cursor")
        # RELEASE.2: wording changed when the CDP route was removed in d15250c.
        assert not blocked["ok"] and "удалён" in blocked["error"]["message"]
        started = api.start_acp_live_test(preview["operation_id"], True)
        assert started["ok"] and started["data"]["acp_live"]["state"] == "sending"
        service.acp_live.thread.join(8)
        for _ in range(50):
            if not service.busy:
                break
            time.sleep(0.05)
        finished = api.get_auto_transfer_live_state()["data"]["acp_live"]
        assert finished["state"] == "complete" and finished["matched"] is True
        assert finished["protocol_bound"] is True and finished["stop_reason"] == "end_turn"
        assert finished["operation_id"] == preview["operation_id"]
        assert json.loads(state.read_text(encoding="utf-8"))["log"].count("session/prompt") == 1
        again = api.prepare_acp_live_test()
        assert not again["ok"]
    finally:
        if service.acp_live and service.acp_live.thread:
            service.acp_live.cancel.set()
            service.acp_live.thread.join(3)
        for _ in range(50):
            if not service.busy:
                break
            time.sleep(0.05)
        service.close()
        set_journal_path(None)


def protocol_result(text, **extra):
    result = {
        "text": text,
        "stopReason": "end_turn",
        "permissions": [],
        "actions": [],
        "session_id": "sess-protocol",
        "expected_session_id": "sess-protocol",
        "prompt_request_id": 11,
        "completed_request_id": 11,
        "bound": True,
    }
    result.update(extra)
    return result


def test_protocol_binding_accepts_a_distorted_text_id_and_rejects_an_unbound_reply(tmp_path):
    operation_text = "8b81058be15346e692ee69d2a6f170c7"
    distorted = Scripted(result=protocol_result(
        "Текстовый тест принят; Operation: 8b81058be15346eomegaee69d2a6f170c7"))
    live = live_with(tmp_path, distorted)
    operation_id = live.prepare()["preview"]["operation_id"]
    distorted.result["text"] = distorted.result["text"].replace(operation_text, operation_id[:-3] + "omega")
    # The stored id must not be required in the prose once session/request match.
    assert operation_id not in distorted.result["text"]
    live.start(operation_id, True)
    live.thread.join(3)
    view = live.view()
    assert view["state"] == "complete" and view["matched"] is True
    assert view["protocol_bound"] is True and view["text_bound"] is False
    assert view["stop_reason"] == "end_turn" and view["permissions"] == []
    assert rows(live.journal)[0]["result"] == "ok"
    with pytest.raises(ValueError, match="уже запускался"):
        live.prepare()

    unbound = Scripted(result=protocol_result("Operation: placeholder", bound=False))
    second = live_with(tmp_path / "unbound", unbound)
    second_id = second.prepare()["preview"]["operation_id"]
    unbound.result["text"] = "Operation: " + second_id
    second.start(second_id, True)
    second.thread.join(3)
    assert second.view()["state"] == "uncertain" and second.view()["matched"] is False
    assert "session/request" in second.view()["error"]
    assert rows(second.journal)[0]["result"] == "uncertain"
    with pytest.raises(ValueError):
        second.prepare()


def test_delivered_uncertain_closes_only_with_owner_confirmation(tmp_path):
    client = Scripted(result={"text": "ответ без протокола", "stopReason": "end_turn", "permissions": []})
    live = live_with(tmp_path, client)
    operation_id = live.prepare()["preview"]["operation_id"]
    live.start(operation_id, True)
    live.thread.join(3)
    before = dict(rows(live.journal)[0])
    assert before["result"] == "uncertain"
    answer = live.view()["answer"]
    with pytest.raises(ValueError, match="подтверждение"):
        live.confirm_delivered_closure("nope", True)
    preview = live.prepare_delivered_closure()
    assert preview["operation_id"] == operation_id
    assert "запрос доставлен CLI, ответ не подтверждён протоколом" in preview["note"]
    assert preview["fingerprint"]
    assert dict(rows(live.journal)[0])["result"] == "uncertain"
    with pytest.raises(ValueError, match="подтверждение"):
        live.confirm_delivered_closure(preview["preview_id"], False)
    assert rows(live.journal)[0]["result"] == "uncertain"
    live.journal._ensure_open().execute(
        "UPDATE send_operations SET exception_text=? WHERE operation_id=?",
        ("changed", operation_id),
    )
    live.journal._ensure_open().commit()
    with pytest.raises(ValueError, match="изменился"):
        live.confirm_delivered_closure(preview["preview_id"], True)
    assert rows(live.journal)[0]["result"] == "uncertain"
    fresh = live.prepare_delivered_closure()
    closed = live.confirm_delivered_closure(fresh["preview_id"], True)
    saved = json.loads(live.path.read_text(encoding="utf-8"))
    record = rows(live.journal)[0]
    assert closed["state"] == "closed_unconfirmed"
    assert closed["closure_outcome"] == "abandoned" and closed["delivery"] == "delivered_unconfirmed"
    assert closed["matched"] is False and closed["answer"] == answer
    assert record["phase"] == "resolved" and record["result"] == "abandoned"
    note = live.journal.inspect_operations(operation_id)[0].manual_note
    assert note == fresh["note"] and "не подтверждён протоколом" in note
    assert saved["attempts"][-1]["answer"] == answer and saved["attempts"][-1]["sent"] is True
    with pytest.raises(ValueError, match="уже запускался"):
        live.prepare()
    with pytest.raises(ValueError, match="неподтвержд"):
        live.prepare_delivered_closure()
