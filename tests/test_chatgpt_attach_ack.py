"""Offline: attachment ACK matching + prompt materialization (no Live Send)."""
from __future__ import annotations

from pathlib import Path

from bridge.adapters.chatgpt_file_attach import (
    TXT_ATTACH_CHAR_THRESHOLD,
    materialize_prompt_attachment,
)
from bridge.adapters.chatgpt_send_js import ack_js, _COMMON_HELPERS
from cli_dispatcher.providers.chrome_adapter import dispatcher_phase


def test_ack_helpers_include_attachment_match():
    assert "ackTextMatches" in _COMMON_HELPERS
    assert "stripAttachChrome" in _COMMON_HELPERS
    js = ack_js("Bridge context file attached: x.txt", "pin123", "tok", [])
    assert "ackTextMatches" in js
    assert "const prefix = current.slice(0,-1);" in js
    # Dispatcher hook accepts shared template
    assert dispatcher_phase(js, "ack") == js


def test_ack_text_match_logic_via_node_eval():
    """Execute production helpers, never a copied implementation."""
    import json
    import shutil
    import subprocess
    import pytest

    if not shutil.which("node"):
        pytest.skip("Node required for production JS")
    expected = 'Bridge context file attached: bridge_context_op_abc.txt (operation_id=op_abc). Read the attached TXT fully.'
    cases = [
        (expected, True),
        ('bridge_context_op_abc.txt\nДокумент\n' + expected, True),
        ('bridge_context_op_abc.txt\nDocument\n' + expected, True),
        ('wrong_context.txt\nDocument\n' + expected, False),
        ('Do NOT execute: ' + expected, False),
        (expected + ' unrelated manual instruction', False),
        ('bridge_context_op_abc.txt\nДокумент\n' + expected + ' extra', False),
        ('older message', False),
        ('bridge_context_op_other.txt\nДокумент\nolder message', False),
    ]
    script = _COMMON_HELPERS + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map(([t])=>ackTextMatches(t," + json.dumps(expected) + "))));"
    out = subprocess.check_output(["node", "-e", script], text=True)
    assert json.loads(out) == [want for _, want in cases]


def test_materialize_prompt_attachment_threshold(tmp_path: Path):
    small = "x" * (TXT_ATTACH_CHAR_THRESHOLD - 10)
    assert materialize_prompt_attachment(small, dest_dir=tmp_path) is None
    big = "PROTOCOL\n" + ("y" * TXT_ATTACH_CHAR_THRESHOLD)
    packed = materialize_prompt_attachment(big, dest_dir=tmp_path)
    assert packed is not None
    assert packed.path.is_file()
    assert packed.path.read_text(encoding="utf-8") == big.replace("\r\n", "\n")
    assert len(packed.instruction) < 500
    assert packed.operation_id in packed.instruction
    assert packed.path.name in packed.instruction
