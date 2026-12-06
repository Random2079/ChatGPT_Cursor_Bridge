"""Capture/return of bridge: list_agents without an executor LLM."""
import hashlib
import io
import json
import socket
import struct
import time
from types import SimpleNamespace

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from experiments.chrome_handoff import native_host
from experiments.chrome_handoff.command_format import parse_command

PIN = '6ad9065a-8d94-83ed-82dd-f713b472d8df'
ORIGIN = 'chrome-extension://' + 'a' * 32 + '/'


def request(path, message):
    output = io.BytesIO()
    encoded = json.dumps(message).encode('utf-8')
    native_host.serve(json.loads(path.read_text(encoding='utf-8')), ORIGIN,
                      io.BytesIO(struct.pack('<I', len(encoded)) + encoded), output, path)
    output.seek(0)
    return native_host.read_message(output)


def attach(config, doc='doc-one'):
    hello = request(config, dict(kind='hello', chat_id=PIN, document_id=doc))
    return dict(chat_id=PIN, document_id=doc, lease=hello['lease'])


@pytest.fixture
def rig(tmp_path, monkeypatch):
    services = []
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    set_journal_path(tmp_path / 'journal.sqlite3')
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))), encoding='utf-8')
    connect = socket.socket.connect

    def connect_without_cdp(sock, address):
        if isinstance(address, tuple) and address[1] in (9222, 9226):
            pytest.fail('Control return must not touch CDP')
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, 'connect', connect_without_cdp)

    def start():
        svc = DesktopService(tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
                             is_fixture=False, chrome_session_id=PIN)
        services.append(svc)
        monkeypatch.setattr(svc, '_extension_config', lambda: config)
        monkeypatch.setattr(svc, 'automatic_cursor_view', lambda **_: svc._gpt_return().view())
        return svc

    yield SimpleNamespace(start=start, config=config, tmp=tmp_path)
    for svc in reversed(services):
        if not svc.closed:
            svc.close()
    set_journal_path(None)
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()


def test_python_accepts_bridge_list_agents_without_target():
    text = '@bridge\nbridge: list_agents\n@endbridge'
    parsed = parse_command(text)
    assert parsed.body == 'bridge: list_agents'
    assert parsed.target is None


def test_list_agents_returns_without_llm_and_rejects_replay(rig):
    text = '@bridge\nbridge: list_agents\n@endbridge'
    now = time.time_ns() // 1_000_000
    svc = rig.start()
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    hub.register(alias='Portfolio', repo=str(rig.tmp), chat_id='a0000000-0000-4000-8000-000000000001',
                 executor='cursor_cli', bound_at_ms=1, cursor_acp=True, cursor_model='auto', cursor_mode='agent')
    hub.registry.set_default('Portfolio')
    hub.deliver = lambda task: pytest.fail('list_agents must not start an executor')
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    payload = dict(source, kind='candidate', response_id='list-agents-1', anchor_id='anchor',
                   text=text, complete=True, transition='streaming_to_complete',
                   completed_at_ms=now - 500, detected_at_ms=now,
                   sha256=hashlib.sha256(text.encode()).hexdigest())
    assert request(rig.config, payload)['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert request(rig.config, payload)['ok'] is False
    items = svc._gpt_return().queue.snapshot()['items']
    assert len(items) == 1
    reply = json.loads(items[0]['text'].split('\n', 1)[1])
    assert reply['action'] == 'list_agents' and reply['ok'] is True
    assert {row['alias'] for row in reply['agents']} >= {'Codex', 'Portfolio'}
    assert reply['default_alias'] == 'Portfolio'
    gpt_return_auth.arm_on()
    svc._poll_gpt_return()
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    assert 'BRIDGE_AGENT_CONTROL' in offer['payload'] and 'list_agents' in offer['payload']
