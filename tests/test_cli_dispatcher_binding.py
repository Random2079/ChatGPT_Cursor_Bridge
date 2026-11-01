import json
from pathlib import Path

from cli_dispatcher.session_store import SessionStore, ChatMessage
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
from bridge.adapters.base import AdapterAmbiguity


def test_legacy_chrome_provider_repaired_without_history_loss(tmp_path):
    path = tmp_path / 'sessions.json'
    store = SessionStore(path)
    store.open_chrome_conversation('chrome-a')
    store.append_message('Chrome GPT', ChatMessage('user', 'keep this', 'Chrome GPT'))
    raw = json.loads(path.read_text(encoding='utf-8'))
    raw['chats'][0]['provider'] = 'Codex'
    path.write_text(json.dumps(raw), encoding='utf-8')
    restored = SessionStore(path)
    meta = restored.list_chats()[0]
    assert meta.provider == 'Chrome GPT'
    assert restored.open_chat(meta.id).provider == 'Chrome GPT'
    assert restored.get_messages('Chrome GPT')[0].text == 'keep this'


def test_browser_conversations_keep_separate_history_and_survive_restart(tmp_path):
    path = tmp_path / 'sessions.json'
    store = SessionStore(path)
    first = store.open_chrome_conversation('chrome-a')
    store.append_message('Chrome GPT', ChatMessage('user', 'first'))
    second = store.open_chrome_conversation('chrome-b')
    assert first != second
    assert not store.get_messages('Chrome GPT')
    restored = SessionStore(path)
    assert restored.open_chrome_conversation('chrome-a') == first
    assert restored.get_messages('Chrome GPT')[0].text == 'first'
    assert restored.get_session_id('Chrome GPT') == 'chrome-a'


class DelayedReply:
    def __init__(self):
        self.submits = 0
        self.reads = 0
    def paste_and_send(self, text, *, cancel, attachment=None):
        self.submits += 1
    def is_generating(self):
        return False
    def copy_last_response(self):
        self.reads += 1
        if self.reads < 3:
            raise AdapterAmbiguity('ChatGPT: refuse uncorrelated assistant turn — no reply paired to outbound test')
        return 'reply'


def test_delayed_reply_waits_without_second_submit():
    adapter = DelayedReply()
    provider = ChromeGptProvider(pin='a', adapter=adapter, poll_interval=.001, reply_timeout=1)
    provider.set_pin('a', port=9222)
    assert provider._adapter is adapter
    result = provider.send('test', session_id='a')
    assert result.text == 'reply' and result.outcome == 'ok'
    assert adapter.submits == 1 and adapter.reads == 3


def test_pin_error_during_reply_does_not_retry():
    adapter = DelayedReply()
    def read():
        raise AdapterAmbiguity('pin mismatch')
    adapter.copy_last_response = read
    result = ChromeGptProvider(pin='a', adapter=adapter).send('test', session_id='a')
    assert result.outcome == 'uncertain' and adapter.submits == 1


def test_catalog_uses_cache_without_inventing_choices(tmp_path, monkeypatch):
    import cli_dispatcher.model_prefs as mod
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(mod.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(AssertionError('startup spawned CLI')))
    assert mod.list_cursor_model_choices() == ['', 'auto', 'composer-2.5']
    folder = tmp_path / '.cli_chat_dispatcher'
    folder.mkdir()
    (folder / 'cursor_models_cache.txt').write_text('actual-model\n', encoding='utf-8')
    assert mod.list_cursor_model_choices() == ['', 'actual-model']
    monkeypatch.setattr(mod, 'read_codex_models_cache', lambda: ['available'])
    assert mod.list_codex_model_choices() == ['', 'available']


def test_uncertain_operation_blocks_after_restart_and_manual_check_never_repeats(tmp_path):
    path=tmp_path/'sessions.json'
    store=SessionStore(path)
    store.chrome_begin('conversation','payload')
    restored=SessionStore(path)
    import pytest
    with pytest.raises(RuntimeError, match='SEND_UNCERTAIN'):
        restored.chrome_begin('conversation','payload')
    restored.chrome_checked('conversation')
    with pytest.raises(RuntimeError):
        SessionStore(path).chrome_begin('conversation','payload')
    restored.chrome_begin('conversation','different message')
    restored.chrome_finish('conversation',confirmed=False,detail='lost response')
    with pytest.raises(RuntimeError):
        SessionStore(path).chrome_begin('conversation','third message')


def test_archived_browser_conversation_is_reused_without_erasing_history(tmp_path):
    store=SessionStore(tmp_path/'sessions.json')
    cid=store.open_chrome_conversation('a')
    store.append_message('Chrome GPT',ChatMessage('user','keep'))
    store.rename_chat(cid,'friendly title')
    store.archive_chat(cid)
    assert not store.list_chats(key='Chrome GPT')
    assert store.open_chrome_conversation('a') == cid
    assert store.list_chats(key='Chrome GPT')[0].title == 'friendly title'
    assert store.get_messages('Chrome GPT')[0].text == 'keep'


def test_restore_missing_tab_creates_exact_url_once_without_any_send(monkeypatch):
    import cli_dispatcher.chrome_setup as setup
    provider = ChromeGptProvider()
    opened = []
    # Open-tab probe (not sidebar): empty before create; identity kept via create_tab id.
    monkeypatch.setattr(provider, '_open_tab_targets', lambda: [])
    monkeypatch.setattr(
        setup,
        'create_tab',
        lambda port, url: opened.append((port, url)) or {'id': 'created-target'},
    )
    monkeypatch.setattr(
        provider,
        '_raw_target',
        lambda tid: {'id': tid, 'url': 'https://chatgpt.com/c/saved-id'},
    )
    connected = []
    monkeypatch.setattr(provider, 'connect', lambda *, pin, target_id=None: (connected.append(pin) or pin))
    assert provider.restore('saved-id') == 'saved-id'
    assert opened == [(9222, 'https://chatgpt.com/c/saved-id')]
    assert connected == ['saved-id']


def test_restore_existing_tab_never_creates_another(monkeypatch):
    import cli_dispatcher.chrome_setup as setup
    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, '_open_tab_targets', lambda: [{'conversation_id': 'saved-id'}])
    monkeypatch.setattr(setup, 'create_tab', lambda *a: (_ for _ in ()).throw(AssertionError('duplicate tab')))
    monkeypatch.setattr(provider, 'connect', lambda *, pin, target_id=None: pin)
    assert provider.restore('saved-id') == 'saved-id'


def test_restore_discovery_error_does_not_open_or_submit(monkeypatch):
    import cli_dispatcher.chrome_setup as setup
    import pytest
    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, '_open_tab_targets', lambda: (_ for _ in ()).throw(OSError('CDP offline')))
    monkeypatch.setattr(setup, 'create_tab', lambda *a: (_ for _ in ()).throw(AssertionError('must not create')))
    with pytest.raises(RuntimeError, match='CDP offline'):
        provider.restore('saved-id')


def test_connect_verifies_composer_and_pin_before_claiming_ready(monkeypatch):
    import bridge.cdp.discover as discovery
    import cli_dispatcher.providers.chrome_adapter as adapter
    from types import SimpleNamespace
    import pytest
    target = SimpleNamespace(url='https://chatgpt.com/c/saved-id', title='Chosen')
    monkeypatch.setattr(discovery, 'list_chatgpt_chats', lambda port: [target])
    closed = []
    class Fake:
        def __init__(self, *a, **k): pass
        def _page_state(self): return {'hasComposer': False}
        def close(self): closed.append(True)
    monkeypatch.setattr(adapter, 'DispatcherChatGPTAdapter', Fake)
    provider = ChromeGptProvider()
    with pytest.raises(RuntimeError, match='поле сообщения недоступно'):
        provider.connect(pin='saved-id')
    assert closed and provider._adapter is None and not provider.connection_info
    monkeypatch.setattr(Fake, '_page_state', lambda self: {'hasComposer': True, 'title': 'Chosen', 'draft': 'keep', 'streaming': False})
    assert provider.connect(pin='saved-id') == 'saved-id'
    assert provider.connection_info == {'id': 'saved-id', 'title': 'Chosen', 'draft': True, 'streaming': False}
