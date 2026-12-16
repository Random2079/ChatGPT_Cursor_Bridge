"""Cursor click guard: normalize ProseMirror quirks; don't miss remounted Prompt."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
import html

import pytest

from bridge.adapters.cdp_cursor import _CLICK_SEND_JS, _INSERT_JS_TMPL


def _node_run(harness: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    # A cold jsdom startup can take over 10s on the Windows test host.
    # This deadline bounds the offline subprocess, not the composer guard.
    proc = subprocess.run([node, "-e", harness], text=True, capture_output=True, timeout=30)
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


def _paragraph_guard(expected, markup):
    jsdom=str(Path(__file__).resolve().parents[1]/'desktop_ui'/'node_modules'/'jsdom')
    harness=r'''
const {JSDOM}=require(%s);
const d=new JSDOM('<div aria-label="Prompt" class="tiptap ProseMirror">'+%s+'</div><button aria-label="Send Now">Send</button>');
global.document=d.window.document;
const prompt=document.querySelector('[aria-label="Prompt"]');
Object.defineProperty(prompt,'offsetWidth',{get:()=>100});
Object.defineProperty(prompt,'innerText',{get:()=>%s.replace(/\n\n/g,'\n\n\n\n\n')});
let clicks=0;document.querySelector('button').onclick=()=>clicks++;
try { const result=%s;console.log(JSON.stringify({result,clicks})); }
catch(e){console.log(JSON.stringify({error:e.message,clicks}));}
''' % (json.dumps(jsdom),json.dumps(markup),json.dumps(expected),_click_js(expected))
    return _node_run(harness)


def test_prosemirror_paragraph_spacing_matches_model_without_collapsing_blanks():
    payload='\nBridge test\n\nRecipient: Test\n\nKeep\n\n\nall blank lines\n'
    markup=''.join('<p>'+ (html.escape(line) if line else '<br class="ProseMirror-trailingBreak">')+'</p>' for line in payload.split('\n'))
    out=_paragraph_guard(payload,markup)
    assert out['result']['ok'] and out['clicks']==1


def test_exact_616_character_failure_uses_shared_model_reader_not_visual_spacing():
    fixture=json.loads((Path(__file__).parent/'fixtures'/'cursor_prosemirror_616.json').read_text('utf-8'))
    expected=fixture['expected']
    assert len(expected)==616 and fixture['html'].count('<p ')==18
    # Recorded DOM, including initial empty P and alternating empty paragraphs.
    # _paragraph_guard reproduces the old visual 2 LF -> 5 LF expansion.
    out=_paragraph_guard(expected,fixture['html'])
    assert out['result']['ok'] and out['clicks']==1  # artificial DOM only
    from bridge.adapters.cdp_cursor import _CURSOR_COMPOSER_HELPERS
    assert _CURSOR_COMPOSER_HELPERS in _CLICK_SEND_JS
    assert _CURSOR_COMPOSER_HELPERS in _INSERT_JS_TMPL.format(text=json.dumps(expected))
    changed=fixture['html'].replace('BRIDGE_HANDOFF_OK','BRIDGE_HANDOFF_CHANGED')
    out=_paragraph_guard(expected,changed)
    assert not out['result']['ok'] and not out['clicks']


def test_pinned_click_never_uses_another_panels_prompt_or_send_button():
    jsdom=str(Path(__file__).resolve().parents[1]/'desktop_ui'/'node_modules'/'jsdom')
    script=_click_js('approved task').replace('const cursorPromptPin = null;','const cursorPromptPin = "selected";',1)
    harness=r'''
const {JSDOM}=require(%s);
const d=new JSDOM('<div class="agent-panel-conversation-shell" data-glass-agent-id="other"><div aria-label="Prompt">approved task</div><button aria-label="Send Now">Other</button></div><div class="agent-panel-conversation-shell" data-glass-agent-id="selected"><div aria-label="Prompt">approved task</div><button aria-label="Send Now">Selected</button></div>');
global.document=d.window.document;
Object.defineProperty(d.window.HTMLElement.prototype,'offsetWidth',{get:()=>100});
Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent;}});
let other=0,selected=0;const buttons=document.querySelectorAll('button');buttons[0].onclick=()=>other++;buttons[1].onclick=()=>selected++;
const result=%s;console.log(JSON.stringify({result,other,selected}));
'''%(json.dumps(jsdom),script)
    out=_node_run(harness)
    assert out['result']['clicked'] and out['selected']==1 and out['other']==0


def test_click_refuses_when_owning_panel_absent_from_dom():
    """A backgrounded agent panel Cursor evicted from the DOM must never fall back to
    another chat's composer: refuse with panel_absent_from_dom and click nothing."""
    jsdom=str(Path(__file__).resolve().parents[1]/'desktop_ui'/'node_modules'/'jsdom')
    script=_click_js('approved task').replace('const cursorPromptPin = null;','const cursorPromptPin = "selected";',1)
    harness=r'''
const {JSDOM}=require(%s);
const d=new JSDOM('<div class="agent-panel-conversation-shell" data-glass-agent-id="other"><div aria-label="Prompt">approved task</div><button aria-label="Send Now">Other</button></div>');
global.document=d.window.document;
Object.defineProperty(d.window.HTMLElement.prototype,'offsetWidth',{get:()=>100});
Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent;}});
let other=0;document.querySelector('button').onclick=()=>other++;
const result=%s;console.log(JSON.stringify({result,other}));
'''%(json.dumps(jsdom),script)
    out=_node_run(harness)
    assert out['result']['reason']=='panel_absent_from_dom' and not out['result']['clicked'] and out['other']==0


def test_click_sends_to_background_panel_without_foreground_visibility():
    """The owning pin panel is present but hidden (no layout, like a background agent).
    The click must still reach its own Send button by pin + exact text."""
    jsdom=str(Path(__file__).resolve().parents[1]/'desktop_ui'/'node_modules'/'jsdom')
    script=_click_js('approved task').replace('const cursorPromptPin = null;','const cursorPromptPin = "selected";',1)
    harness=r'''
const {JSDOM}=require(%s);
const d=new JSDOM('<div class="agent-panel-conversation-shell" data-glass-agent-id="selected" style="display:none"><div aria-label="Prompt">approved task</div><button aria-label="Send message">Send</button></div>');
global.document=d.window.document;
Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent;}});
let selected=0;document.querySelector('button').onclick=()=>selected++;
const result=%s;console.log(JSON.stringify({result,selected}));
'''%(json.dumps(jsdom),script)
    out=_node_run(harness)
    assert out['result']['clicked'] and out['result']['ok'] and out['selected']==1


@pytest.mark.parametrize('markup',[
    '<p>first</p><p></p><p>second</p>',  # real extra paragraph must not be normalized away
    '<p>first</p><p>changed</p>',
    '<p>first</p><p> second</p>',  # significant internal space
])
def test_prosemirror_real_content_change_still_refuses_send(markup):
    out=_paragraph_guard('first\nsecond',markup)
    assert not out['result']['ok'] and out['clicks']==0
    assert out['result']['reason']=='composer_changed_before_click'


def test_prosemirror_hard_break_and_inline_text_are_preserved():
    out=_paragraph_guard('first\nsecond\nthird','<p><strong>first</strong><br>second<br class="ProseMirror-trailingBreak"></p><p>third</p>')
    assert out['result']['ok'] and out['clicks']==1


def test_plain_text_insert_fallback_in_prosemirror_keeps_exact_lines():
    out=_paragraph_guard('first\n\nsecond','first\n\nsecond')
    assert out['result']['ok'] and out['clicks']==1


def test_unknown_rich_editor_structure_fails_closed():
    out=_paragraph_guard('first','<p>first<span contenteditable="false">attachment</span></p>')
    assert out['error']=='cursor_composer_structure_unverified' and out['clicks']==0
