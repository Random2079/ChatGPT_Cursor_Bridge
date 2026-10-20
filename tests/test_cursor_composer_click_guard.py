"""Cursor click guard: normalize ProseMirror quirks; don't miss remounted Prompt."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from bridge.adapters.cdp_cursor import _CLICK_SEND_JS, _INSERT_JS_TMPL


def _node_run(harness: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    proc = subprocess.run([node, "-e", harness], text=True, capture_output=True, timeout=10)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return json.loads(proc.stdout)


def _click_js(expected: str) -> str:
    return _CLICK_SEND_JS.replace(
        "const expected = null;",
        f"const expected = {json.dumps(expected)};",
        1,
    )


def test_click_accepts_same_payload_with_zwsp_and_nbsp():
    """Live false positive: Composer still holds our text but innerText gains ZWSP/NBSP."""
    payload = "test ping live-r2-20261020"
    dirty = "\u200b" + payload.replace(" ", "\u00a0") + "\n\u200b"
    js = _click_js(payload)
    harness = r"""
let clicked = false;
const prompt = {
  innerText: %s,
  className: '',
  tagName: 'DIV',
  offsetWidth: 100,
  offsetHeight: 20,
  dispatchEvent() { return true; },
};
const sendBtn = {
  disabled: false,
  getAttribute(n) { return n === 'aria-label' ? 'Send Now' : null; },
  click() { clicked = true; },
};
global.document = {
  querySelectorAll(sel) {
    if (sel === '[aria-label="Prompt"]') return [prompt];
    if (sel === 'button') return [sendBtn];
    return [];
  },
  querySelector(sel) {
    if (sel === 'button[aria-label="Send Now"]') return sendBtn;
    return null;
  },
};
const result = %s;
console.log(JSON.stringify({ result, clicked }));
""" % (json.dumps(dirty), js)
    out = _node_run(harness)
    assert out["result"]["ok"] and out["result"]["clicked"] and out["clicked"]


def test_click_picks_matching_prompt_when_first_is_empty():
    """After remount, query order may put an empty Prompt ahead of ours."""
    payload = "test ping live-r2-20261020"
    js = _click_js(payload)
    harness = r"""
let clicked = false;
const empty = { innerText: '', className: '', tagName: 'DIV', offsetWidth: 100, offsetHeight: 20,
  dispatchEvent() { throw new Error('must use matching prompt'); } };
const ours = { innerText: %s, className: '', tagName: 'DIV', offsetWidth: 100, offsetHeight: 20,
  dispatchEvent() { return true; } };
const sendBtn = {
  disabled: false,
  getAttribute(n) { return n === 'aria-label' ? 'Send Now' : null; },
  click() { clicked = true; },
};
global.document = {
  querySelectorAll(sel) {
    if (sel === '[aria-label="Prompt"]') return [empty, ours];
    if (sel === 'button') return [sendBtn];
    return [];
  },
  querySelector(sel) {
    if (sel === 'button[aria-label="Send Now"]') return sendBtn;
    return null;
  },
};
const result = %s;
console.log(JSON.stringify({ result, clicked }));
""" % (json.dumps(payload), js)
    out = _node_run(harness)
    assert out["result"]["ok"] and out["clicked"]


def test_click_still_refuses_foreign_or_cleared_composer():
    js = _click_js("outbound")
    for draft in ("foreign text", ""):
        harness = r"""
const prompt = { innerText: %s, className: '', offsetWidth: 100, offsetHeight: 20 };
global.document = {
  querySelectorAll() { return [prompt]; },
  querySelector() { throw new Error('must not seek send'); },
};
console.log(JSON.stringify(%s));
""" % (json.dumps(draft), js)
        out = _node_run(harness)
        assert not out["ok"] and not out["clicked"]
        assert out["reason"] == "composer_changed_before_click"


def test_insert_skips_draft_prompt_and_uses_empty_sibling():
    js = _INSERT_JS_TMPL.format(text=json.dumps("outbound only"))
    harness = r"""
let focused = null;
const draft = {
  innerText: 'leftover', className: '', tagName: 'DIV', offsetWidth: 100, offsetHeight: 20,
  focus() { throw new Error('must not focus draft prompt'); },
};
const empty = {
  innerText: '', value: '', className: '', tagName: 'DIV', offsetWidth: 100, offsetHeight: 20,
  focus() { focused = 'empty'; },
};
global.document = {
  querySelectorAll(sel) {
    if (sel === '[aria-label="Prompt"]') return [draft, empty];
    return [];
  },
  querySelector() { return null; },
  execCommand(cmd, _b, value) {
    if (cmd === 'insertText') { empty.innerText = value; return true; }
    if (cmd === 'selectAll') return true;
    return false;
  },
};
const result = %s;
console.log(JSON.stringify({ result, focused, empty: empty.innerText, draft: draft.innerText }));
""" % js
    out = _node_run(harness)
    assert out["result"]["ok"] and out["focused"] == "empty"
    assert out["empty"] == "outbound only" and out["draft"] == "leftover"
