import json
from pathlib import Path
import sqlite3

import pytest

from cli_dispatcher.cli_events import normalize_codex_event
from cli_dispatcher.context_lifecycle import (
    UsageObservations, acp_usage, build_handoff, read_inbox_states, read_return_states,
)


def test_codex_only_reports_structured_turn_measurement():
    usage = {"input_tokens": 30, "cached_input_tokens": 10, "output_tokens": 8, "secret": "secret"}
    event = normalize_codex_event({"type": "turn.completed", "usage": usage})
    assert event.context_usage == {"input_tokens": 30, "cached_input_tokens": 10, "output_tokens": 8}
    assert normalize_codex_event({"type": "turn.started", "usage": usage}).context_usage is None
    assert normalize_codex_event({"type": "turn.completed", "usage": {"input_tokens": True}}).context_usage is None


def test_acp_limits_and_process_scoped_observations():
    assert acp_usage({"sessionUpdate": "usage_update", "used": 10, "size": 20, "cost": "secret"}) == {"used": 10, "size": 20}
    for used, size in [(True, 20), (20, 10), (0, 0), (1, None)]:
        assert acp_usage({"sessionUpdate": "usage_update", "used": used, "size": size}) is None
    cache = UsageObservations()
    key = ("project", "codex", "agent", "session")
    cache.record(key, "task", 10, {"input_tokens": 30})
    cache.record(key, "task", 11, {"input_tokens": 90})
    assert cache.get(key)["values"] == {"input_tokens": 30}
    assert cache.get(key)["observed_at"] == 10
    assert cache.get(("other", *key[1:])) is None
    assert cache.get((*key[:-1], "new")) is None
    assert UsageObservations().get(key) is None
    cache.record(key, "next", 12, None)
    assert cache.get(key) is None
    cache.record(key, "task", 10, {"input_tokens": 30})
    assert cache.get(key) is None


def test_handoff_has_full_open_list_and_no_raw_fields():
    project_rows = [{"id": f"task-{i}", "state": "running", "goal": "SECRET"} for i in range(9)]
    result_rows = [{"task_id": "done-1", "status": "sent", "stored_at": 1, "has_result": True}]
    result = build_handoff(project_rows, {}, result_rows, {"task-8": "pending"},
                           {"done-1": "uncertain"}, incomplete=True)
    assert len(result["handoff"]) <= 2000 and "SECRET" not in repr(result)
    assert result["unfinished_ids"] == ["done-1"] + [f"task-{i}" for i in range(9)]
    assert "uncertain" in result["handoff"] and result["incomplete"]


def test_transport_snapshots_are_read_only_and_limit_ownership(tmp_path):
    queue = tmp_path / "queue.json"
    queue.write_text(json.dumps({"items": [
        {"project_id": "a", "task_id": "own", "alias": "Codex", "status": "sent", "text": "SECRET"},
        {"project_id": "b", "task_id": "other", "alias": "Codex", "status": "uncertain"},
    ]}))
    db = tmp_path / "inbox.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE events(state TEXT, result TEXT)")
        conn.executemany("INSERT INTO events VALUES(?, ?)", [
            ("pending", json.dumps({"route_task_id": "own", "project_id": "a", "raw": "SECRET"})),
            ("uncertain", json.dumps({"route_task_id": "other", "project_id": "b"})),
        ])
    before = (queue.read_bytes(), db.read_bytes())
    assert read_return_states(queue, {("a", "Codex", "")}, set()) == ({"own": "sent"}, True)
    assert read_inbox_states(db, {"own"}) == ({"own": "pending"}, True)
    assert before == (queue.read_bytes(), db.read_bytes())
    queue.write_text("{")
    assert read_return_states(queue, set(), set()) == ({}, False)
    assert read_inbox_states(Path(tmp_path / "missing.db"), set()) == ({}, False)


def test_acp_ignores_replay_and_foreign_session(tmp_path):
    from cli_dispatcher.acp_cursor import AcpCursorClient

    activity = []
    client = AcpCursorClient(["unused"], tmp_path, on_activity=activity.append)
    client._collect_session = "live"
    event = {"method": "session/update", "params": {"sessionId": "live", "update": {
        "sessionUpdate": "usage_update", "used": 12, "size": 20, "cost": "SECRET"}}}
    client._on_line(json.dumps(event))
    assert activity == []
    client._collecting = True
    client._on_line(json.dumps(event))
    assert activity == [{"sessionUpdate": "usage_update", "sessionId": "live", "used": 12, "size": 20}]
    event["params"]["sessionId"] = "foreign"
    client._on_line(json.dumps(event))
    assert len(activity) == 1


def test_desktop_rpc_uses_selected_project_and_confirmed_sessions(tmp_path):
    from threading import RLock
    from types import SimpleNamespace
    from cli_dispatcher.desktop_service import DesktopService
    from cli_dispatcher.multi_agent import AgentContextStore, AgentResultStore

    repo = tmp_path / "repo"
    other_repo = tmp_path / "other"
    def agent(alias, project_id, path):
        return SimpleNamespace(alias=alias, project_id=project_id, executor="codex", repo=path, chat_id="")

    codex = agent("Codex", "shared", repo)
    other = agent("Other", "shared", other_repo)
    cursor = SimpleNamespace(alias="CursorCLI", project_id="shared", executor="cursor_cli",
                             repo=repo, chat_id="", acp_session_id="cursor-live")
    results = AgentResultStore(tmp_path / "results")
    for item in (
        dict(task_id="completed", alias="Codex", status="sent", session_id="live"),
        dict(task_id="old-workspace", alias="Codex", status="uncertain", session_id="old"),
        dict(task_id="another-project", alias="Other", status="uncertain", session_id="foreign"),
    ):
        results.store(project_id="shared", chat_id="", text="SECRET", delivery="sent", **item)

    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path
    service._project = lambda _: repo
    service._origin = str
    service._logical_id = lambda *_: "project"
    service._extension_config = lambda: tmp_path / "config.json"
    service.store = SimpleNamespace(list=lambda: [
        SimpleNamespace(archived=False, project=repo, id="mine", state="needs_user", updated_at="bad"),
        SimpleNamespace(archived=False, project=other_repo, id="foreign-task", state="running", updated_at="bad"),
    ])
    service.catalog = SimpleNamespace(accepted_for=lambda _: {})
    service._multi_agent_hub = SimpleNamespace(
        _lock=RLock(), registry=SimpleNamespace(snapshot_bindings=lambda: ("Codex", [codex, other, cursor])), _lanes={},
        results=results, contexts=AgentContextStore(tmp_path / "contexts"))
    service._codex_auto_executor = SimpleNamespace(session_view=lambda *_: dict(active="live", known=["live"]))
    service._context_usage = UsageObservations()
    service.codex_rate_limits = service.cursor_rate_limits = None

    gpt = tmp_path / "gpt_return"
    gpt.mkdir()
    (gpt / "queue.json").write_text(json.dumps({"items": [{
        "task_id": "completed", "alias": "Codex", "project_id": "shared", "status": "uncertain",
        "detail": "SECRET"}]}))
    service._record_context_usage(SimpleNamespace(**vars(codex), task_id="completed"),
                                  "codex", "live", (None, 42, {"input_tokens": 25}))
    service._record_context_usage(SimpleNamespace(**vars(cursor), task_id="cursor-task"),
                                  "cursor_acp", "cursor-live", (None, 45, {"used": 3, "size": 20}))
    summary = service.multi_agent_handoff("project")
    assert summary["unfinished_ids"] == ["completed", "mine"]
    assert summary["incomplete"]
    assert summary["observations"][0]["observation"]["values"] == {"input_tokens": 25}
    assert all(value not in repr(summary) for value in ("SECRET", "foreign", "old-workspace", "another-project"))
    assert "доставка не подтверждена (uncertain)" in summary["handoff"]

    service._codex_auto_executor.session_view = lambda *_: dict(active="next", known=["live", "next"])
    refreshed = service.multi_agent_handoff("project")
    assert refreshed["observations"][0]["observation"] is None
    rows = {row["session_id"]: row for row in refreshed["sessions"]}
    assert set(rows) == {"live", "next", "cursor-live"}
    assert all(row["project_id"] == "project" for row in refreshed["sessions"])
    assert rows["live"]["observation"]["values"] == {"input_tokens": 25} and not rows["live"]["active"]
    assert rows["next"]["observation"] is None and rows["next"]["active"]
    assert rows["cursor-live"]["observation"]["values"] == {"used": 3, "size": 20}
    assert all(row["compactions"] is None for row in rows.values())


def test_context_restores_saved_bindings_without_starting_hub(tmp_path):
    from cli_dispatcher.codex_executor import CodexAutomaticExecutor
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from cli_dispatcher.multi_agent import AgentRegistry

    root = tmp_path / "state" / "multi_agent"
    root.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    chat_id = "12345678-1234-1234-1234-123456789abc"
    acp_id = "87654321-4321-4321-4321-abcdefabcdef"
    registry = AgentRegistry(root / "agents.json")
    registry.upsert(alias="Codex", repo=str(repo), executor="codex")
    registry.upsert(alias="Cursor", repo=str(repo), executor="cursor_cli", chat_id=chat_id,
                    bound_at_ms=1, cursor_acp=True)
    registry.bind_acp_session("Cursor", chat_id, acp_id)
    registry.set_default("Cursor")
    codex = CodexAutomaticExecutor(root / "codex_sessions.json")
    codex._persist_selection("Codex", str(repo), "codex-old")
    codex._persist_selection("Codex", str(repo), "codex-selected")

    def open_service():
        service = DesktopService(root.parent, [repo], lambda *_: pytest.fail("no executor"), "")
        service._multi_agent = lambda: pytest.fail("A context read must not start the dispatcher")
        return service

    first = open_service()
    project_id, = first.projects
    try:
        before = first.multi_agent_handoff(project_id)
        inspected = json.dumps([project_id, 'codex', 'Codex', 'codex-old'])
        assert DesktopApi(first).set_context_view_selection(None, inspected)["ok"]
    finally:
        first.instance.close()
    restarted = open_service()
    try:
        reply = DesktopApi(restarted).get_context_sessions()
        assert reply["ok"], reply
        snapshot = reply["data"]
        assert getattr(restarted, "_multi_agent_hub", None) is None
    finally:
        restarted.instance.close()

    assert snapshot["sessions"] == before["sessions"]
    assert snapshot["selected_session"] == inspected
    assert snapshot["preferred_alias"] == "Cursor"
    sessions = {row["session_id"]: row for row in snapshot["sessions"]}
    assert set(sessions) == {acp_id, "codex-selected", "codex-old"}
    assert sessions[acp_id]["active"] and sessions["codex-selected"]["active"]
    assert not sessions["codex-old"]["active"]
    assert all(row["project_id"] == project_id and row["compactions"] is None for row in sessions.values())


def test_registered_session_handoff_without_opened_catalog_project(tmp_path):
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from cli_dispatcher.multi_agent import AgentRegistry, AgentResultStore

    root = tmp_path / "state" / "multi_agent"
    root.mkdir(parents=True)
    opened = tmp_path / "opened"
    registered = tmp_path / "ChatGPT_Cursor_Bridge"
    opened.mkdir()
    registered.mkdir()
    chat_id = "12345678-1234-1234-1234-123456789abc"
    acp_id = "00001001-0000-4000-8000-000000001001"
    registry = AgentRegistry(root / "agents.json")
    registry.upsert(alias="BridgeCursor", repo=str(registered), executor="cursor_cli",
                    chat_id=chat_id, bound_at_ms=1, cursor_acp=True, project_id="BridgeCursor")
    registry.bind_acp_session("BridgeCursor", chat_id, acp_id)
    registry.set_default("BridgeCursor")
    AgentResultStore(root / "results").store(
        project_id="BridgeCursor", chat_id=chat_id, task_id="done-bridge", alias="BridgeCursor",
        status="answered", text="saved result", session_id=acp_id)

    service = DesktopService(root.parent, [opened], lambda *_: pytest.fail("no executor"), "")
    service._multi_agent = lambda: pytest.fail("A context read must not start the dispatcher")
    service._context_acp_root = tmp_path / "missing-acp"
    service._context_projects_root = tmp_path / "missing-projects"
    try:
        snapshot = DesktopApi(service).get_context_sessions()
        assert snapshot["ok"], snapshot
        row, = snapshot["data"]["sessions"]
        assert row["alias"] == "BridgeCursor" and row["session_id"] == acp_id and row["active"]
        assert row["project_id"], "registered repo must remain handoff-capable when it is not in the opened catalog"
        assert row["compactions"] is None
        summary = DesktopApi(service).multi_agent_handoff(row["project_id"])
        assert summary["ok"], summary
        data = summary["data"]
        assert data["project_id"] == row["project_id"]
        assert "done-bridge" in data["handoff"] or "done-bridge" in data["unfinished_ids"] or "результат сохранён" in data["handoff"]
        assert all(item["compactions"] is None for item in data["sessions"])
    finally:
        service.instance.close()


def test_compaction_text_in_activity_is_not_a_confirmed_count(tmp_path):
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from cli_dispatcher.multi_agent import AgentRegistry

    root = tmp_path / "state" / "multi_agent"
    root.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    chat_id = "12345678-1234-1234-1234-123456789abc"
    acp_id = "87654321-4321-4321-4321-abcdefabcdef"
    registry = AgentRegistry(root / "agents.json")
    registry.upsert(alias="BridgeCursor", repo=str(repo), executor="cursor_cli",
                    chat_id=chat_id, bound_at_ms=1, cursor_acp=True)
    registry.bind_acp_session("BridgeCursor", chat_id, acp_id)
    activity = root / "activity" / "tasks"
    activity.mkdir(parents=True)
    (activity / "task.json").write_text(json.dumps({
        "task_id": "task",
        "items": [{"alias": "BridgeCursor", "text": "compaction_update completed twice", "kind": "search"}],
    }), encoding="utf-8")

    service = DesktopService(root.parent, [repo], lambda *_: pytest.fail("no executor"), "")
    service._multi_agent = lambda: pytest.fail("A context read must not start the dispatcher")
    try:
        snapshot = DesktopApi(service).get_context_sessions()["data"]
        row, = snapshot["sessions"]
        assert row["compactions"] is None
        assert row["observation"] is None
    finally:
        service.instance.close()


def test_metrics_storage_failure_cannot_change_confirmed_codex_result(monkeypatch):
    from types import SimpleNamespace
    from cli_dispatcher.desktop_service import DesktopService

    service = DesktopService.__new__(DesktopService)
    monkeypatch.setattr("cli_dispatcher.automatic_send_auth.stopped", lambda: False)
    monkeypatch.setattr("cli_dispatcher.automatic_send_auth.redeem", lambda _: True)
    service._multi_agent = lambda: SimpleNamespace(_lanes={}, activity=SimpleNamespace(record_cli=lambda *_: None))
    service.refresh_codex_rate_limits = service.refresh_cursor_rate_limits = lambda: None
    outcome = {"status": "sent", "text": "OK", "session_id": "live"}

    def execute(_task, *, on_event, **_):
        on_event(normalize_codex_event({"type": "turn.completed", "usage": {"input_tokens": 25}}))
        return outcome

    def broken(*_):
        raise RuntimeError("unavailable")

    service._codex_auto_executor = SimpleNamespace(run=execute)
    service._context_usage = SimpleNamespace(record=broken)
    task = SimpleNamespace(manual_permit=True, alias="Codex", project_id="p", chat_id="", gpt_binding=None,
                           task_id="task", repo="repo")
    assert service._deliver_codex_task(task) is outcome


def _write_acp_store(root, session_id, messages):
    folder = Path(root) / session_id
    folder.mkdir(parents=True)
    db = folder / "store.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE blobs(id TEXT PRIMARY KEY, data BLOB)")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO meta VALUES(?, ?)", ("0", json.dumps({"agentId": session_id}).encode().hex()))
    for index, message in enumerate(messages):
        con.execute("INSERT INTO blobs VALUES(?, ?)", (f"{index:064x}", json.dumps(message).encode()))
    con.commit()
    con.close()
    return folder


def test_cursor_compactions_read_local_store_and_keep_project_handoff_separate(tmp_path):
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from cli_dispatcher.multi_agent import AgentRegistry

    root = tmp_path / "state" / "multi_agent"
    root.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    chat_id = "12345678-1234-1234-1234-123456789abc"
    acp_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    registry = AgentRegistry(root / "agents.json")
    registry.upsert(alias="BridgeCursor", repo=str(repo), executor="cursor_cli",
                    chat_id=chat_id, bound_at_ms=1, cursor_acp=True)
    registry.bind_acp_session("BridgeCursor", chat_id, acp_id)
    acp = tmp_path / "acp"
    _write_acp_store(acp, acp_id, [
        {"role": "user", "content": "start TOKEN=keep-out"},
        {"role": "user", "content": "<conversation_summary>\nfirst compact\n</conversation_summary>"},
        {"role": "user", "content": "<conversation_summary>\nlatest compact\nTOKEN=super-secret-value\n"
         + "original paragraph\n" * 1500 + "last line\n</conversation_summary>"},
    ])

    service = DesktopService(root.parent, [repo], lambda *_: pytest.fail("no executor"), "")
    service._multi_agent = lambda: pytest.fail("A context read must not start the dispatcher")
    service._context_acp_root = acp
    service._context_projects_root = tmp_path / "projects"
    try:
        snapshot = DesktopApi(service).get_context_sessions()["data"]
        row, = snapshot["sessions"]
        assert row["compactions"]["count"] == 2
        # No archive in this fixture: no real compaction date exists, and the
        # store file mtime is not one.
        assert row["compactions"]["last_at"] is None
        assert row["compactions"]["source"] == "cursor_acp_store"
        assert row["compactions"]["reliability"] == "observed"
        assert row["compactions"]["reason"] == "archive_missing"
        assert "summary" not in row["compactions"]
        summary = DesktopApi(service).multi_agent_handoff(row["project_id"])["data"]
        assert "latest compact" not in summary["handoff"]
        assert "compacted_sessions" not in summary
        assert any(row["ref"] == "C1" and row["available"] for row in summary["sources"])
        api = DesktopApi(service)
        history = api.cursor_summary_history(row["project_id"], "BridgeCursor", acp_id)["data"]
        first, last = history["summaries"]
        assert first["text"] == "\nfirst compact\n"
        assert last["text"].startswith("\nlatest compact\n")
        assert last["text"].endswith("last line\n")
        assert len(last["text"]) > 20_000
        assert "super-secret-value" not in repr(history)
        assert not api.cursor_summary_history(row["project_id"], "Other", acp_id)["ok"]
    finally:
        service.instance.close()


def test_damaged_cursor_store_keeps_compactions_unknown(tmp_path):
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService
    from cli_dispatcher.multi_agent import AgentRegistry

    root = tmp_path / "state" / "multi_agent"
    root.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    chat_id = "12345678-1234-1234-1234-123456789abc"
    acp_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    registry = AgentRegistry(root / "agents.json")
    registry.upsert(alias="BridgeCursor", repo=str(repo), executor="cursor_cli",
                    chat_id=chat_id, bound_at_ms=1, cursor_acp=True)
    registry.bind_acp_session("BridgeCursor", chat_id, acp_id)
    folder = tmp_path / "acp" / acp_id
    folder.mkdir(parents=True)
    (folder / "store.db").write_bytes(b"not sqlite")

    service = DesktopService(root.parent, [repo], lambda *_: pytest.fail("no executor"), "")
    service._multi_agent = lambda: pytest.fail("A context read must not start the dispatcher")
    service._context_acp_root = tmp_path / "acp"
    service._context_projects_root = tmp_path / "projects"
    try:
        row, = DesktopApi(service).get_context_sessions()["data"]["sessions"]
        assert row["compactions"] is None
        api = DesktopApi(service)
        summary = api.multi_agent_handoff(row["project_id"])["data"]
        assert any(item["ref"] == "C1" and not item["available"] for item in summary["sources"])
        history = api.cursor_summary_history(row["project_id"], "BridgeCursor", acp_id)["data"]
        assert not history["available"]
        assert history["summaries"] == []
    finally:
        service.instance.close()
