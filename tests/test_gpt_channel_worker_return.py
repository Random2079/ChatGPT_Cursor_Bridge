"""MULTICHAT.06.1-C — isolated worker return stays on the originating chat."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from tests.test_gpt_channel_return import SECRET_A, SECRET_B, _queue_items, return_rig

REPO = Path(__file__).resolve().parents[1]
NODE_TEST = REPO / 'experiments' / 'chrome_handoff' / 'test_multichat_return_host.cjs'


def test_worker_returns_results_to_origin_channels(return_rig):
    env = return_rig['env']
    svc = return_rig['start']()
    svc._multi_agent().deliver = lambda task: dict(
        status='sent',
        text=SECRET_A if task.body == 'from-a' else SECRET_B,
    )
    stop = threading.Event()

    def pump():
        while not stop.wait(0.05):
            try:
                svc._dispatch_extension_inbox()
            except Exception:
                pass

    worker = threading.Thread(target=pump, daemon=True)
    worker.start()
    proc_env = os.environ.copy()
    proc_env['BRIDGE_CONFIG'] = str(env.config)
    proc_env['BRIDGE_PYTHON'] = sys.executable
    try:
        result = subprocess.run(
            ['node', str(NODE_TEST)],
            cwd=str(REPO), env=proc_env, capture_output=True, text=True, timeout=120,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    finally:
        stop.set()
        worker.join(timeout=2)
    assert result.returncode == 0, result.stdout + result.stderr
    items = {item.get('text'): item for item in _queue_items(svc)}
    assert items[SECRET_A]['status'] == 'uncertain'
    assert items[SECRET_B]['status'] == 'sent'
    assert items[SECRET_A]['gpt_binding'] == env.channel_a['binding_id']
    assert items[SECRET_B]['gpt_binding'] == env.channel_b['binding_id']


def test_channel_stop_and_disarmed_return_stay_local(return_rig):
    from cli_dispatcher import gpt_channel_auth
    from tests.test_gpt_channel_receive import PIN_A, PIN_B
    from tests.test_gpt_channel_return import _poll, _run_two_results
    from tests.test_gpt_channel_return_protocol import _source, _step

    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    gpt_channel_auth.stop_channel(env.root, env.channel_a['binding_id'])
    stopped = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert stopped.get('ok') is False
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b).get('offer')
    assert offer_b and SECRET_B in offer_b['payload']
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    committed = _step(env, source_b, offer_b, 'return_commit')
    assert committed.get('committed') is True, committed
    assert _step(env, source_b, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')['recorded']
    items = {item.get('text'): item for item in _queue_items(svc)}
    assert items[SECRET_A]['status'] == 'pending'
    assert items[SECRET_B]['status'] == 'sent'
