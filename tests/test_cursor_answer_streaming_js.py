"""Node DOM: answer-copy streaming must ignore linger human-message Stop."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from cli_dispatcher.cursor_answer_copy import _READ_ANSWER_JS

_HARNESS = r"""
function el(o) {
  const node = {
    nodeType: 1,
    tagName: (o.tag || 'DIV').toUpperCase(),
    innerText: o.text || '',
    className: o.cls || '',
    disabled: !!o.disabled,
    hidden: !!o.hidden,
    parentElement: o.parent || null,
    offsetWidth: o.w != null ? o.w : 100,
    offsetHeight: o.h != null ? o.h : 20,
    getClientRects: () => (o.zero ? [] : [{ width: 100, height: 20 }]),
    getBoundingClientRect: () => o.rect || { width: 100, height: 20, top: 10, left: 10, bottom: 30, right: 110 },
    matches: (sel) => {
      const cls = (node.className || '').toString();
      if (sel.includes('data-keep-alive-hidden') && cls.includes('data-keep-alive-hidden')) return true;
      return false;
    },
    getAttribute: (n) => {
      if (n === 'aria-label') return o.aria || null;
      if (n === 'aria-hidden') return o.ariaHidden || null;
      if (n === 'aria-disabled') return o.ariaDisabled || null;
      if (n === 'data-glass-agent-id') return o.glassId || null;
      if (n === 'data-sidebar-file-drop-editor-agent-id') return o.editorId || null;
      return null;
    },
    hasAttribute: (n) => {
      if (n === 'inert') return !!o.inert;
      if (n === 'aria-hidden') return o.ariaHidden === 'true';
      if (n === 'data-sidebar-file-drop-editor-agent-id') return !!o.editorId;
      return false;
    },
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
        if (sel.includes('ui-prompt-input-submit-button') && cls.includes('ui-prompt-input-submit-button')) return c;
        if (sel.includes('agent-panel-conversation-shell') && cls.includes('agent-panel-conversation-shell')) return c;
        if (sel === '.agent-panel' && cls.includes('agent-panel') && !cls.includes('conversation-shell')) return c;
        if (sel.includes('side-chat') && cls.includes('side-chat')) return c;
        c = c.parentElement;
      }
      return null;
    },
    querySelectorAll(sel) {
      return (node._kids || []).filter((k) => {
        if (sel === 'button') return k.tagName === 'BUTTON';
        if (sel.includes('[aria-label="Prompt"]')) return (k.getAttribute('aria-label') || '') === 'Prompt';
        if (sel.includes('data-message-role="assistant"')) return (k._role || '') === 'assistant';
        if (sel.includes('.agent-transcript-row-markdown')) return (k.className || '').includes('agent-transcript-row-markdown');
        return false;
      });
    },
    querySelector(sel) {
      return node.querySelectorAll(sel)[0] || null;
    },
  };
  if (o.parent) {
    o.parent._kids = o.parent._kids || [];
    o.parent._kids.push(node);
  }
  return node;
}
global.window = { innerHeight: 800, innerWidth: 1200 };
global.getComputedStyle = (e) => ({
  visibility: e._vis || 'visible',
  display: e._disp || 'block',
  opacity: e._op != null ? String(e._op) : '1',
});
"""


def _run(setup_js: str, pin: str = 'pin-a') -> dict:
    node = shutil.which('node')
    if not node:
        pytest.skip('Node required')
    script = _READ_ANSWER_JS.replace('PIN', json.dumps(pin), 1)
    code = _HARNESS + '\n' + setup_js + '\nconsole.log(JSON.stringify(' + script + '));'
    result = subprocess.run([node, '-e', code], text=True, capture_output=True, timeout=10)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


def test_linger_human_stop_ctrl_is_not_streaming():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell', glassId: 'pin-a' });
shell.getAttribute = (n) => n === 'data-glass-agent-id' ? 'pin-a' : null;
shell.matches = (sel) => sel.includes('agent-panel-conversation-shell');
const prompt = el({ aria: 'Prompt', editorId: 'pin-a', parent: shell, text: '' });
prompt.isContentEditable = true;
const slot = el({ cls: 'human-message-action-slot', parent: shell });
const linger = el({ tag: 'BUTTON', aria: 'Stop Ctrl+Shift+⌫', parent: slot });
const reply = el({ text: 'BRIDGE_AUTORETURN_OK_2711', cls: 'agent-transcript-row-markdown', parent: shell, _role: 'assistant' });
reply._role = 'assistant';
global.document = {
  querySelectorAll: (s) => {
    if (s.includes('agent-panel-conversation-shell') || s.includes('.agent-panel')) return [shell];
    return [];
  },
};
shell.querySelectorAll = (sel) => {
  if (sel === 'button') return [linger];
  if (sel.includes('[aria-label="Prompt"]')) return [prompt];
  if (sel.includes('data-message-role="assistant"') || sel.includes('data-role="assistant"')) return [reply];
  if (sel.includes('.agent-transcript-row-markdown')) return [reply];
  return [];
};
"""
    snap = _run(setup)
    assert snap['ok'] is True
    assert snap['streaming'] is False
    assert snap.get('sendReady') is False
    assert snap['last'] == 'BRIDGE_AUTORETURN_OK_2711'


def test_composer_stop_generation_is_streaming():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell', glassId: 'pin-a' });
shell.getAttribute = (n) => n === 'data-glass-agent-id' ? 'pin-a' : null;
shell.matches = (sel) => sel.includes('agent-panel-conversation-shell');
const promptWrap = el({ cls: 'ui-prompt-input agent-prompt-input-root', parent: shell });
const prompt = el({ aria: 'Prompt', editorId: 'pin-a', parent: promptWrap, text: '' });
prompt.isContentEditable = true;
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button', parent: promptWrap });
const reply = el({ text: 'partial…', cls: 'agent-transcript-row-markdown', parent: shell });
reply._role = 'assistant';
global.document = {
  querySelectorAll: (s) => {
    if (s.includes('agent-panel-conversation-shell') || s.includes('.agent-panel')) return [shell];
    return [];
  },
};
shell.querySelectorAll = (sel) => {
  if (sel === 'button') return [stop];
  if (sel.includes('[aria-label="Prompt"]')) return [prompt];
  if (sel.includes('data-message-role="assistant"') || sel.includes('data-role="assistant"')) return [reply];
  if (sel.includes('.agent-transcript-row-markdown')) return [reply];
  return [];
};
"""
    snap = _run(setup)
    assert snap['ok'] is True
    assert snap['streaming'] is True
    assert snap.get('sendReady') is False
    assert 'partial' in snap['last']


def test_stuck_stop_with_send_ready_reports_both():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell', glassId: 'pin-a' });
shell.getAttribute = (n) => n === 'data-glass-agent-id' ? 'pin-a' : null;
shell.matches = (sel) => sel.includes('agent-panel-conversation-shell');
const promptWrap = el({ cls: 'ui-prompt-input agent-prompt-input-root', parent: shell });
const prompt = el({ aria: 'Prompt', editorId: 'pin-a', parent: promptWrap, text: '' });
prompt.isContentEditable = true;
const stop = el({ tag: 'BUTTON', aria: 'Stop generation', cls: 'ui-prompt-input-submit-button', parent: promptWrap });
const send = el({ tag: 'BUTTON', aria: 'Send', cls: 'ui-prompt-input-submit-button', parent: promptWrap });
const reply = el({ text: 'DONE', cls: 'agent-transcript-row-markdown', parent: shell });
reply._role = 'assistant';
global.document = {
  querySelectorAll: (s) => {
    if (s.includes('agent-panel-conversation-shell') || s.includes('.agent-panel')) return [shell];
    return [];
  },
};
shell.querySelectorAll = (sel) => {
  if (sel === 'button') return [stop, send];
  if (sel.includes('[aria-label="Prompt"]')) return [prompt];
  if (sel.includes('data-message-role="assistant"') || sel.includes('data-role="assistant"')) return [reply];
  if (sel.includes('.agent-transcript-row-markdown')) return [reply];
  return [];
};
"""
    snap = _run(setup)
    assert snap['ok'] is True
    assert snap['streaming'] is True
    assert snap['sendReady'] is True
    assert snap['last'] == 'DONE'


def test_orphan_stop_outside_composer_is_idle():
    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell', glassId: 'pin-a' });
shell.getAttribute = (n) => n === 'data-glass-agent-id' ? 'pin-a' : null;
shell.matches = (sel) => sel.includes('agent-panel-conversation-shell');
const prompt = el({ aria: 'Prompt', editorId: 'pin-a', parent: shell, text: '' });
prompt.isContentEditable = true;
const orphan = el({ tag: 'BUTTON', aria: 'Stop generation', parent: shell });
const reply = el({ text: 'DONE', cls: 'agent-transcript-row-markdown', parent: shell });
reply._role = 'assistant';
global.document = {
  querySelectorAll: (s) => {
    if (s.includes('agent-panel-conversation-shell') || s.includes('.agent-panel')) return [shell];
    return [];
  },
};
shell.querySelectorAll = (sel) => {
  if (sel === 'button') return [orphan];
  if (sel.includes('[aria-label="Prompt"]')) return [prompt];
  if (sel.includes('data-message-role="assistant"') || sel.includes('data-role="assistant"')) return [reply];
  if (sel.includes('.agent-transcript-row-markdown')) return [reply];
  return [];
};
"""
    snap = _run(setup)
    assert snap['ok'] is True
    assert snap['streaming'] is False
    assert snap['last'] == 'DONE'
