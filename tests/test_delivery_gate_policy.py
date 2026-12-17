"""B-DIAG.3 C+A: the user's own send gates Bridge delivery.

Contract:
  C — a trusted (isTrusted) user Send is captured at the gesture, before ChatGPT
      clears the composer. Bridge's own programmatic element.click() is never
      trusted, so it cannot arm the gate (no self-deadlock).
  A — after that capture, delivery waits for the submitted user turn after the
      old chat tail and for ChatGPT to finish it (no streaming, composer empty).
      No timers. DOM behavior is exercised in test_extension_return.cjs.

While the gate is armed the result stays in the queue: it must map to a held_*
state (safe auto-resume), never to a sticky refusal.
"""
from __future__ import annotations

import pathlib

from cli_dispatcher.gpt_return import held_status_for_uncommitted_failure

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / 'experiments' / 'chrome_handoff' / 'extension' / 'return_dom.js').read_text(
    encoding='utf-8')


def test_gate_reasons_are_held_not_sticky():
    for reason in ('preflight_user_turn_pending', 'preflight_user_generation_pending',
                   'insert_user_turn_pending', 'insert_user_generation_pending'):
        assert held_status_for_uncommitted_failure(reason) == 'held_busy', reason


def test_gate_reasons_held_before_insert_too():
    for reason in ('insert_user_turn_pending', 'insert_user_generation_pending'):
        assert held_status_for_uncommitted_failure(reason, has_insert_timing=False) == 'held_busy'


def test_existing_unsafe_reasons_stay_sticky():
    for reason in ('preflight_draft_cleanup_unverified', 'manual_delivery_unconfirmed',
                   'preflight_document_or_stop_changed'):
        assert held_status_for_uncommitted_failure(reason) is None, reason


def test_source_captures_trusted_send_only():
    assert 'const onUserSend=event=>' in SRC
    assert 'if(!event.isTrusted || !active) return;' in SRC, \
        'programmatic clicks must never arm the gate'
    assert "document.addEventListener('click',onUserSend,true)" in SRC
    assert "document.addEventListener('keydown',onUserSend,true)" in SRC


def test_source_waits_for_turn_and_generation():
    assert 'function userSendBlocker(shot)' in SRC
    assert 'userTurnAfterTail(shot.rows)' in SRC, 'must wait for the submitted turn after the old tail'
    assert 'user_generation_pending' in SRC, 'must wait for ChatGPT to finish'
    assert 'userSend=null;' in SRC, 'gate must clear after the dialog settles'


def test_source_has_no_new_numeric_timers():
    import re
    # Existing numeric deadlines live in the limits table; the gate must not add any.
    gate = SRC[SRC.index('function userSendBlocker'):]
    gate = gate[:gate.index('function editorBlocker')]
    assert re.findall(r'now\(\)\s*\+\s*[0-9]{3,}', gate) == [], \
        'the gate must be condition-based, not time-based'
    assert 'setTimeout' not in gate


def test_gate_runs_before_generic_blockers():
    body = SRC[SRC.index('function editorBlocker'):]
    body = body[:body.index('function retryIfReady')]
    assert body.index('userSendBlocker') < body.index('idleBlocker'), \
        'the specific user-send reason must win over a generic blocker'
