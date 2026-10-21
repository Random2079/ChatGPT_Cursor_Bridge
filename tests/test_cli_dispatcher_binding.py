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
    def paste_and_send(self, text, *, cancel):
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
