"""B-IMG.9.4: attachment card facts reach diagnostics, clamped and non-secret."""
from __future__ import annotations

import hashlib

from cli_dispatcher.gpt_return_protocol import _attachment_region, _diagnostics

TOKEN = 'a' * 64


def _event(**extra):
    return dict(at_ms=1000, hidden=False, document_focused=False, composer_focused=True,
                composing=False, same_editor=True, same_main=True, at_latest=True,
                latest_node_changed=False, turn_count=3, draft_changes=0,
                composer_mutations=1, thread_mutations=1,
                composer_kind='contenteditable', text_length=10,
                reason='attachment_not_ready', **extra)


def test_region_is_kept_for_view_stage():
    raw = dict(build=TOKEN, events=dict(preflight_first=_event(attachment_region=dict(
        cards=1, names=1, items=[dict(tag='span', title='', alt='', label='Удалить bridge-1-a.png',
                                       text='bridge-1-a.png', busy=True, matched=1, matched_index=0)]))))
    out = _diagnostics(raw)
    region = out['events']['preflight_first']['attachment_region']
    assert region['cards'] == 1
    assert region['names'] == 1
    assert region['items'][0]['busy'] is True
    assert region['items'][0]['matched'] == 1
    assert region['items'][0]['matched_index'] == 0
    assert region['items'][0]['text'] == 'bridge-1-a.png'


def test_region_absent_is_not_invented():
    out = _diagnostics(dict(build=TOKEN, events=dict(preflight_first=_event())))
    assert 'attachment_region' not in out['events']['preflight_first']


def test_region_clamps_text_and_limits_cards():
    long_text = 'x' * 500
    items = [dict(tag='span', title=long_text, alt=long_text, label=long_text, text=long_text,
                  busy=False, matched=0, matched_index=-1) for _ in range(9)]
    region = _attachment_region(dict(cards=1, names=1, items=items))
    assert len(region['items']) == 4, 'at most 4 cards are recorded'
    assert len(region['items'][0]['text']) <= 96
    assert '\n' not in region['items'][0]['text']


def test_region_drops_unexpected_shapes():
    region = _attachment_region(dict(cards='many', names=None,
                                     items=[{'tag': 'SCRIPT'}, 'junk', {'tag': 'span'}]))
    assert region['cards'] == -1
    assert region['names'] == 0
    # 'SCRIPT' is not a lowercase short tag name → normalised to 'other'
    assert region['items'][0]['tag'] == 'other'

    assert _attachment_region('not a dict') is None
    assert _attachment_region(None) is None


def test_region_has_no_page_content_beyond_attributes():
    region = _attachment_region(dict(cards=1, names=1, items=[
        dict(tag='span', title='t', alt='a', label='l', text='body text',
             busy=False, matched=1, matched_index=0, extra_field='should be dropped')]))
    assert set(region['items'][0]) == {'tag', 'title', 'alt', 'label', 'text',
                                       'busy', 'matched', 'matched_index'}


def test_receipt_attachment_stage_keeps_the_region():
    """B-IMG.9.6: delivery proof for the attachment survives into the queue."""
    raw = dict(build=TOKEN, events=dict(receipt_attachment=dict(
        at_ms=2000, reason='left_with_message',
        attachment_region=dict(cards=0, names=1, items=[]))))
    out = _diagnostics(raw)
    event = out['events']['receipt_attachment']
    assert event['reason'] == 'left_with_message'
    assert event['attachment_region'] == dict(cards=0, names=1, items=[])


def test_receipt_attachment_stage_rejects_unknown_reason():
    raw = dict(build=TOKEN, events=dict(receipt_attachment=dict(
        at_ms=2000, reason='NOT A REASON', attachment_region=dict(cards=0, names=1, items=[]))))
    assert 'reason' not in _diagnostics(raw)['events']['receipt_attachment']
