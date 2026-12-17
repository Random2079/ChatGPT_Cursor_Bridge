import json

from cli_dispatcher import transfer_source
from experiments.chrome_handoff.native_store import NativeStore

PIN = '12345678-1234-1234-1234-123456789abc'
PRIMARY = 'chrome-extension://' + 'a' * 32 + '/'
TEST_ORIGIN = 'chrome-extension://' + 'b' * 32 + '/'
EXPECTED = 'a' * 64


def fixture(tmp_path, monkeypatch):
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, inbox=str(inbox), extension_id='a' * 32)), encoding='utf-8')
    expected = tmp_path / 'build-info.json'
    expected.write_text(json.dumps(dict(version='0.2.2', build=EXPECTED)), encoding='utf-8')
    monkeypatch.setattr(transfer_source, 'TEST_EXTENSION_BUILD', expected)
    return config, NativeStore(inbox, PIN)


def hello(store, build, origin=TEST_ORIGIN):
    return store.receive(dict(kind='hello', chat_id=PIN, document_id='same-doc', extension_build=build),
                         extension_origin=origin)


def test_reports_current_runtime_build_and_warning_on_mismatch(tmp_path, monkeypatch):
    config, store = fixture(tmp_path, monkeypatch)
    old = hello(store, dict(version='0.2.1', build='b' * 64, chooser_loaded=False))
    view = transfer_source.inbox_view(config)['build_check']
    assert view['state'] == 'mismatch' and 'не совпадает' in view['warning']
    assert old['lease'] not in json.dumps(view)
    fresh = hello(store, dict(version='0.2.2', build=EXPECTED, chooser_loaded=True))
    view = transfer_source.inbox_view(config)['build_check']
    assert view['state'] == 'match' and view['build'] == EXPECTED
    store.receive(dict(kind='stop', chat_id=PIN, document_id='same-doc', lease=fresh['lease']))
    assert transfer_source.inbox_view(config).get('build_check') is None


def test_rebinding_same_document_cannot_reuse_old_probe(tmp_path, monkeypatch):
    config, store = fixture(tmp_path, monkeypatch)
    hello(store, dict(version='0.2.2', build=EXPECTED, chooser_loaded=True))
    store.receive(dict(kind='hello', chat_id=PIN, document_id='same-doc'))
    assert transfer_source.inbox_view(config)['build_check']['state'] == 'unverified'
    hello(store, dict(version='0.2.2', build='', build_error='digest_failed', chooser_loaded=True))
    view = transfer_source.inbox_view(config)['build_check']
    assert view['state'] == 'unverified' and view['build_error'] == 'digest_failed'


def test_primary_extension_does_not_pass_for_test_build(tmp_path, monkeypatch):
    config, store = fixture(tmp_path, monkeypatch)
    hello(store, dict(version='0.1.14', build=EXPECTED, chooser_loaded=False), origin=PRIMARY)
    assert transfer_source.inbox_view(config)['build_check']['state'] == 'different_extension'


def test_source_change_warns_even_when_runtime_matches_old_package(tmp_path, monkeypatch):
    config, store = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(transfer_source, '_EXTENSION_SOURCE', tmp_path)
    (tmp_path / 'content.js').write_text('updated source', encoding='utf-8')
    transfer_source.TEST_EXTENSION_BUILD.write_text(json.dumps(dict(
        version='0.2.2', build=EXPECTED, source_files={'content.js': 'b' * 64})), encoding='utf-8')
    hello(store, dict(version='0.2.2', build=EXPECTED, chooser_loaded=True))
    assert transfer_source.inbox_view(config)['build_check']['state'] == 'source_changed'
