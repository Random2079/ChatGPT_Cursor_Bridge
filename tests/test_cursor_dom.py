"""Execute Cursor snapshot JS against DOM-shaped fixtures (Node)."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from bridge.adapters.cdp_cursor import _READ_JS

_HARNESS = r"""
function el(o) {
  const node = {
    nodeType: 1,
    tagName: (o.tag || 'DIV').toUpperCase(),
    innerText: o.text || '',
    className: o.cls || '',
    disabled: !!o.disabled,
    parentElement: o.parent || null,
    offsetWidth: o.w != null ? o.w : 100,
    offsetHeight: o.h != null ? o.h : 20,
    getBoundingClientRect: () => o.rect || { width: 100, height: 20, top: 10, left: 10, bottom: 30, right: 110 },
    getAttribute: (n) => {
      if (n === 'aria-label') return o.aria || '';
      if (n === 'aria-hidden') return o.ariaHidden || null;
      if (n === 'aria-disabled') return o.ariaDisabled || null;
      return null;
    },
    hasAttribute: (n) => n === 'inert' ? !!o.inert : (n === 'aria-hidden' && o.ariaHidden === 'true'),
    contains(other) {
      let c = other;
      while (c) {
        if (c === node) return true;
        c = c.parentElement;
      }
      return false;
    },
    closest(sel) {
      let c = node;
      while (c) {
        const cls = (c.className || '').toString();
        if (sel.includes('human-message-action-slot') && cls.includes('human-message-action-slot')) return c;
        if (sel.includes('composer-human-message') && cls.includes('composer-human-message')) return c;
        if (sel.includes('human-message-with-todos') && cls.includes('human-message-with-todos')) return c;
        if (sel.includes('ui-prompt-input') && cls.includes('ui-prompt-input')) return c;
        if (sel.includes('agent-prompt-input-root') && cls.includes('agent-prompt-input-root')) return c;
        if (sel.includes('agent-panel-conversation-shell') && cls.includes('agent-panel-conversation-shell')) return c;
        if (sel.includes('agent-panel') && cls.includes('agent-panel')) return c;
        c = c.parentElement;
      }
      return null;
    },
  };
  return node;
}
global.window = { innerHeight: 800, innerWidth: 1200 };
global.getComputedStyle = (e) => ({
  visibility: e._vis || 'visible',
  display: e._disp || 'block',
  opacity: e._op != null ? String(e._op) : '1',
});
"""


def _run_snap(setup_js: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to execute DOM snapshot JS")
    code = _HARNESS + "\n" + setup_js + "\nconsole.log(JSON.stringify(" + _READ_JS + "));"
    result = subprocess.run(
        [node, "-e", code],
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


def test_visible_stop_generation_in_prompt_means_busy():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const promptWrap = el({ cls: 'ui-prompt-input agent-prompt-input-root', parent: shell, aria: 'Prompt' });
promptWrap.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button', parent: promptWrap });
const reply = el({ text: 'BRIDGE_READY', cls: 'agent-transcript-row-markdown', parent: shell });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [promptWrap];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is True
    assert snap["visibleStopCount"] >= 1
    assert snap["last"] == "BRIDGE_READY"


def test_human_message_stop_ctrl_ignored_when_idle():
    """Stale Stop Ctrl+… in human-message-action-slot must NOT mark BUSY."""
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: shell, aria: 'Prompt' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const slot = el({ cls: 'human-message-action-slot composer-human-message', parent: shell });
const stop = el({ tag: 'BUTTON', aria: 'Stop Ctrl+Shift+⌫', parent: slot });
const reply = el({ text: 'test pong 1 [[BRIDGE:SEND]]', cls: 'agent-transcript-row-markdown', parent: shell });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is False
    assert snap["visibleStopCount"] == 0
    assert "test pong 1" in snap["last"]


def test_stop_with_ancestor_opacity_zero_is_idle():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: shell, aria: 'Prompt' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const hidden = el({ cls: 'ui-prompt-input', parent: shell });
hidden._op = 0;
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', parent: hidden });
const reply = el({ text: 'BRIDGE_READY', cls: 'agent-transcript-row-markdown', parent: shell });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is False
    assert snap["visibleStopCount"] == 0


def test_offscreen_stop_is_idle():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: shell, aria: 'Prompt' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const stop = el({
  tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button', parent: prompt,
  rect: { width: 40, height: 40, top: -200, left: 10, bottom: -160, right: 50 }
});
const reply = el({ text: 'BRIDGE_READY', cls: 'agent-transcript-row-markdown', parent: shell });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is False


def test_stop_outside_active_shell_ignored():
    """Stop in another agent panel must not busy the active Prompt shell."""
    setup = r"""
const active = el({ cls: 'agent-panel-conversation-shell' });
const other = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: active, aria: 'Prompt' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const otherPrompt = el({ cls: 'ui-prompt-input', parent: other });
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button', parent: otherPrompt });
const reply = el({ text: 'BRIDGE_READY', cls: 'agent-transcript-row-markdown', parent: active });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: el({}),
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is False
    assert snap["visibleStopCount"] == 0


def test_stop_generation_not_in_composer_ignored():
    """Orphan Stop generation in transcript/shell (not composer) → IDLE."""
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: shell, aria: 'Prompt' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', parent: shell });
const reply = el({ text: 'test pong 1 [[BRIDGE:SEND]]', cls: 'agent-transcript-row-markdown', parent: shell });
global.document = {
  title: 'Cursor',
  documentElement: { clientHeight: 800, clientWidth: 1200 },
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    return [];
  }
};
"""
    snap = _run_snap(setup)
    assert snap["streaming"] is False
    assert snap["visibleStopCount"] == 0


@pytest.mark.parametrize("stop_visible", [False, True])
def test_transcript_reply_excludes_model_picker_and_hidden_stop(stop_visible):
    """Legacy fixture: zero-size stop vs visible Stop generation."""
    setup = f"""
const reply = el({{ text: 'BRIDGE_READY', cls: 'agent-transcript-row-markdown' }});
const model = el({{ text: 'Grok 4.7 High', cls: 'markdown-root' }});
const stop = el({{
  tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button',
  w: {100 if stop_visible else 0}, h: {20 if stop_visible else 0},
  rect: {{ width: {100 if stop_visible else 0}, height: {20 if stop_visible else 0}, top: 10, left: 10, bottom: 30, right: 110 }}
}});
const prompt = el({{ cls: 'ui-prompt-input', aria: 'Prompt' }});
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
stop.closest = (sel) => (sel.includes('ui-prompt-input') ? prompt : null);
prompt.contains = (x) => x === stop;
const shell = el({{ cls: 'agent-panel-conversation-shell' }});
prompt.parentElement = shell;
stop.parentElement = prompt;
reply.parentElement = shell;
global.document = {{
  title: 'Cursor',
  documentElement: {{ clientHeight: 800, clientWidth: 1200 }},
  body: shell,
  querySelector: () => null,
  querySelectorAll: (s) => {{
    if (s === 'button') return [stop];
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === '.agent-transcript-row-markdown') return [reply];
    if (s.includes('class*=')) return [reply, model];
    return [];
  }}
}};
"""
    snap = _run_snap(setup)
    assert snap["last"] == "BRIDGE_READY"
    assert snap["streaming"] is stop_visible
    assert snap["visibleStopCount"] == int(stop_visible)
