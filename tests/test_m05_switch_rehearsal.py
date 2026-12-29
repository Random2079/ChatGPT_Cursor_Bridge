from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

import pytest

from experiments.chrome_handoff.prepare_install import prepare
from experiments.chrome_handoff.native_store import NativeStore
from test_production_runtime import request
from test_storage_root import _make_state
from tools.build_extension import assemble

REPO = Path(__file__).resolve().parents[1]
PIN = '0000c001-0000-4000-8000-00000000c001'


@pytest.fixture
def rehearsal():
    shell = shutil.which('pwsh.exe') or shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Windows PowerShell required')
    work = (REPO / 'work').resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=work, prefix='m05-rehearsal-') as name:
        root = Path(name).resolve(strict=True)
        assert root.parent == work
        sandbox = _make_state(root / 'sandbox')
        (sandbox / 'BRIDGE_R2_SANDBOX').touch()
        (sandbox / 'state/transfer_mode_prefs.json').write_text('{}')
        inbox = prepare('a' * 32, PIN, root / 'native')
        NativeStore(inbox / 'experimental-inbox.sqlite3', PIN)
        extension = root / 'extension'
        extension.mkdir()
        assemble(extension)
        (extension / 'previous-bundle.txt').write_text('previous extension content')
        production = root / 'production'
        run = root / 'recovery'
        registry = root / 'registration.json'
        old = str(inbox / 'native-host.json')
        registry.write_text(json.dumps({'manifest': old}))
        writers = root / 'writers.json'
        writers.write_text('[]')
        plan = root / 'plan.json'
        plan.write_text(json.dumps(dict(sandbox=str(sandbox), inbox=str(inbox), production=str(production),
                                        extension=str(extension), run=str(run))))

        def invoke(action, *args):
            return subprocess.run(
                [shell, '-NoProfile', '-NonInteractive', '-File', str(REPO / 'tools' / f'bridge_m05_{action}.ps1'),
                 '-Plan', str(plan), '-Python', sys.executable, *args],
                cwd=REPO, capture_output=True, timeout=100, text=True, errors='replace')

        yield dict(invoke=invoke, production=production, extension=extension, registry=registry,
                   writers=writers, old=old, run=run, root=root, sandbox=sandbox, inbox=inbox)


def test_switch_rollback_preserves_new_production_data(rehearsal):
    p = rehearsal
    diag = p['invoke']('switch')
    assert diag.returncode == 0, diag.stderr
    assert not p['run'].exists() and not p['production'].exists()
    refused = p['invoke']('switch', '-Mode', 'Apply')
    assert refused.returncode != 0 and 'apply_requires_explicit_owner_go' in refused.stderr
    assert not p['run'].exists() and not p['production'].exists()
    switched = p['invoke']('switch', '-Mode', 'Rehearse')
    assert switched.returncode == 0, switched.stderr
    assert json.loads(p['registry'].read_text())['manifest'] != p['old']
    assert not (p['extension'] / 'previous-bundle.txt').exists()
    audit = p['invoke']('switch')
    assert audit.returncode == 0, audit.stderr
    assert json.loads(audit.stdout)['production_rebind_verified'] is False
    build = json.loads((p['extension'] / 'build-info.json').read_text())
    hello = request(p['production'] / 'config.json', dict(kind='hello', chat_id=PIN,
                    document_id='rehearsal', extension_build={**build, 'chooser_loaded': True}))
    assert hello['ok']
    audit = p['invoke']('switch')
    assert audit.returncode == 0, audit.stderr
    assert json.loads(audit.stdout)['production_rebind_verified'] is True
    result = p['production'] / 'state/multi_agent/results/after-cutover.json'
    result.write_text('{"status":"sent"}')
    with closing(sqlite3.connect(p['production'] / 'experimental-inbox.sqlite3')) as db, db:
        db.execute("INSERT INTO events VALUES(400,'pin','new','digest','{}','sent','')")
    rolled = p['invoke']('rollback', '-Mode', 'Rehearse')
    assert rolled.returncode == 0, rolled.stderr
    assert json.loads(p['registry'].read_text())['manifest'] == p['old']
    assert (p['extension'] / 'previous-bundle.txt').is_file()
    assert result.is_file()
    assert list((p['run'] / 'post-production').glob('*/state/state/multi_agent/results/after-cutover.json'))
    inbox_backup, = (p['run'] / 'post-production').glob('*/inbox/experimental-inbox.sqlite3')
    with closing(sqlite3.connect(inbox_backup)) as db:
        assert db.execute('SELECT response_id FROM events WHERE id=400').fetchone() == ('new',)


def test_audit_reports_identity_mismatch_without_relaxing_verify_native(rehearsal):
    p = rehearsal
    native = p['inbox'] / 'native-host.json'
    original = native.read_bytes()
    data = json.loads(original)
    data['allowed_origins'] = list(data['allowed_origins']) + ['chrome-extension://' + 'b' * 32 + '/']
    native.write_text(json.dumps(data), encoding='utf-8')
    audit = p['invoke']('switch')
    assert audit.returncode == 0, audit.stderr
    report = json.loads(audit.stdout)
    identity = report['extension_identity']
    assert identity['verify_native'] == 'native_manifest_unverified'
    assert 'chrome-extension://' + 'b' * 32 + '/' in identity['native_allowed_origins']
    refused = p['invoke']('switch', '-Mode', 'Rehearse')
    assert refused.returncode != 0 and 'native_manifest_unverified' in refused.stderr
    assert not p['run'].exists() and not p['production'].exists()
    native.write_bytes(original)
    restored = p['invoke']('switch', '-Mode', 'Rehearse')
    assert restored.returncode == 0, restored.stderr
    backup = p['run'] / 'native_host_before.json'
    assert backup.read_bytes() == original
    native.write_text('{"tampered": true}', encoding='utf-8')
    rolled = p['invoke']('rollback', '-Mode', 'Rehearse')
    assert rolled.returncode == 0, rolled.stderr
    assert native.read_bytes() == original


@pytest.mark.parametrize('point', ['after_migration', 'extension_aside', 'after_registration'])
def test_old_host_blocks_backup_and_interrupted_switch_can_revert(rehearsal, point):
    p = rehearsal
    p['writers'].write_text(json.dumps([{'pid': 321, 'role': 'native_host', 'created': 'old'}]))
    blocked = p['invoke']('switch', '-Mode', 'Rehearse')
    assert blocked.returncode != 0 and 'writers_active' in blocked.stderr
    assert not p['run'].exists() and not p['production'].exists()
    p['writers'].write_text('[]')
    failed = p['invoke']('switch', '-Mode', 'Rehearse', '-InterruptAt', point)
    assert failed.returncode != 0 and 'rehearsal_interrupted' in failed.stderr
    assert p['extension'].exists() == (point != 'extension_aside')
    rolled = p['invoke']('rollback', '-Mode', 'Rehearse')
    assert rolled.returncode == 0, rolled.stderr
    assert (p['extension'] / 'previous-bundle.txt').is_file()
    assert json.loads(p['registry'].read_text())['manifest'] == p['old']
