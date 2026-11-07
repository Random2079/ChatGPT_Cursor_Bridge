"""Durable send journal + engine integration (no CDP)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from bridge.adapters.base import AdapterSendUncertain, AgentRole
from bridge.adapters.simple_mock import SimpleMockAgent
from bridge.engine import BridgeEngine, BridgeState
from bridge.markers import SEND_MARKER
from bridge.safety import SafetyConfig
from bridge.send_journal import (
    JournalCorruption,
    JournalIOError,
    ManualOutcome,
    SendJournal,
    SendJournalBlocked,
    SendResult,
    set_journal_path,
)


class _UncertainOnFirstSend:
    """Records one paste_and_send then raises uncertain (CDP lost-result simulation)."""

    name = "Cursor"
    role = None
    sends = 0
    pinned_target_id = "TARGET-CURSOR-1"

    def __init__(self):
        self.sends = 0
        self.delivered = []

    def focus(self):
        return None

    def is_generating(self):
        return False

    def copy_last_response(self):
        raise AssertionError("must not read target")

    def paste_and_send(self, text: str) -> None:
        self.sends += 1
        self.delivered.append(text)  # recipient accepted it before CDP lost the reply
        raise AdapterSendUncertain("Promise was collected — refuse retry")

    def describe(self):
        return "uncertain-dst"


class _ChatGptSrc:
    name = "ChatGPT"
    role = None
    pinned_conversation_id = "conv-abc"
    pinned_target_id = "TARGET-CG-1"

    def focus(self):
        return None

    def is_generating(self):
        return False

    reads = 0

    def copy_last_response(self):
        self.reads += 1
        return f"test ping 1\n{SEND_MARKER}"

    def paste_and_send(self, text: str) -> None:
        raise AssertionError("source must not send")

    def describe(self):
        return "src"


def _engine(src, dst, journal_path: Path, **kwargs):
    journal = SendJournal.open(journal_path)
    kwargs.setdefault(
        "safety",
        SafetyConfig(max_relays=2, poll_interval_seconds=0.02, settle_seconds=0.01),
    )
    return BridgeEngine(src, dst, send_journal=journal, **kwargs)


def _wait_paused(eng: BridgeEngine, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while eng.state != BridgeState.PAUSED and time.monotonic() < deadline:
        time.sleep(0.03)
    assert eng.state == BridgeState.PAUSED


def test_uncertain_one_submit_then_blocked(isolated_send_journal):
    path = isolated_send_journal
    logs: list[tuple[str, str, str]] = []

    class Log:
        def log(self, who, kind, detail=""):
            logs.append((who, kind, detail))

    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    eng = _engine(src, dst, path, logger=Log())  # type: ignore[arg-type]
    eng.start()
    _wait_paused(eng)
    assert dst.sends == 1
    assert eng.relays == 0
    assert any(k == "SEND_UNCERTAIN" for _, k, _ in logs)
    assert not any(k == "OK" for _, k, _ in logs)

    eng.resume()
    time.sleep(0.15)
    eng.resume()
    time.sleep(0.15)
    assert dst.sends == 1

    journal = SendJournal.open(path)
    blocker = journal.find_blocking_operation()
    assert blocker is not None
    assert blocker.raw_source_response == f"test ping 1\n{SEND_MARKER}"
    assert blocker.send_payload == "test ping 1"
    assert blocker.source_message_id.startswith("synth-sha256:")
    assert blocker.source_identity and blocker.recipient_identity
    assert blocker.phase == "inflight" and blocker.result == "uncertain"
    assert dst.delivered == ["test ping 1"]
    assert src.reads == 1  # Resume did not consume the original source again.
    assert eng.relays == 0 and not any(k == "OK" for _, k, _ in logs)
    journal.close()

    eng.stop()
    eng.join(2)


def test_stop_join_start_same_engine_still_blocked(isolated_send_journal):
    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    eng = _engine(src, dst, isolated_send_journal)
    eng.start()
    _wait_paused(eng)
    eng.stop("test")
    eng.join(2)
    eng.start()  # Same Engine object, not merely a new instance with the same adapters.
    _wait_paused(eng)
    assert dst.sends == 1 and src.reads == 1
    eng.stop()
    eng.join(2)


def test_fresh_engine_same_journal(isolated_send_journal):
    path = isolated_send_journal
    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    eng = _engine(src, dst, path)
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)

    src2, dst2 = _ChatGptSrc(), _UncertainOnFirstSend()
    eng2 = _engine(src2, dst2, path)
    eng2.start()
    _wait_paused(eng2)
    assert dst2.sends == 0
    eng2.stop()
    eng2.join(2)


def test_subprocess_fresh_python_blocks(isolated_send_journal):
    path = isolated_send_journal
    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    eng = _engine(src, dst, path)
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    assert dst.sends == 1

    root = Path(__file__).resolve().parents[1]
    script = """
import sys
import time
from pathlib import Path
root = Path(r"%s")
sys.path.insert(0, str(root))
from bridge.engine import BridgeEngine, BridgeState
from bridge.safety import SafetyConfig
from tests.test_send_journal import _ChatGptSrc, _UncertainOnFirstSend

path = Path(r"%s")
dst = _UncertainOnFirstSend()
eng = BridgeEngine(_ChatGptSrc(), dst, safety=SafetyConfig(poll_interval_seconds=0.02, settle_seconds=0.01))
eng.start()
deadline = time.monotonic() + 5
while eng.state != BridgeState.PAUSED and time.monotonic() < deadline:
    time.sleep(0.05)
print("sends", dst.sends, "state", eng.state.name)
eng.stop()
""" % (root.as_posix(), path.as_posix())

    env = {**os.environ, "BRIDGE_SEND_JOURNAL_PATH": str(path)}
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert "sends 0" in proc.stdout


@pytest.mark.parametrize("outcome", list(ManualOutcome))
def test_manual_resolve_abandoned_no_resend(isolated_send_journal, outcome):
    path = isolated_send_journal
    logs2: list[tuple[str, str, str]] = []

    class Log:
        def log(self, who, kind, detail=""):
            logs2.append((who, kind, detail))

    eng = _engine(_ChatGptSrc(), _UncertainOnFirstSend(), path)
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)

    journal = SendJournal.open(path)
    op = journal.find_blocking_operation()
    assert op is not None
    journal.manual_resolve(op.operation_id, outcome, "operator inspected, no retry")
    assert journal.find_blocking_operation() is None
    journal.close()

    dst3 = _UncertainOnFirstSend()
    eng2 = _engine(_ChatGptSrc(), dst3, path, logger=Log())  # type: ignore[arg-type]
    eng2.start()
    _wait_paused(eng2)
    assert dst3.sends == 0
    assert any(k == "SEND_BLOCKED" for _, k, _ in logs2)
    eng2.stop()
    eng2.join(2)


def test_cli_resolve_no_send(isolated_send_journal):
    path = isolated_send_journal
    eng = _engine(_ChatGptSrc(), _UncertainOnFirstSend(), path)
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)

    journal = SendJournal.open(path)
    op = journal.find_blocking_operation()
    assert op is not None
    journal.close()

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "bridge.send_journal",
            "resolve",
            op.operation_id,
            "--outcome",
            "abandoned",
            "--note",
            "manual only",
        ],
        cwd=str(Path(__file__).resolve().parents[1]),
        env={**os.environ, "BRIDGE_SEND_JOURNAL_PATH": str(path)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr


def test_successful_relay_still_works(isolated_send_journal):
    path = isolated_send_journal
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[f"pong {SEND_MARKER}"], seed=f"ping {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"back {SEND_MARKER}"], delay=0.05)
    eng = _engine(
        a,
        b,
        path,
        safety=SafetyConfig(max_relays=1, poll_interval_seconds=0.02, settle_seconds=0.02, generate_timeout_seconds=3),
    )
    eng.start()
    deadline = time.monotonic() + 4
    while eng.relays < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    eng.stop()
    eng.join(2)
    assert eng.relays == 1
    journal = SendJournal.open(path)
    rows = journal.inspect_operations()
    assert any(r.result == SendResult.OK.value for r in rows)
    assert journal.find_blocking_operation() is None
    journal.close()


def test_fg_pause_before_send_no_journal_block(isolated_send_journal):
    from bridge.logging_util import BridgeLogger

    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"ping {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"pong {SEND_MARKER}"], delay=0.05)
    lines: list[str] = []
    eng = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(max_relays=2, settle_seconds=0.02, poll_interval_seconds=0.02, generate_timeout_seconds=3),
        logger=BridgeLogger(on_line=lines.append),
        send_journal=SendJournal.open(isolated_send_journal),
        on_fg_check=lambda step: eng.pause() if step.startswith("before_send") else None,
    )
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    assert "SKIP_SEND" in "\n".join(lines)
    journal = SendJournal.open(isolated_send_journal)
    assert journal.find_blocking_operation() is None
    journal.close()


def test_corrupt_journal_fail_closed(isolated_send_journal, tmp_path):
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(b"not a database")
    set_journal_path(bad)
    with pytest.raises(JournalCorruption):
        SendJournal.open(bad)


def test_concurrent_begin_send_one_wins(isolated_send_journal):
    path = isolated_send_journal
    journal_a = SendJournal.open(path)
    journal_b = SendJournal.open(path)

    class A:
        name = "A"
        pinned_target_id = "t1"

        def describe(self):
            return "a"

    class B:
        name = "B"
        pinned_target_id = "t2"

        def describe(self):
            return "b"

    results: list[str] = []
    errors: list[Exception] = []

    def worker(journal: SendJournal, tag: str) -> None:
        try:
            op = journal.begin_send(
                source=A(),
                recipient=B(),
                raw_source_response=f"raw-{tag}",
                send_payload=f"payload-{tag}",
            )
            results.append(op)
            time.sleep(0.05)
            journal.complete_success(op)
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=worker, args=(journal_a, "1"))
    t2 = threading.Thread(target=worker, args=(journal_b, "2"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert len(results) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], SendJournalBlocked)
    journal_a.close()
    journal_b.close()


def test_crash_inflight_reconciled_to_unresolved(isolated_send_journal):
    # A real separate process exits without completing its durable operation.
    script = """
import os, sys
sys.path.insert(0, 'tests')
from test_send_journal import _ChatGptSrc, _UncertainOnFirstSend
from bridge.send_journal import SendJournal
j = SendJournal.open()
j.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response='x', send_payload='y')
os._exit(23)
"""
    proc = subprocess.run([sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "BRIDGE_SEND_JOURNAL_PATH": str(isolated_send_journal)},
        capture_output=True, text=True, timeout=15)
    assert proc.returncode == 23, proc.stderr
    journal = SendJournal.open(isolated_send_journal)
    rec = journal.find_blocking_operation()
    assert rec is not None and rec.result == SendResult.UNCERTAIN.value
    assert rec.raw_source_response == 'x' and rec.send_payload == 'y'
    journal.manual_resolve(rec.operation_id, ManualOutcome.ABANDONED, 'owner exited, checked manually')
    journal.close()
