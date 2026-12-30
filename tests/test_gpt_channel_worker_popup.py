"""MULTICHAT.06.2-A — popup connect of isolated conversations through the real native host."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import GptChannelRegistry
from tests.test_gpt_channel_hello import PIN_A, PIN_B, PIN_UNKNOWN, IsolatedRig

REPO = Path(__file__).resolve().parents[1]
NODE_TEST = REPO / 'experiments' / 'chrome_handoff' / 'test_multichat_popup_host.cjs'


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def test_popup_connects_new_conversation_and_keeps_peers(rig):
    GptChannelRegistry(rig.root / 'gpt-channels.json').set_automation(
        rig.channel_a['binding_id'], auto_send=True, auto_return=False)
    env = os.environ.copy()
    env['BRIDGE_CONFIG'] = str(rig.config)
    env['BRIDGE_PYTHON'] = sys.executable
    result = subprocess.run(
        ['node', str(NODE_TEST)],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=120,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
    listed = GptChannelRegistry(rig.root / 'gpt-channels.json').list_channels()
    pins = {row['pin'] for row in listed}
    assert pins == {PIN_A, PIN_B, PIN_UNKNOWN}
    kept_a = next(row for row in listed if row['pin'] == PIN_A)
    assert kept_a['auto_send'] == 'on'
    assert kept_a['state'] == 'connected'
    kept_c = next(row for row in listed if row['pin'] == PIN_UNKNOWN)
    assert kept_c['state'] == 'waiting_document'
    assert kept_c.get('history')
