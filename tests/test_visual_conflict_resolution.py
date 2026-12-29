"""B-IMG.5 proof: two extensions on one chat — the visual-less candidate is rejected,
the one carrying the PNG is accepted for the SAME response_id.

This is exactly the live failure (production extension sent first, without an image).
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from experiments.chrome_handoff.native_store import NativeStore

PIN = "0000c023-0000-4000-8000-00000000c023"
DOC = "a0000000-0000-4000-8000-000000000001"
RID = "f88c98e8-6176-402b-aa93-aff0b0200b28"
TEXT = "@bridge\ntarget: Codex\nvisual: bridge_final01\nОпиши макет\n@endbridge"


def _payload(lease: str, **extra) -> dict:
    now = int(time.time() * 1000)
    base = dict(kind="candidate", lease=lease, document_id=DOC, chat_id=PIN,
                response_id=RID, anchor_id="anchor-1", text=TEXT, complete=True,
                transition="streaming_to_complete", completed_at_ms=now - 500,
                detected_at_ms=now, sha256=hashlib.sha256(TEXT.encode()).hexdigest())
    base.update(extra)
    return base


def test_visual_less_candidate_rejected_then_visual_one_accepted(tmp_path: Path):
    store = NativeStore(tmp_path / "inbox.db", PIN)
    lease = store.receive({"kind": "hello", "chat_id": PIN, "document_id": DOC})["lease"]

    # 1) production extension (no capture code) sends first — must be refused.
    with pytest.raises(ValueError, match="visual_required"):
        store.receive(_payload(lease))

    # 2) nothing was recorded, so the same response_id is still free.
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    # 3) the test build (with capture) sends the same command WITH the PNG — accepted.
    png = tmp_path / "block.png"
    raw = bytearray(3000)
    raw[0:8] = b"\x89PNG\r\n\x1a\n"
    png.write_bytes(bytes(raw))
    out = store.receive(_payload(lease,
                                 visual_path=str(png),
                                 visual_sha256=hashlib.sha256(bytes(raw)).hexdigest()))
    assert out["ok"], out

    with store.connect() as db:
        row = db.execute("SELECT envelope FROM events").fetchone()
        envelope = row["envelope"]
    assert "visual_path" in envelope, "path reaches the Bridge"
