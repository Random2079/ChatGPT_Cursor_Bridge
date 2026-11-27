"""GPT catalog merge/dedup, refresh generation guard, confirm gates."""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from cli_dispatcher.extension_gpt_bind import (
    GptCatalogRefresh,
    build_catalog,
    confirm,
    merge_gpt_catalog,
    propose,
)


PIN_A = '6ad9065a-8d94-83ed-82dd-f713b472d8df'
PIN_B = '6afdc505-8cb4-83eb-9181-3e14a23f63c8'


def _open(pin, title='Chat', target='T1'):
    return SimpleNamespace(url=f'https://chatgpt.com/c/{pin}', title=title, target_id=target)


def test_merge_prefers_open_over_sidebar_and_keeps_saved():
    open_rows = [dict(pin=PIN_A, target_id='T1', title='Open A', url='u', source='open',
                      availability='open', selectable=True, key='gpt:' + PIN_A + ':T1')]
    sidebar_rows = [
        dict(pin=PIN_A, target_id='', title='Sidebar A', url='u', source='sidebar',
             availability='sidebar-only', selectable=False, key='gpt:' + PIN_A + ':sidebar'),
        dict(pin=PIN_B, target_id='', title='Sidebar B', url='u', source='sidebar',
             availability='sidebar-only', selectable=False, key='gpt:' + PIN_B + ':sidebar'),
    ]
    merged = merge_gpt_catalog(current_pin='00000000-0000-4000-8000-000000000099',
                               open_rows=open_rows, sidebar_rows=sidebar_rows)
    by_pin = {row['pin']: row for row in merged}
    assert by_pin[PIN_A]['availability'] == 'open'
    assert by_pin[PIN_A]['selectable'] is True
    assert by_pin[PIN_B]['availability'] == 'sidebar-only'
    assert by_pin[PIN_B]['selectable'] is False
    saved = by_pin['00000000-0000-4000-8000-000000000099']
    assert saved['availability'] == 'saved-unavailable'


def test_merge_marks_ambiguous_duplicate_open_tabs():
    open_rows = [
        dict(pin=PIN_A, target_id='T1', title='A1', url='u', source='open',
             availability='open', selectable=True, key='k1'),
        dict(pin=PIN_A, target_id='T2', title='A2', url='u', source='open',
             availability='open', selectable=True, key='k2'),
    ]
    merged = merge_gpt_catalog(open_rows=open_rows, sidebar_rows=[])
    assert len(merged) == 1
    assert merged[0]['availability'] == 'ambiguous'
    assert merged[0]['selectable'] is False


def test_propose_merges_sources(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='onmcilbboaceckohhpdkmhjlhndcdjea', pin=PIN_B, inbox=str(tmp_path / 'x.sqlite3'))),
        encoding='utf-8')

    def list_chats(_port=9222):
        return [_open(PIN_A, 'Open', 'TID')]

    def discover(_port=9222):
        return dict(ok=True, chats=[dict(conversation_id=PIN_B, title='Side', url='https://chatgpt.com/c/' + PIN_B)])

    found = propose(config_path=config, list_chats=list_chats, discover=discover)
    assert found['current_pin'] == PIN_B
    assert {row['pin'] for row in found['chats']} == {PIN_A, PIN_B}
    assert found['sources']['open']['count'] == 1
    assert found['sources']['sidebar']['ok'] is True


def test_confirm_rejects_sidebar_only(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='onmcilbboaceckohhpdkmhjlhndcdjea', pin=PIN_B, inbox=str(tmp_path / 'x.sqlite3'))),
        encoding='utf-8')

    def list_chats(_port=9222):
        return []

    def discover(_port=9222):
        return dict(ok=True, chats=[dict(conversation_id=PIN_A, title='Side')])

    with pytest.raises(ValueError, match='боковой'):
        confirm(config_path=config, pin=PIN_A, list_chats=list_chats, discover=discover)


def test_confirm_open_still_works(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='onmcilbboaceckohhpdkmhjlhndcdjea', pin=PIN_B, inbox=str(tmp_path / 'x.sqlite3'))),
        encoding='utf-8')

    def list_chats(_port=9222):
        return [_open(PIN_A, 'Open', 'TID')]

    out = confirm(config_path=config, pin=PIN_A, target_id='TID', list_chats=list_chats,
                  discover=lambda _p: dict(ok=True, chats=[]))
    assert out['pin'] == PIN_A and out['observe_required'] is True


def test_refresh_generation_guard_keeps_newer():
    gate = GptCatalogRefresh()
    first = gate.refresh(lambda: dict(chats=['one'], n=1))
    second = gate.refresh(lambda: dict(chats=['two'], n=2))
    assert first['chats'] == ['one']
    assert second['chats'] == ['two']
    assert gate.view()['chats'] == ['two']
    assert second['refresh_generation'] >= first.get('refresh_generation', 0)

    started = threading.Event()
    release = threading.Event()

    def slow():
        started.set()
        release.wait(timeout=1)
        time.sleep(0.02)
        return dict(chats=['stale'], n=0)

    out = {}

    def run_slow():
        out['slow'] = gate.refresh(slow)

    worker = threading.Thread(target=run_slow)
    worker.start()
    assert started.wait(timeout=1)
    # Overlapping refresh sees in-flight and keeps the newer completed catalog.
    overlap = gate.refresh(lambda: dict(chats=['fresh'], n=3))
    assert overlap.get('refresh') == 'in_flight' or overlap['chats'] == ['two']
    release.set()
    worker.join(timeout=1)
    # After slow finishes with an older generation, latest stays the last completed winner.
    third = gate.refresh(lambda: dict(chats=['latest'], n=4))
    assert gate.view()['chats'] == ['latest']
    assert third['chats'] == ['latest']
