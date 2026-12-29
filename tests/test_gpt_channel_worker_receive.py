"""MULTICHAT.06.1-B — worker observations write isolated inbox commands."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from cli_dispatcher import gpt_channel_auth
from cli_dispatcher.gpt_channels import GptChannelRegistry
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _events


def _all_rows(inbox: Path):
    rows, source = _events(inbox)
    with sqlite3.connect(inbox) as db:
        db.row_factory = sqlite3.Row
        archived = []
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            archived = db.execute(
                'SELECT id, pin, response_id, envelope, state FROM events_archive ORDER BY id').fetchall()
    return list(rows) + list(archived), source

REPO = Path(__file__).resolve().parents[1]
NODE_TEST = REPO / 'experiments' / 'chrome_handoff' / 'test_multichat_receive.cjs'


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def _run_worker(rig: IsolatedRig) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env['BRIDGE_CONFIG'] = str(rig.config)
    env['BRIDGE_PYTHON'] = sys.executable
    return subprocess.run(
        ['node', str(NODE_TEST)],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=120,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def test_worker_records_independent_channel_commands(rig):
    result = _run_worker(rig)
    assert result.returncode == 0, result.stdout + result.stderr
    rows, source = _all_rows(rig.inbox)
    assert source is None
    pins = {row['pin'] for row in rows}
    assert pins == {PIN_A, PIN_B}
    ids = {row['response_id'] for row in rows}
    assert 'respA' in ids and 'respB' in ids
    assert 'same-id' in ids
    assert 'dupA' in ids
    envelopes = [json.loads(row['envelope']) for row in rows]
    for env in envelopes:
        assert 'lease' not in env
        assert env['binding_id'] in {
            rig.channel_a['binding_id'], rig.channel_b['binding_id']}
        assert env['document_id'] in {'doc-a', 'doc-b'}
        assert env['tab_id'] in {1, 2}


def test_channel_stop_blocks_receive_of_that_channel_only(rig):
    hello_a, hello_b = rig.connect()
    gpt_channel_auth.stop_channel(rig.root, rig.channel_a['binding_id'])
    from tests.test_gpt_channel_receive import TASK, TASK_B, _candidate, _host
    refused = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='stoppedA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    kept = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='liveB', text=TASK_B,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert refused['ok'] is False
    assert refused['error'] == 'channel_stopped'
    assert kept['ok'] is True
    rows, _ = _events(rig.inbox)
    assert [row['pin'] for row in rows] == [PIN_B]
    stopped = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    assert stopped.get('channel_stopped') is True


def test_disarmed_auto_send_still_records_without_touching_peer(rig):
    hello_a, hello_b = rig.connect()
    gpt_channel_auth.disarm_send(rig.root, rig.channel_a['binding_id'])
    gpt_channel_auth.arm_send(rig.root, rig.channel_b['binding_id'])
    from tests.test_gpt_channel_receive import TASK, TASK_B, _candidate, _host
    reply_a = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='manualA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    reply_b = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='armedB', text=TASK_B,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert reply_a['ok'] is True and reply_b['ok'] is True
    assert gpt_channel_auth.send_ready(rig.root, rig.channel_a['binding_id']) is False
    assert gpt_channel_auth.send_ready(rig.root, rig.channel_b['binding_id']) is True
    rows, _ = _events(rig.inbox)
    assert {row['pin'] for row in rows} == {PIN_A, PIN_B}
