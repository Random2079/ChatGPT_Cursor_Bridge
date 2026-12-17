"""B-IMG.5: native store accepts optional visual fields; text-only shape unchanged."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from experiments.chrome_handoff.native_store import NativeStore

PIN = "6b1d7070-19d0-83ed-9908-1c422fded74b"
DOC = "a0000000-0000-4000-8000-000000000001"


def _store(tmp_path: Path) -> NativeStore:
    return NativeStore(tmp_path / "inbox.db", PIN)


def _hello(store: NativeStore) -> str:
    out = store.receive({"kind": "hello", "chat_id": PIN, "document_id": DOC})
    assert out["ok"], out
    return out["lease"]


def _payload(lease: str, text: str, **extra) -> dict:
    now = int(time.time() * 1000)
    base = dict(kind="candidate", lease=lease, document_id=DOC, chat_id=PIN,
                response_id="resp-1", anchor_id="anchor-1", text=text,
                complete=True, transition="streaming_to_complete",
                completed_at_ms=now - 500, detected_at_ms=now,
                sha256=hashlib.sha256(text.encode()).hexdigest())
    base.update(extra)
    return base


TEXT = "@bridge\ntarget: Codex\nПростое задание\n@endbridge"
VISUAL = "@bridge\ntarget: Codex\nvisual: dash\nОпиши макет\n@endbridge"


def test_text_only_candidate_still_accepted(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    out = store.receive(_payload(lease, TEXT))
    assert out["ok"], out


def test_visual_candidate_with_path_accepted(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    sha = "a" * 64
    out = store.receive(_payload(lease, VISUAL,
                                 visual_path="C:\\Users\\Home\\Downloads\\bridge-visual\\x.png",
                                 visual_sha256=sha))
    assert out["ok"], out


def test_visual_path_rejected_when_not_png(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    with pytest.raises(ValueError, match="invalid_visual_path"):
        store.receive(_payload(lease, VISUAL, visual_path="C:\\tmp\\x.txt",
                               visual_sha256="a" * 64))


def test_visual_sha_required_when_path_present(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    with pytest.raises(ValueError, match="invalid_visual_sha"):
        store.receive(_payload(lease, VISUAL,
                               visual_path="C:\\tmp\\x.png", visual_sha256="short"))


def test_visual_sha_without_path_rejected(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    with pytest.raises(ValueError, match="visual_sha_without_path"):
        store.receive(_payload(lease, VISUAL, visual_sha256="a" * 64))


def test_visual_command_without_path_is_refused(tmp_path: Path):
    """A command that asks for a visual must never be recorded as text-only."""
    store = _store(tmp_path)
    lease = _hello(store)
    with pytest.raises(ValueError, match="visual_required"):
        store.receive(_payload(lease, VISUAL))


def test_text_command_without_visual_still_accepted(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    assert store.receive(_payload(lease, TEXT))["ok"]


def test_visual_path_must_be_absolute(tmp_path: Path):
    store = _store(tmp_path)
    lease = _hello(store)
    with pytest.raises(ValueError, match="invalid_visual_path"):
        store.receive(_payload(lease, VISUAL, visual_path="relative/x.png",
                               visual_sha256="a" * 64))
