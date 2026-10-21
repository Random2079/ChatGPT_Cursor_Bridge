"""No live browser, no message sends: first-run target ownership and recovery."""
import json
from pathlib import Path
import pytest
from cli_dispatcher.chrome_setup import ChromeSetup, SetupError
import cli_dispatcher.chrome_setup as setup_mod
import bridge.cdp.client as cdp_mod


@pytest.fixture
def browser(monkeypatch):
    state = {'targets': [], 'snap': {}, 'opens': []}
    def create(port, url):
        state['opens'].append(url)
        target = {'id': 'owned', 'url': url, 'webSocketDebuggerUrl': 'ws://fake'}
        state['targets'].append(target)
        return target
    class ReadOnly:
        def __init__(self, ws):
            assert ws == 'ws://fake'
        def evaluate(self, script, **kw):
            assert '.click(' not in script and '.value =' not in script
            return state['snap']
        def close(self):
            pass
    monkeypatch.setattr(setup_mod, 'create_tab', create)
    monkeypatch.setattr(cdp_mod, 'list_targets', lambda port: state['targets'])
    monkeypatch.setattr(cdp_mod, 'SyncCdp', ReadOnly)
    return state


def test_setup_opens_new_tab_never_uses_personal(browser, tmp_path):
    browser['targets'].append({'id': 'personal', 'url': 'https://chatgpt.com/c/private'})
    setup = ChromeSetup(tmp_path/'setup.json')
    seed = setup.prepare()
    assert browser['opens'] == ['https://chatgpt.com/']
    assert setup.check() is None
    assert 'Код:' in seed
    assert browser['targets'][0]['url'].endswith('/private')


def test_manual_first_turn_connects_exact_target_and_restart_no_second_creation(browser, tmp_path):
    path = tmp_path/'setup.json'
    setup = ChromeSetup(path)
    seed = setup.prepare()
    restored = ChromeSetup(path)
    assert restored.prepare() == seed
    assert len(browser['opens']) == 1
    browser['targets'][0]['url'] = 'https://chatgpt.com/c/created'
    browser['snap'] = {'href': 'https://chatgpt.com/c/created', 'firstUser': seed}
    assert restored.check() == 'created'
    assert ChromeSetup(path).record['conversation_id'] == 'created'


def test_personal_conversation_in_same_tab_not_bound(browser, tmp_path):
    setup = ChromeSetup(tmp_path/'setup.json'); setup.prepare()
    browser['targets'][0]['url'] = 'https://chatgpt.com/c/personal'
    browser['snap'] = {'href': 'https://chatgpt.com/c/personal', 'firstUser': 'my personal message'}
    with pytest.raises(SetupError, match='не в новом пустом чате'):
        setup.check()
    assert not setup.record.get('conversation_id')


def test_marker_in_other_tab_is_ignored(browser, tmp_path):
    setup = ChromeSetup(tmp_path/'setup.json'); setup.prepare()
    browser['targets'].append({'id':'other', 'url':'https://chatgpt.com/c/other'})
    browser['snap'] = {'href':'https://chatgpt.com/c/other', 'firstUser':setup.seed}
    assert setup.check() is None


def test_navigation_race_never_binds(browser, tmp_path):
    setup = ChromeSetup(tmp_path/'setup.json'); setup.prepare()
    browser['targets'][0]['url'] = 'https://chatgpt.com/c/one'
    browser['snap'] = {'href':'https://chatgpt.com/c/two', 'firstUser':setup.seed}
    assert setup.check() is None


def test_missing_manual_turn_waits_without_sending(browser, tmp_path):
    setup = ChromeSetup(tmp_path/'setup.json'); setup.prepare()
    browser['targets'][0]['url'] = 'https://chatgpt.com/c/one'
    browser['snap'] = {'href':'https://chatgpt.com/c/one', 'firstUser':''}
    assert setup.check() is None


def test_closed_unfinished_tab_does_not_create_or_send_again(browser, tmp_path):
    path=tmp_path/'setup.json'; ChromeSetup(path).prepare()
    browser['targets'].clear()
    with pytest.raises(SetupError, match='Не отправляйте текст повторно'):
        ChromeSetup(path).prepare()
    assert len(browser['opens']) == 1


def test_create_response_lost_does_not_repeat(browser, tmp_path, monkeypatch):
    path=tmp_path/'setup.json'
    calls=[]
    def lost(*args):
        calls.append(args)
        raise TimeoutError()
    monkeypatch.setattr(setup_mod, 'create_tab', lost)
    with pytest.raises(TimeoutError): ChromeSetup(path).prepare()
    with pytest.raises(SetupError, match='не подтвердилось'): ChromeSetup(path).prepare()
    assert len(calls) == 1


def test_connected_tab_reopens_exact_saved_conversation(browser, tmp_path):
    path=tmp_path/'setup.json'; setup=ChromeSetup(path); setup.prepare()
    browser['targets'][0]['url']='https://chatgpt.com/c/owned-conversation'
    browser['snap']={'href':'https://chatgpt.com/c/owned-conversation', 'firstUser':setup.seed}
    assert setup.check() == 'owned-conversation'
    browser['targets'].clear()
    ChromeSetup(path).prepare()
    assert browser['opens'][-1] == 'https://chatgpt.com/c/owned-conversation'


@pytest.mark.parametrize('url', ['https://chatgpt.com.evil/c/x','http://chatgpt.com/c/x','https://example.com/c/x'])
def test_foreign_origin_never_read(browser, tmp_path, url):
    setup=ChromeSetup(tmp_path/'setup.json'); setup.prepare()
    browser['targets'][0]['url']=url
    assert setup.check() is None
