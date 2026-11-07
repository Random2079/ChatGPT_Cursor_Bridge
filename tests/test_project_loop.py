"""Offline project_loop stage1 — fake providers, temp repos, temp homedir.

No live Chrome / real Cursor agent / paid API / desktop automation.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest

from cli_dispatcher.project_context import prepare_project
from cli_dispatcher.project_loop import (
    MAX_EXECUTOR_ROUNDS,
    ProjectLoopRunner,
    validate_approved_test_cmd,
)
from cli_dispatcher.project_loop_store import ProjectLoopStore
from cli_dispatcher.project_protocol import parse_coordinator_response, validate_complete_gate
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.providers.cursor_cli import CursorCliProvider
from cli_dispatcher.session_store import SessionStore


def _git_init(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("# demo\n", encoding="utf-8")
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "check_ok.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (repo / "check_fail.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _preview(repo: Path, *, test_cmd: str | None = None, goal: str = "bump VALUE") -> Any:
    cmd = test_cmd or f'python "{(repo / "check_ok.py").name}"'
    return prepare_project(
        repo,
        goal,
        chrome_session_id="chrome-pin-test",
        test_cmd=cmd,
        allowed_paths=["app.py", "README.md", "check_ok.py", "check_fail.py"],
    )


class FakeChrome:
    def __init__(self, replies: list[Any]) -> None:
        self._replies = list(replies)
        self.reply_timeout = 600.0
        self.sent: list[str] = []
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def send(self, prompt: str, *, session_id: str | None = None, should_stop=None, **kwargs: Any) -> TurnResult:
        self.sent.append(prompt)
        if self._stop.is_set() or (should_stop and should_stop()):
            return TurnResult(text="", session_id=session_id, stopped=True, outcome="stopped")
        if not self._replies:
            return TurnResult(text="", session_id=session_id, error="no replies", outcome="error")
        item = self._replies.pop(0)
        if callable(item):
            return item(prompt, session_id=session_id, should_stop=should_stop)
        if isinstance(item, TurnResult):
            return item
        if isinstance(item, dict):
            return TurnResult(
                text=json.dumps(item),
                session_id=session_id or "chrome-pin-test",
                outcome="ok",
            )
        return TurnResult(text=str(item), session_id=session_id, outcome="ok")


class FakeCursor:
    def __init__(self, handler: Callable[..., TurnResult] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self._handler = handler

    def stop(self) -> None:
        self._stop.set()

    def execute(self, prompt: str, **kwargs: Any) -> TurnResult:
        self.calls.append({"prompt": prompt, **kwargs})
        if self._stop.is_set() or (kwargs.get("should_stop") and kwargs["should_stop"]()):
            return TurnResult(text="", stopped=True, outcome="stopped")
        if self._handler:
            return self._handler(prompt, **kwargs)
        # Default: touch allowed app.py
        ws = kwargs.get("workspace")
        if ws:
            p = Path(ws) / "app.py"
            if p.is_file():
                p.write_text("VALUE = 2\n", encoding="utf-8")
        return TurnResult(text="changed app.py VALUE=2", session_id="cur-1", outcome="ok", model="auto")

    def send(self, prompt: str, *, session_id: str | None = None, **kwargs: Any) -> TurnResult:
        return self.execute(prompt, session_id=session_id, **kwargs)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    r.mkdir()
    _git_init(r)
    return r


def test_prepare_project_explicit_omissions_and_no_send(repo: Path, tmp_path: Path) -> None:
    (repo / "bin.dat").write_bytes(b"\x00\x01\x02\xff" * 50)
    subprocess.run(["git", "add", "bin.dat"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "bin"], cwd=repo, check=True, capture_output=True)
    (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    prev = prepare_project(
        repo,
        "goal",
        "cid-1",
        "python check_ok.py",
        allowed_paths=["app.py", "README.md", "bin.dat"],
        char_budget=5000,
    )
    assert prev.error is None
    assert prev.payload
    assert prev.content_hash
    assert any("bin.dat" in o.path for o in prev.omissions)
    assert any(
        ".env" in o.path or "secret" in o.reason.lower() or "credential" in o.reason.lower()
        for o in prev.omissions
    )
    # prepare must not mutate
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


def test_prepare_project_utf8_cyrillic_docs_not_binary(repo: Path) -> None:
    """UTF-8 Cyrillic priority/allowlisted docs must pack; genuine binary must not."""
    map_body = "# MAP — тест\n\nОбновлено: проверка юникода project_loop\n"
    tz_body = "# ТЗ — CLI Chat Dispatcher\n\nЦель: project_loop с кириллицей\n"
    handoff_body = "# Handoff — снимок\n\nЭто переносимый снимок для приёмки\n"
    # write_bytes: exact UTF-8 (same encoding as live MAP/HANDOFF/TZ); avoid Win text newline rewrite
    (repo / "MAP.md").write_bytes(map_body.encode("utf-8"))
    docs = repo / "docs"
    docs.mkdir()
    (docs / "TZ.md").write_bytes(tz_body.encode("utf-8"))
    (repo / "HANDOFF_CURRENT.md").write_bytes(handoff_body.encode("utf-8"))
    # Text suffixes so candidates reach _is_probably_binary (not suffix short-circuit).
    nul_blob = b"\x00\x01\x02\xff" * 40
    # Invalid UTF-8 high bytes, no NULs — ASCII-ratio fallback must still reject.
    high_blob = bytes([0x80, 0x81, 0xFE, 0xFF, 0x01, 0x02, 0x03, 0x1F] * 80)
    (repo / "nul_blob.txt").write_bytes(nul_blob)
    (repo / "high_blob.txt").write_bytes(high_blob)
    subprocess.run(
        [
            "git",
            "add",
            "MAP.md",
            "docs/TZ.md",
            "HANDOFF_CURRENT.md",
            "nul_blob.txt",
            "high_blob.txt",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "commit", "-m", "unicode docs"], cwd=repo, check=True, capture_output=True)

    # Explicit allowlist is strict (no auto MAP dump outside scope — CDP insert budgets).
    # Include UTF-8 docs in allowlist to prove Cyrillic packing; binaries stay for rejection.
    prev = prepare_project(
        repo,
        "goal",
        "cid-utf8",
        "python check_ok.py",
        allowed_paths=[
            "MAP.md",
            "docs/TZ.md",
            "HANDOFF_CURRENT.md",
            "nul_blob.txt",
            "high_blob.txt",
        ],
        char_budget=20_000,
    )
    assert prev.error is None
    assert prev.payload
    included = set(prev.manifest.get("included_files") or [])
    assert "MAP.md" in included
    assert "docs/TZ.md" in included
    assert "HANDOFF_CURRENT.md" in included
    assert "проверка юникода" in prev.payload
    assert "кириллицей" in prev.payload
    assert "переносимый снимок" in prev.payload
    assert "nul_blob.txt" not in included
    assert "high_blob.txt" not in included
    assert not any(o.path == "MAP.md" and o.reason == "binary" for o in prev.omissions)
    assert not any(o.path == "docs/TZ.md" and o.reason == "binary" for o in prev.omissions)
    assert not any(o.path == "HANDOFF_CURRENT.md" and o.reason == "binary" for o in prev.omissions)
    assert any(o.path == "nul_blob.txt" and o.reason == "binary" for o in prev.omissions)
    assert any(o.path == "high_blob.txt" and o.reason == "binary" for o in prev.omissions)
    # On-disk samples remain decodable UTF-8 with Cyrillic (live docs encoding)
    for rel, needle in (
        ("MAP.md", "проверка юникода"),
        ("docs/TZ.md", "кириллицей"),
        ("HANDOFF_CURRENT.md", "переносимый снимок"),
    ):
        raw = (repo / rel).read_bytes()
        assert b"\x00" not in raw[:64]
        decoded = raw.decode("utf-8")
        assert needle in decoded.replace("\r\n", "\n")


def test_prepare_secret_refuses_payload(repo: Path) -> None:
    (repo / "leak.py").write_text(
        "-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "leak.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "leak"], cwd=repo, check=True, capture_output=True)
    prev = prepare_project(repo, "g", "cid", "python check_ok.py", allowed_paths=["leak.py", "app.py"])
    assert prev.secrets_detected
    assert prev.payload == ""
    assert prev.error


def test_parse_coordinator_json_variants() -> None:
    ok = parse_coordinator_response('```json\n{"action":"execute","instruction":"edit","reason":"x"}\n```')
    assert ok.ok and ok.action == "execute"
    prefixed = parse_coordinator_response(
        'JSON\n{"action":"need_user","instruction":"","reason":"stop"}'
    )
    assert prefixed.ok and prefixed.action == "need_user"
    bad = parse_coordinator_response("not json")
    assert not bad.ok and bad.action == "need_user"
    multi = parse_coordinator_response(
        '```json\n{"action":"execute","instruction":"a","reason":"r"}\n```\n'
        '```json\n{"action":"complete","instruction":"","reason":"r"}\n```'
    )
    assert not multi.ok
    empty_inst = parse_coordinator_response('{"action":"revise","instruction":"","reason":"x"}')
    assert not empty_inst.ok
    unknown = parse_coordinator_response('{"action":"dance","instruction":"x","reason":"y"}')
    assert not unknown.ok


def test_validate_test_cmd_guards() -> None:
    assert validate_approved_test_cmd("")
    assert validate_approved_test_cmd("git status --short")
    assert validate_approved_test_cmd("git push origin main")
    assert validate_approved_test_cmd("python check_ok.py") is None


def test_happy_execute_host_check_complete(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    sessions = SessionStore(tmp_path / "sessions.json")
    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "set VALUE=2 in app.py", "reason": "do it"},
            {"action": "complete", "instruction": "", "reason": "tests passed"},
        ]
    )
    cursor = FakeCursor()
    prev = _preview(repo)
    assert not prev.error
    runner = ProjectLoopRunner(store, chrome, cursor, session_store=sessions, wall_seconds=120)
    rec = runner.run(prev, approved=True)
    assert rec.state == "complete", rec.error
    assert rec.executor_count == 1
    assert rec.last_checks_passed is True
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert len(chrome.sent) == 2
    # store must not keep payload
    public = store.get(rec.id)
    assert public is not None
    raw = json.loads((tmp_path / "project_tasks.json").read_text(encoding="utf-8"))
    blob = json.dumps(raw)
    assert prev.payload[:80] not in blob
    art = store.read_artifact(rec.id)
    assert art and "payload" in art


@pytest.mark.parametrize("uncertain", [False, True])
def test_runner_real_chrome_provider_txt_transport_and_journal(repo, tmp_path, monkeypatch, uncertain):
    """Real runner/provider/packer, offline adapter only; journal precedes upload."""
    from bridge.adapters.base import AdapterSendUncertain
    from bridge.adapters import chatgpt_file_attach as attach
    from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider

    store = ProjectLoopStore(tmp_path / "tasks.json")
    sessions = SessionStore(tmp_path / "sessions.json")
    pack = attach.materialize_prompt_attachment
    monkeypatch.setattr(attach, "materialize_prompt_attachment",
                        lambda prompt: pack(prompt, dest_dir=tmp_path / "attachments"))
    uploads = []

    class Transport:
        def paste_and_send(self, text, *, attachment=None, cancel=None):
            persisted = json.loads((tmp_path / "sessions.json").read_text(encoding="utf-8"))
            assert persisted["chrome_operations"]["chrome-pin-test"]["state"] == "pending"
            assert attachment and Path(attachment).is_file()
            body = Path(attachment).read_text(encoding="utf-8")
            assert len(body) > len(text) and len(text) < 500
            assert "SECRET=1" not in body
            uploads.append(body)
            if uncertain:
                raise AdapterSendUncertain("attachment ACK lost; refuse retry")

        def is_generating(self):
            return False

        def copy_last_response(self):
            return json.dumps({"action": "execute" if len(uploads) == 1 else "complete",
                               "instruction": "set VALUE=2 in app.py", "reason": "offline"})

        def stop(self):
            pass

    chrome = ChromeGptProvider(repo, pin="chrome-pin-test", adapter=Transport())
    cursor = FakeCursor()
    prev = _preview(repo, goal="Set VALUE=2. " + ("Synthetic context. " * 180))
    rec = ProjectLoopRunner(store, chrome, cursor, session_store=sessions).run(prev, approved=True)
    if uncertain:
        assert rec.state == "needs_user" and rec.executor_count == 0
        assert len(uploads) == 1 and not cursor.calls
        with pytest.raises(RuntimeError, match="SEND_UNCERTAIN"):
            sessions.chrome_begin("chrome-pin-test", "a different prompt must also remain blocked")
    else:
        assert rec.state == "complete", rec.error or rec.reason
        assert rec.last_checks_passed and rec.executor_count == 1
        assert len(uploads) == 2


def test_revise_after_failed_check(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    fail_cmd = "python check_fail.py"
    ok_switched = {"n": 0}

    def cursor_handler(prompt, **kwargs):
        ws = Path(kwargs["workspace"])
        ok_switched["n"] += 1
        if ok_switched["n"] == 1:
            (ws / "check_fail.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        else:
            # make the failing check pass on revise
            (ws / "check_fail.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
        (ws / "app.py").write_text(f"VALUE = {ok_switched['n']+1}\n", encoding="utf-8")
        return TurnResult(text=f"round {ok_switched['n']}", session_id="c", outcome="ok")

    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "try", "reason": "1"},
            {"action": "revise", "instruction": "fix check", "reason": "fail"},
            {"action": "complete", "instruction": "", "reason": "ok"},
        ]
    )
    cursor = FakeCursor(cursor_handler)
    prev = _preview(repo, test_cmd=fail_cmd)
    runner = ProjectLoopRunner(store, chrome, cursor, session_store=SessionStore(tmp_path / "s.json"))
    rec = runner.run(prev, approved=True)
    assert rec.state == "complete", rec.error
    assert rec.executor_count == 2


def test_immediate_false_complete(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    chrome = FakeChrome([{"action": "complete", "instruction": "", "reason": "already done"}])
    runner = ProjectLoopRunner(store, chrome, FakeCursor(), session_store=SessionStore(tmp_path / "s.json"))
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == "needs_user"
    assert "executor" in (rec.error or "").lower() or "complete" in (rec.error or "").lower()


def test_complete_with_only_baseline_failures_allowed(repo: Path, tmp_path: Path) -> None:
    """Pre-existing structured (pytest) failures must not alone block complete."""
    tests = repo / "tests"
    tests.mkdir(exist_ok=True)
    (tests / "test_shared.py").write_text(
        "def test_shared_a():\n    assert False\n"
        "def test_shared_b():\n    assert False\n"
        "def test_shared_c():\n    assert False\n",
        encoding="utf-8",
    )
    (tests / "test_task.py").write_text(
        "from app import VALUE\ndef test_value():\n    assert VALUE == 2\n",
        encoding="utf-8",
    )
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "baseline suite"], cwd=repo, check=True, capture_output=True)

    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "set VALUE=2", "reason": "x"},
            {"action": "complete", "instruction": "", "reason": "task done; baseline noise remains"},
        ]
    )
    cursor = FakeCursor()
    prev = prepare_project(
        repo,
        "bump VALUE",
        chrome_session_id="chrome-pin-test",
        test_cmd="python -m pytest -q tests",
        allowed_paths=["app.py", "tests/test_task.py"],
    )
    runner = ProjectLoopRunner(store, chrome, cursor, session_store=SessionStore(tmp_path / "s.json"))
    rec = runner.run(prev, approved=True)
    assert rec.state == "complete", rec.error
    assert rec.last_checks_passed is False
    assert rec.last_task_related_passed is True
    assert rec.ready_to_promote is True
    art = store.read_artifact(rec.id) or {}
    assert art.get("final_report", {}).get("ready_to_promote") is True
    assert art.get("check_baseline", {}).get("keys")


def test_complete_with_new_failures_needs_user(repo: Path, tmp_path: Path) -> None:
    """New failures introduced by the change still block complete."""
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    # Baseline green (check_ok); after Cursor edit, switch suite to always-fail.
    def break_tests(prompt: str, **kwargs):
        ws = kwargs.get("workspace")
        if ws:
            Path(ws, "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            Path(ws, "check_ok.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        return TurnResult(text="broke checks", session_id="cur-1", outcome="ok", model="auto")

    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "edit", "reason": "x"},
            {"action": "complete", "instruction": "", "reason": "trust me"},
        ]
    )
    cursor = FakeCursor(handler=break_tests)
    prev = _preview(repo, test_cmd="python check_ok.py")
    runner = ProjectLoopRunner(store, chrome, cursor, session_store=SessionStore(tmp_path / "s.json"))
    rec = runner.run(prev, approved=True)
    assert rec.state == "needs_user"
    assert rec.last_task_related_passed is False
    assert "new task-related" in (rec.error or "").lower() or "check" in (rec.error or "").lower()


def test_malformed_json_needs_user(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    chrome = FakeChrome(["sorry here is prose without json"])
    runner = ProjectLoopRunner(store, chrome, FakeCursor(), session_store=SessionStore(tmp_path / "s.json"))
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == "needs_user"
    assert "json" in (rec.error or "").lower() or "malformed" in (rec.error or "").lower()


def test_uncertain_once_no_resend(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    sessions = SessionStore(tmp_path / "sessions.json")
    chrome = FakeChrome(
        [
            TurnResult(text="", session_id="chrome-pin-test", outcome="uncertain", error="ACK ambiguous"),
            {"action": "execute", "instruction": "should not run", "reason": "x"},
        ]
    )
    runner = ProjectLoopRunner(store, chrome, FakeCursor(), session_store=sessions)
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == "needs_user"
    assert len(chrome.sent) == 1
    # second start blocked by chrome uncertain pin
    chrome2 = FakeChrome([{"action": "complete", "instruction": "", "reason": "no"}])
    runner2 = ProjectLoopRunner(store, chrome2, FakeCursor(), session_store=sessions)
    rec2 = runner2.run(_preview(repo), approved=True)
    assert rec2.state == "needs_user"
    assert "uncertain" in (rec2.error or "").lower() or "blocked" in (rec2.error or "").lower()
    assert chrome2.sent == []


def test_restart_pending_needs_user(tmp_path: Path) -> None:
    path = tmp_path / "project_tasks.json"
    store = ProjectLoopStore(path)
    rec = store.create(
        project="/x",
        goal="g",
        chrome_session_id="c",
        test_cmd="python check_ok.py",
    )
    store.set_pending(rec.id, phase="coordinator", operation_id="op1", kind="chrome_send")
    # simulate process restart
    store2 = ProjectLoopStore(path)
    got = store2.get(rec.id)
    assert got is not None
    assert got.state == "needs_user"
    pend = got.pending_operation or {}
    assert pend.get("resend_forbidden") is True


def test_concurrency_lease(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    gate = threading.Event()
    started = threading.Event()

    def slow_chrome(prompt, session_id=None, should_stop=None):
        started.set()
        gate.wait(timeout=5)
        return TurnResult(
            text=json.dumps({"action": "need_user", "instruction": "", "reason": "stop"}),
            session_id=session_id,
            outcome="ok",
        )

    chrome = FakeChrome([slow_chrome])
    runner = ProjectLoopRunner(store, chrome, FakeCursor(), session_store=SessionStore(tmp_path / "s.json"))
    prev = _preview(repo)
    results: list[Any] = []

    def run_one():
        results.append(runner.run(prev, approved=True))

    t = threading.Thread(target=run_one)
    t.start()
    assert started.wait(timeout=3)
    # second call on same runner while locked
    rec2 = runner.run(prev, approved=True)
    assert rec2.state == "needs_user"
    assert "lease" in (rec2.error or "").lower() or "already" in (rec2.error or "").lower()
    gate.set()
    t.join(timeout=5)


def test_max_executor_rounds(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    replies: list[Any] = []
    for i in range(MAX_EXECUTOR_ROUNDS + 1):
        replies.append({"action": "execute", "instruction": f"step {i}", "reason": "again"})
    chrome = FakeChrome(replies)
    cursor = FakeCursor()
    runner = ProjectLoopRunner(
        store,
        chrome,
        cursor,
        session_store=SessionStore(tmp_path / "s.json"),
        max_executor=MAX_EXECUTOR_ROUNDS,
    )
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == "needs_user"
    assert rec.executor_count == MAX_EXECUTOR_ROUNDS
    assert "max executor" in (rec.error or "").lower()


def test_stop_before_run_entry_is_not_cleared(repo: Path, tmp_path: Path) -> None:
    """Stop in the confirm→run gap must not be wiped by entry clear (REACT R1 TZ)."""
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "edit", "reason": "x"},
            {"action": "complete", "reason": "done", "summary": "ok"},
        ]
    )
    # Soft stop: provider.stop() must not sticky-block; only runner._stop matters.
    chrome.stop = lambda: None  # type: ignore[method-assign]
    cursor = FakeCursor()
    cursor.stop = lambda: None  # type: ignore[method-assign]
    runner = ProjectLoopRunner(
        store,
        chrome,
        cursor,
        session_store=SessionStore(tmp_path / "s.json"),
    )
    runner.stop()
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == "stopped"
    assert "before run entry" in (rec.reason or "")
    assert chrome.sent == []
    assert cursor.calls == []
    assert store.list() == []


def test_stop_during_host_test(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    # Baseline must stay fast; sleep only after executor edits VALUE (post-change check).
    (repo / "check_sleep_after_edit.py").write_text(
        "from pathlib import Path\n"
        "import time\n"
        "text = Path('app.py').read_text(encoding='utf-8')\n"
        "if 'VALUE = 2' in text:\n"
        "    time.sleep(30)\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "check_sleep_after_edit.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "sleep check"], cwd=repo, check=True, capture_output=True)
    sleep_cmd = "python check_sleep_after_edit.py"
    chrome = FakeChrome([{"action": "execute", "instruction": "edit", "reason": "x"}])
    cursor = FakeCursor()
    stop_flag = {"n": 0}

    def should_stop():
        # allow executor, stop once host test starts
        return stop_flag["n"] > 0

    runner = ProjectLoopRunner(
        store,
        chrome,
        cursor,
        session_store=SessionStore(tmp_path / "s.json"),
        should_stop=should_stop,
    )
    # Patch host check phase: after executor, set stop
    orig = runner._executor_turn

    def wrapped(*a, **k):
        turn, rec = orig(*a, **k)
        stop_flag["n"] = 1
        runner.stop()
        return turn, rec

    runner._executor_turn = wrapped  # type: ignore[method-assign]
    prev = _preview(repo, test_cmd=sleep_cmd)
    t0 = time.monotonic()
    rec = runner.run(prev, approved=True)
    elapsed = time.monotonic() - t0
    assert rec.state == "stopped"
    assert elapsed < 15  # must not wait full 30s


def test_deadline_blocks_infinite_provider(repo: Path, tmp_path: Path) -> None:
    store = ProjectLoopStore(tmp_path / "project_tasks.json")

    def hung(prompt, session_id=None, should_stop=None):
        # respect should_stop (simulates provider that checks stop)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60:
            if should_stop and should_stop():
                return TurnResult(text="", session_id=session_id, outcome="stopped", stopped=True)
            time.sleep(0.05)
        return TurnResult(text="late", session_id=session_id, outcome="ok")

    chrome = FakeChrome([hung])
    runner = ProjectLoopRunner(
        store,
        chrome,
        FakeCursor(),
        session_store=SessionStore(tmp_path / "s.json"),
        wall_seconds=1,
        provider_timeout_s=1,
    )
    t0 = time.monotonic()
    rec = runner.run(_preview(repo), approved=True)
    assert time.monotonic() - t0 < 8
    assert rec.state in ("stopped", "needs_user")


def test_foreign_dirty_scope_violation(repo: Path, tmp_path: Path) -> None:
    foreign = repo / "foreign_wip.txt"
    foreign.write_text("keep me\n", encoding="utf-8")
    store = ProjectLoopStore(tmp_path / "project_tasks.json")

    def bad_cursor(prompt, **kwargs):
        ws = Path(kwargs["workspace"])
        (ws / "foreign_wip.txt").write_text("CHANGED\n", encoding="utf-8")
        (ws / "app.py").write_text("VALUE = 9\n", encoding="utf-8")
        return TurnResult(text="oops touched foreign", session_id="c", outcome="ok")

    chrome = FakeChrome([{"action": "execute", "instruction": "edit app", "reason": "x"}])
    prev = prepare_project(
        repo,
        "g",
        "chrome-pin-test",
        "python check_ok.py",
        allowed_paths=["app.py"],
    )
    assert "foreign_wip.txt" in prev.dirty_paths
    runner = ProjectLoopRunner(
        store, chrome, FakeCursor(bad_cursor), session_store=SessionStore(tmp_path / "s.json")
    )
    rec = runner.run(prev, approved=True)
    assert rec.state == "needs_user"
    assert "foreign" in (rec.error or "").lower()


def test_cursor_execute_flags_windows_safe(tmp_path: Path) -> None:
    from unittest.mock import patch

    provider = CursorCliProvider(tmp_path)
    captured: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        captured.append(list(cmd))
        proc = MagicMock()
        proc.pid = 1
        proc.poll.return_value = 0
        proc.stdout = iter([])
        proc.stderr = MagicMock()
        proc.stderr.read.return_value = ""
        proc.wait.return_value = 0
        return proc

    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", side_effect=fake_popen),
        patch("bridge.host_send_gate.assert_granted_submit", lambda payload: None),
    ):
        provider.execute("edit files", session_id=None, workspace=tmp_path)

    cmd = captured[0]
    assert "--mode" not in cmd
    assert "--force" not in cmd
    assert "yolo" not in " ".join(cmd).lower()
    assert "--model" in cmd and cmd[cmd.index("--model") + 1] == "auto"
    assert "--auto-review" in cmd
    if os.name == "nt":
        assert "--sandbox" not in cmd

    # ask still readonly-ish: has --mode ask, and on Windows no sandbox
    captured.clear()
    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", side_effect=fake_popen),
        patch("bridge.host_send_gate.assert_granted_submit", lambda payload: None),
    ):
        provider.send("q", session_id=None, mode="ask", force=False, workspace=tmp_path)
    cmd2 = captured[0]
    assert "--mode" in cmd2 and "ask" in cmd2
    assert "--force" not in cmd2
    if os.name == "nt":
        assert "--sandbox" not in cmd2


def test_complete_gate_helper() -> None:
    assert validate_complete_gate(
        executor_rounds=0, last_checks_passed=True, last_checks_skipped=False, scope_valid=True
    )
    assert validate_complete_gate(
        executor_rounds=1, last_checks_passed=False, last_checks_skipped=False, scope_valid=True
    )
    assert validate_complete_gate(
        executor_rounds=1, last_checks_passed=True, last_checks_skipped=True, scope_valid=True
    )
    assert (
        validate_complete_gate(
            executor_rounds=1, last_checks_passed=True, last_checks_skipped=False, scope_valid=True
        )
        is None
    )
    # Baseline-only red is OK when task_related_passed=True.
    assert (
        validate_complete_gate(
            executor_rounds=1,
            last_checks_passed=False,
            last_checks_skipped=False,
            scope_valid=True,
            task_related_passed=True,
        )
        is None
    )
    assert validate_complete_gate(
        executor_rounds=1,
        last_checks_passed=False,
        last_checks_skipped=False,
        scope_valid=True,
        task_related_passed=False,
    )


def test_not_git_root_rejected(tmp_path: Path) -> None:
    nested = tmp_path / "outer" / "inner"
    nested.mkdir(parents=True)
    _git_init(tmp_path / "outer")
    prev = prepare_project(nested, "g", "c", "python check_ok.py")
    assert prev.error and "git root" in prev.error.lower()


def test_default_scope_still_protects_preexisting_wip(repo, tmp_path):
    (repo / 'app.py').write_text('VALUE = 123\n', encoding='utf-8')
    prev = prepare_project(repo, 'change clean files', 'pin', 'python check_ok.py')
    assert 'app.py' in prev.scope['dirty_read_only']
    chrome = FakeChrome([{'action': 'execute', 'instruction': 'edit', 'reason': 'test'}])
    runner = ProjectLoopRunner(ProjectLoopStore(tmp_path/'s.json'), chrome, FakeCursor())
    rec = runner.run(prev, approved=True)
    assert rec.state == 'needs_user' and 'dirty' in rec.error
    assert len(chrome.sent) == 1


def test_scoped_path_does_not_authorize_other_directory_basename(repo, tmp_path):
    (repo/'other').mkdir()
    (repo/'other'/'app.py').write_text('original\n')
    subprocess.run(['git','add','other/app.py'], cwd=repo, check=True, capture_output=True)
    subprocess.run(['git','commit','-m','other'], cwd=repo, check=True, capture_output=True)
    def wrong_file(_prompt, **_kwargs):
        (repo/'other'/'app.py').write_text('changed\n')
        return TurnResult(text='edited', outcome='ok')
    prev = prepare_project(repo, 'edit root app', 'pin', 'python check_ok.py', allowed_paths=['app.py'])
    runner = ProjectLoopRunner(ProjectLoopStore(tmp_path/'s.json'),
        FakeChrome([{'action':'execute','instruction':'edit','reason':'test'}]), FakeCursor(wrong_file))
    rec = runner.run(prev, approved=True)
    assert rec.state == 'needs_user' and 'outside' in rec.error


def test_executor_error_is_not_a_successful_round(repo, tmp_path):
    chrome = FakeChrome([{'action':'execute','instruction':'edit','reason':'test'},
                         {'action':'complete','instruction':'','reason':'ignore failure'}])
    def failure(_prompt, **_kwargs):
        return TurnResult(text='partial', error='permission denied', outcome='error')
    runner = ProjectLoopRunner(ProjectLoopStore(tmp_path/'s.json'), chrome, FakeCursor(failure))
    rec = runner.run(_preview(repo), approved=True)
    assert rec.state == 'needs_user' and 'permission denied' in rec.error
    assert len(chrome.sent) == 1


def test_default_runner_call_does_not_imply_approval(repo, tmp_path):
    chrome = FakeChrome([])
    rec = ProjectLoopRunner(ProjectLoopStore(tmp_path/'s.json'), chrome, FakeCursor()).run(_preview(repo))
    assert rec.state == 'needs_user' and not chrome.sent


def test_protocol_rejects_mixed_objects_and_wrong_instruction_type():
    assert not parse_coordinator_response(
        '```json\n{"action":"execute","instruction":"go"}\n```\n'
        '{"action":"complete"}').ok
    assert not parse_coordinator_response('{"action":"execute","instruction":{"command":"go"}}').ok


def test_large_check_output_is_drained_before_process_exit(repo, tmp_path):
    (repo/'noisy.py').write_text("print('x' * 300000)\n", encoding='utf-8')
    subprocess.run(['git','add','noisy.py'],cwd=repo,check=True,capture_output=True)
    subprocess.run(['git','commit','-m','noisy'],cwd=repo,check=True,capture_output=True)
    chrome=FakeChrome([{'action':'execute','instruction':'edit','reason':'test'},
                       {'action':'complete','instruction':'','reason':'checks passed'}])
    runner=ProjectLoopRunner(ProjectLoopStore(tmp_path/'s.json'),chrome,FakeCursor(),provider_timeout_s=10)
    prev=prepare_project(repo,'edit','pin','python noisy.py',allowed_paths=['app.py'])
    assert runner.run(prev,approved=True).state == 'complete'


def test_noncooperative_provider_times_out_without_late_completion(repo, tmp_path):
    gate=threading.Event()
    def blocking(_prompt, **_kwargs):
        gate.wait(20)
        return TurnResult(text='{"action":"complete"}',outcome='ok')
    chrome=FakeChrome([blocking])
    store=ProjectLoopStore(tmp_path/'tasks.json')
    sessions=SessionStore(tmp_path/'sessions.json')
    runner=ProjectLoopRunner(store,chrome,FakeCursor(),session_store=sessions,provider_timeout_s=5.05)
    started=time.monotonic()
    try:
        rec=runner.run(_preview(repo),approved=True)
        assert time.monotonic()-started < 9
        assert rec.state=='needs_user' and len(chrome.sent)==1
        assert sessions._data['chrome_operations']['chrome-pin-test']['state']=='uncertain'
    finally:
        gate.set()


def test_terminal_record_retains_operation_history_and_reports(repo, tmp_path):
    chrome=FakeChrome([{'action':'execute','instruction':'edit','reason':'test'},
                       {'action':'complete','instruction':'','reason':'good'}])
    store=ProjectLoopStore(tmp_path/'tasks.json')
    rec=ProjectLoopRunner(store,chrome,FakeCursor(),session_store=SessionStore(tmp_path/'sessions.json')).run(_preview(repo),approved=True)
    saved=ProjectLoopStore(tmp_path/'tasks.json').get(rec.id)
    assert saved.state=='complete'
    assert saved.pending_operation['status']=='ok'
    assert len(saved.chrome_operations)==2
    assert saved.cursor_session_id=='cur-1'
    reports=store.read_artifact(rec.id)['reports']
    assert {'Cursor','Checks','Changes'} <= {r['kind'] for r in reports}


@pytest.mark.skipif(os.name!='nt',reason='Windows official runtime discovery')
def test_execute_resolves_node_directly_instead_of_expanding_prompt_in_cmd(tmp_path, monkeypatch):
    from cli_dispatcher.providers.cursor_cli import find_agent_cmd
    install=tmp_path/'agent-install';version=install/'versions'/'2026.10.22-example';version.mkdir(parents=True)
    wrapper=install/'agent.cmd';wrapper.write_text('@echo off')
    (version/'node.exe').write_bytes(b'fixture')
    (version/'index.js').write_text('// fixture')
    backup=version.with_name(version.name+'.previous');backup.mkdir()
    (backup/'node.exe').write_bytes(b'backup');(backup/'index.js').write_text('// backup')
    monkeypatch.setenv('CURSOR_AGENT_PATH',str(wrapper))
    assert find_agent_cmd()==[str(version/'node.exe'),str(version/'index.js')]
    captured=[]
    def spawn(cmd,**kw):
        captured.append(cmd);proc=MagicMock();proc.stdout=iter([]);proc.stderr.read.return_value='';proc.wait.return_value=0;proc.poll.return_value=0;return proc
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.subprocess.Popen',spawn)
    monkeypatch.setattr('bridge.host_send_gate.assert_granted_submit', lambda payload: None)
    prompt='edit a quote \" and an ampersand & safely'
    CursorCliProvider(tmp_path).execute(prompt,session_id=None)
    assert captured[0][-1]==prompt and captured[0][0]==str(version/'node.exe')


@pytest.mark.parametrize("sample, expected", [
    (b"\x01\x02\x03\x04" * 40, True),
    ("Русский текст и эмодзи ✅\n".encode("utf-8"), False),
    ("Я".encode("utf-8") * 4095 + b"\xd0", False),
], ids=["controls", "unicode", "truncated-utf8"])
def test_binary_detection_unicode_and_controls(sample: bytes, expected: bool) -> None:
    from cli_dispatcher.project_context import _is_probably_binary
    assert _is_probably_binary(sample) is expected
