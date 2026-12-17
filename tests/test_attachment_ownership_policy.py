"""B-IMG.9.6: ownership of the attachment card is a hard fact, not a transient state.

Live evidence (task ce3d2c47, item ae7462e177454cb8aa738ba1fb15ab0b): the card was
matched (matched:1) but still uploading, and the pre-Send gate refused. Once the gate
moves to ownership, an unproven card or a failed upload must never be auto-retried:
re-running would upload the same file again and could double-attach or double-send.
"""
from __future__ import annotations

import pathlib

from cli_dispatcher.gpt_return import held_status_for_uncommitted_failure

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / 'experiments' / 'chrome_handoff' / 'extension' / 'return_dom.js').read_text(
    encoding='utf-8')


def test_ownership_and_upload_failure_are_never_auto_retried():
    for reason in ('preflight_attachment_ownership_unconfirmed',
                   'insert_attachment_ownership_unconfirmed',
                   'insert_attachment_upload_failed',
                   'preflight_attachment_upload_failed'):
        assert held_status_for_uncommitted_failure(reason) is None, reason


def test_ownership_refusal_is_not_deferred_before_or_after_insert_time():
    # has_insert_timing=False means the failure was before the text was inserted.
    for timing in (True, False):
        for reason in ('preflight_attachment_ownership_unconfirmed',
                       'insert_attachment_ownership_unconfirmed'):
            assert held_status_for_uncommitted_failure(
                reason, has_insert_timing=timing) is None, (reason, timing)


def test_transient_pre_send_states_still_defer():
    # The B-IMG.9.6 change must not weaken the existing deferred states.
    assert held_status_for_uncommitted_failure('preflight_streaming') == 'held_streaming'
    assert held_status_for_uncommitted_failure('preflight_send_button_disabled') == 'held_busy'
    assert held_status_for_uncommitted_failure('preflight_user_edit_or_composition') == 'held_draft'


def test_stop_and_manual_delivery_stay_sticky():
    for reason in ('preflight_document_or_stop_changed', 'preflight_controller_stopped',
                   'manual_delivery_unconfirmed', 'insert_document_changed'):
        assert held_status_for_uncommitted_failure(reason) is None, reason


def test_source_separates_ownership_from_upload_progress():
    assert 'const owned=own.length===names.length;' in SRC
    assert 'const uploading=own.some(' in SRC
    assert 'ready:owned&&!uploading' in SRC
    # The gate is ownership; upload progress only informs the wait window.
    assert "if(!state.owned) return {reason:state.reason||'attachment_ownership_unconfirmed'" in SRC
    assert "if(!state.ready) return {reason:state.reason||'attachment_not_ready'}" not in SRC


def test_upload_progress_does_not_gate_the_insert_wait():
    assert "if(state.owned && settled) return '';" in SRC
    assert "if(state.ready && settled) return '';" not in SRC
    assert 'if(!state?.ready || idleBlocker(live,state.own))' not in SRC


def test_guards_kept():
    # Foreign cards, failed uploads and the empty-draft rule are still enforced.
    assert "'attachment_unexpected'" in SRC
    assert "'attachment_upload_failed'" in SRC
    assert 'empty(op.composer)' in SRC
    # Cleanup still refuses to act after a click.
    assert 'if(!op?.attachmentNames || op.clicked) return;' in SRC
