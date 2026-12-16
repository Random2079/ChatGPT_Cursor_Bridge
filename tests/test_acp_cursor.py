"""ACP adapter against a local mock. No Cursor account and no model call."""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher.acp_cursor import (
    AcpCursorClient,
    AcpError,
    AcpSessionNotRestored,
    hidden_agent_acp_command,
)
from cli_dispatcher.desktop_service import DesktopApi, DesktopService

MOCK = Path(__file__).resolve().parent / "acp_mock_server.py"


def open_client(tmp_path):
    state = tmp_path / "mock.json"
    command = [sys.executable, "-u", str(MOCK), str(state)]
    client = AcpCursorClient(command, tmp_path / "work", session_path=tmp_path / "session.json")
    client.start()
    return client, state


def saved(path):
    deadline = time.monotonic() + 2
    while True:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def test_hidden_command_rejects_a_terminal_wrapper(monkeypatch):
    monkeypatch.setattr("cli_dispatcher.providers.cursor_cli.find_agent_cmd", lambda: ["cmd.exe", "/c", "agent.cmd"])
    with pytest.raises(AcpError, match="терминала"):
        hidden_agent_acp_command()
    monkeypatch.setattr("cli_dispatcher.providers.cursor_cli.find_agent_cmd", lambda: [r"C:\cursor-agent\node.exe", r"C:\cursor-agent\index.js"])
    assert hidden_agent_acp_command()[-1] == "acp"


@pytest.mark.parametrize("method", ["session/new", "session/load"])
def test_session_setup_allows_response_after_generic_rpc_deadline(tmp_path, monkeypatch, method):
    session = "saved-session"
    client = AcpCursorClient(["agent"], tmp_path)
    client.load_supported = True

    def request(name, params, timeout=10):
        assert name == method
        if timeout <= 17:
            raise AcpError("mock response would arrive after the deadline")
        return {"sessionId": session}

    monkeypatch.setattr(client, "request", request)
    if method == "session/new":
        assert client.new_session() == session
    else:
        assert client.load_session(session, development=True)["sessionId"] == session


def test_stderr_diagnostics_are_bounded_and_do_not_export_raw_text(tmp_path):
    program = ("import sys;sys.stdin.readline();"
               "sys.stderr.write('EACCES token=secret-test-value C:/private/account\\n' * 40 +"
               "'unknown private@example.test\\n');sys.stderr.flush()")
    client = AcpCursorClient([sys.executable, "-u", "-c", program], tmp_path)
    with pytest.raises(AcpError):
        client.start()
    client.proc.wait(timeout=2)
    client.close()
    diagnostics = client.process_exit["stderr"]
    assert diagnostics["categories"] == {"filesystem": 40, "unclassified": 1}
    assert diagnostics["records"] == 41
    assert not client.process_exit["termination_requested_by_bridge"]
    assert "secret-test-value" not in repr(client.process_exit)
    assert "private" not in repr(client.process_exit)


@pytest.mark.parametrize("replay", [False, True])
def test_load_timeout_preserves_protocol_progress_without_history(tmp_path, monkeypatch, replay):
    child = """
import json, sys
for line in sys.stdin:
    call = json.loads(line)
    if call['method'] == 'session/load':
        if sys.argv[1] == 'True':
            for session in ('unrelated', call['params']['sessionId']):
                print(json.dumps({'method': 'session/update', 'params': {
                    'sessionId': session, 'update': {'sessionUpdate': 'user_message_chunk',
                                                     'content': {'text': 'private history fixture'}},
                }}), flush=True)
    else:
        print(json.dumps({'id': call['id'], 'result': {
            'agentCapabilities': {'loadSession': True},
        }}), flush=True)
"""
    monkeypatch.setattr("cli_dispatcher.acp_cursor.ACP_SESSION_SETUP_TIMEOUT_S", 1)
    client = AcpCursorClient([sys.executable, "-u", "-c", child, str(replay)], tmp_path)
    try:
        client.start()
        with pytest.raises(AcpSessionNotRestored, match="ACP не ответил: session/load"):
            client.load_session("private-session-id", development=True)
        assert client.proc.poll() is None
    finally:
        client.close()

    setup = client.process_exit["last_setup_rpc"]
    assert setup["outcome"] == "timeout"
    stdout = setup["stdout"]
    assert stdout["frames"] == (2 if replay else 0)
    assert stdout["history_updates"] == int(replay)
    assert stdout["server_requests"] == 0
    if replay:
        assert 0 <= stdout["first_history_ms"] <= stdout["last_history_ms"] <= setup["elapsed_ms"]
    else:
        assert "first_history_ms" not in stdout
        assert "last_history_ms" not in stdout
    assert "private" not in repr(client.process_exit)
    assert client.partial_text() == ""


def test_mock_round_trip_rejects_tools_and_file_edits(tmp_path):
    client, state = open_client(tmp_path)
    try:
        assert client.creationflags == getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0)
        assert Path(client.proc.args[0]).name.lower().startswith("python")
        session_id = client.new_session()
        result = client.prompt("hello", timeout=0)
        assert result["text"] == "Ответ: hello"
        assert result["stopReason"] == "end_turn"
        assert result["resume_verified"] is False
        assert result["bound"] is True
        assert result["session_id"] == session_id == result["expected_session_id"]
        assert result["prompt_request_id"] == result["completed_request_id"]
        assert result["actions"] == []
        decisions = [item["decision"] for item in result["permissions"]]
        assert decisions == ["reject-once", "cancelled"]
        raw = state.read_text(encoding="utf-8")
        assert "allow-once" not in raw and "allow-always" not in raw
        assert saved(client.session_path)["session_id"] == session_id
        assert saved(client.session_path)["resume_verified"] is False
    finally:
        client.close()


def test_mock_error_is_not_retried(tmp_path):
    client, state = open_client(tmp_path)
    try:
        client.new_session()
        with pytest.raises(AcpError, match="mock failure"):
            client.prompt("fail")
        assert saved(state)["log"].count("session/prompt") == 1
    finally:
        client.close()


@pytest.mark.parametrize("timeout", [0, 5])
def test_cancel_stops_a_blocked_prompt(tmp_path, timeout):
    client, state = open_client(tmp_path)
    try:
        client.new_session()
        deadline = time.monotonic() + 2
        with pytest.raises(AcpError, match="Остановлено"):
            client.prompt("block", should_stop=lambda: bool(client.permission_decisions)
                          or time.monotonic() >= deadline, timeout=timeout)
        assert client.permission_decisions
        log = saved(state)["log"]
        assert "session/cancel" in log
        assert not any("allow-once" in item or "allow-always" in item for item in log)
    finally:
        client.close()


def test_unlimited_prompt_still_detects_process_exit(tmp_path):
    client, _ = open_client(tmp_path)
    try:
        client.new_session()
        with pytest.raises(AcpError, match="процесс закрыт"):
            client.prompt("crash", timeout=0)
    finally:
        client.close()


def test_reload_uses_saved_id_but_is_not_a_proven_resume(tmp_path):
    first, state = open_client(tmp_path)
    try:
        session_id = first.new_session()
        assert first.prompt("one")["text"] == "Ответ: one"
    finally:
        first.close()
    second = AcpCursorClient(
        [sys.executable, "-u", str(MOCK), str(state)],
        tmp_path / "work",
        session_path=tmp_path / "session.json",
    )
    try:
        second.start()
        second.load_session(session_id)
        result = second.prompt("two")
        assert result["session_id"] == session_id
        assert result["text"] == "Ответ: two"
        assert result["resume_verified"] is False
        assert second.loaded_session_id == session_id
    finally:
        second.close()


def test_lost_session_does_not_create_a_replacement(tmp_path):
    client, state = open_client(tmp_path)
    try:
        with pytest.raises(AcpSessionNotRestored):
            client.load_session("missing")
        assert client.session_id is None
        assert "session/new" not in saved(state)["log"]
    finally:
        client.close()


def test_transport_choice_does_not_arm_live_send(tmp_path):
    service = DesktopService(tmp_path / "state", [], lambda *_: pytest.fail("no provider"), "",
                             is_fixture=False, chrome_session_id="chatgpt-pin")
    api = DesktopApi(service)
    try:
        chosen = api.set_auto_transfer_cursor_transport("acp")["data"]
        assert chosen["cursor_transport"] == "acp" and chosen["acp_live_armed"] is False
        assert chosen["acp_resume_verified"] is False and chosen["live_available"] is False
        # RELEASE.2: the legacy CDP live route was removed in d15250c and ACP is the
        # only transport, so this call refuses with the explicit "route removed"
        # message instead of the old "не вооружена" wording.
        failed = api.start_auto_transfer_live("op", True, "gpt", "cursor")
        assert not failed["ok"] and "удалён" in failed["error"]["message"]
        assert service.auto_transfer_live is None  # ACP never constructs a CDP reader.
        lane = SimpleNamespace(engine=SimpleNamespace(data={"state": "uncertain"}),close=lambda:None)
        service.auto_transfer_live = lane
        assert not api.set_auto_transfer_cursor_transport("cdp")["ok"]
        lane.engine = None
    finally:
        service.close()
