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
    """Pure JS snippet mirroring helpers — filename chrome must not break ACK."""
    import shutil
    import subprocess

    if not shutil.which("node"):
        return
    script = r"""
const forAckText = (s) => String(s || '')
  .replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  .replace(/```[\w-]*\n?/g, '').replace(/```/g, '').replace(/`/g, '')
  .replace(/\s+/g, ' ')
  .trim();
const stripAttachChrome = (s) => String(s || '')
  .replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  .replace(/^[^\n]+\.(txt|md|pdf|docx?|json|csv)\s*\n(?:Документ|Document|File)?\s*\n?/i, '')
  .trim();
const ackTextMatches = (got, expected) => {
  const e = forAckText(expected);
  if (!e) return false;
  const gRaw = forAckText(got);
  const gStrip = forAckText(stripAttachChrome(got));
  if (gRaw === e || gStrip === e) return true;
  if (gStrip.includes(e) || gRaw.includes(e)) return true;
  return false;
};
const expected = 'Bridge context file attached: bridge_context_op_abc.txt (operation_id=op_abc). Read the attached TXT fully.';
const got = 'bridge_context_op_abc.txt\nДокумент\n' + expected;
const old = 'some older message without the instruction';
console.log(JSON.stringify({
  match: ackTextMatches(got, expected),
  noOld: !ackTextMatches(old, expected),
  exact: ackTextMatches(expected, expected),
}));
"""
    out = subprocess.check_output(["node", "-e", script], text=True)
    data = __import__("json").loads(out)
    assert data["match"] is True
    assert data["noOld"] is True
    assert data["exact"] is True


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
