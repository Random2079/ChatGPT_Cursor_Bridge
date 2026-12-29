"""M0.5 operator actions. Audit is read-only; Rehearse only uses a fixture."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.native_channel import commit_recreation, read_config, runtime_epoch, validate_config
from cli_dispatcher.project_loop_store import NONTERMINAL_STATES
from cli_dispatcher.storage_root import (
    backup_bundle, compare_snapshots, detect_writers, entity_snapshot, migrate_bundle,
    plan_migration, production_root, sandbox_root, sha256_file, snapshot_problems, verify_migration,
)
from experiments.chrome_handoff.prepare_install import prepare
from tools.build_extension import assemble, verify

KEY = r'Software\Google\Chrome\NativeMessagingHosts\com.bridge.experimental_handoff'
NATIVE_NAME = 'com.bridge.experimental_handoff'
PLAN_KEYS = ('sandbox', 'inbox', 'production', 'extension', 'run')
INTERRUPT_POINTS = ('after_migration', 'extension_aside', 'after_registration')


def json_file(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, value):
    write_state(path, json.dumps(value, ensure_ascii=False, indent=2))


def canonical(value):
    path = Path(value)
    if not path.is_absolute() or path.absolute() != path.resolve():
        raise ValueError('path_not_absolute_or_redirected')
    return path


def load_plan(path, mode):
    path = canonical(path)
    data = json_file(path)
    if set(data) != set(PLAN_KEYS):
        raise ValueError('invalid_plan_fields')
    paths = {key: canonical(data[key]) for key in PLAN_KEYS}
    for i, left in enumerate(paths.values()):
        if any(left.is_relative_to(right) or right.is_relative_to(left)
               for right in list(paths.values())[i+1:]):
            raise ValueError('overlapping_plan_paths')
    fixture = path.parent
    rehearsal = (fixture.parent == REPO / 'work' and fixture.name.startswith('m05-rehearsal-')
                 and all(item.parent == fixture for item in paths.values()))
    if mode == 'Rehearse' and not rehearsal:
        raise ValueError('rehearsal_outside_fixture')
    if mode == 'Apply':
        if os.name != 'nt' or rehearsal:
            raise ValueError('apply_requires_real_windows_plan')
        expected = dict(sandbox=sandbox_root().resolve(), inbox=REPO/'work/chrome-handoff-install',
                        production=production_root().resolve(), extension=REPO/'work/bimg2b/extension_test')
        if any(paths[key] != value for key, value in expected.items()):
            raise ValueError('apply_paths_do_not_match_bridge_installation')
        protected = (Path(os.environ['TEMP']).resolve(), REPO, Path(os.environ['LOCALAPPDATA']).resolve())
        if any(paths['run'].is_relative_to(root) for root in protected):
            raise ValueError('backup_must_be_outside_runtime_roots')
    return paths, fixture if rehearsal else None


def digest_tree(directory):
    if not directory.is_dir():
        raise ValueError('extension_directory_missing')
    rows = []
    for path in sorted(directory.rglob('*')):
        if path.resolve() != path.absolute():
            raise ValueError('extension_redirected_entry')
        if path.is_file():
            rows.append((path.relative_to(directory).as_posix(), sha256_file(path)))
    if not rows:
        raise ValueError('extension_tree_empty')
    return hashlib.sha256(json.dumps(rows, separators=(',', ':')).encode()).hexdigest()


def extension_version(directory):
    manifest = json_file(directory / 'manifest.json')
    info = json_file(directory / 'build-info.json')
    version = manifest.get('version')
    build = info.get('build') or ''
    if version != info.get('version') or not re.fullmatch(r'\d+(?:\.\d+){1,3}', version or ''):
        raise ValueError('extension_version_unverified')
    if not re.fullmatch(r'[0-9a-f]{64}', build):
        raise ValueError('extension_build_unverified')
    return dict(version=version, build=build, tree=digest_tree(directory))


def chrome_unpacked_id(directory):
    raw = str(canonical(directory))
    encoding = 'utf-16le' if os.name == 'nt' else 'utf-8'
    digest = hashlib.sha256(raw.encode(encoding)).hexdigest()[:32]
    return ''.join(chr(ord('a') + int(char, 16)) for char in digest)


def chrome_loaded_extensions():
    root = Path(os.environ.get('LOCALAPPDATA', '')) / 'Google/Chrome/User Data'
    found = []
    if os.name != 'nt' or not root.is_dir():
        return found
    for profile in root.iterdir():
        if not profile.is_dir() or not (profile.name == 'Default' or profile.name.startswith('Profile')):
            continue
        pref = profile / 'Secure Preferences'
        if not pref.is_file():
            continue
        try:
            settings = ((json_file(pref).get('extensions') or {}).get('settings') or {})
        except (OSError, ValueError, TypeError):
            continue
        for extension_id, info in settings.items():
            if not isinstance(info, dict):
                continue
            path = str(info.get('path') or '')
            blob = path.lower()
            if 'chatgpt_cursor_bridge' not in blob and 'chrome_handoff' not in blob and 'bimg2b' not in blob:
                continue
            found.append(dict(profile=profile.name, id=extension_id, path=path,
                              disabled=bool(info.get('disable_reasons'))))
    return found


def extension_identity(directory, extension, *, observe_chrome=False):
    config = read_config(directory / 'config.json')
    manifest = json_file(directory / 'native-host.json')
    identity = dict(config_extension_id=config.get('extension_id'),
                    native_allowed_origins=list(manifest.get('allowed_origins') or []),
                    extension_path=str(canonical(extension)),
                    extension_path_id=chrome_unpacked_id(extension),
                    verify_native='ok')
    try:
        verify_native(directory)
    except ValueError as exc:
        identity['verify_native'] = str(exc)
    if observe_chrome:
        loaded = chrome_loaded_extensions()
        identity['chrome_loaded'] = loaded
        enabled = [row['id'] for row in loaded if not row['disabled']]
        identity['chrome_enabled_ids'] = enabled
    return identity


def verify_native(directory, *, production=False):
    config_path = directory / 'config.json'
    config = read_config(config_path)
    if validate_config(config) or canonical(config['inbox']) != directory / 'experimental-inbox.sqlite3':
        raise ValueError('native_config_path_unverified')
    if production:
        runtime_epoch(config_path, config, required=True)
    manifest = json_file(directory / 'native-host.json')
    launcher = directory / 'bridge_native.cmd'
    allowed = 'chrome-extension://' + config['extension_id'] + '/'
    if (manifest.get('name') != NATIVE_NAME or manifest.get('type') != 'stdio'
            or canonical(manifest['path']) != launcher
            or manifest.get('allowed_origins') != [allowed]):
        raise ValueError('native_manifest_unverified')
    match = re.fullmatch(r'@echo off\s+"([^"]+)" -I "([^"]+)" "([^"]+)" %\*\s*',
                         launcher.read_text(encoding='utf-8-sig'), re.IGNORECASE)
    if not match:
        raise ValueError('native_launcher_arguments_unverified')
    interpreter, host, config_arg = map(canonical, match.groups())
    if (interpreter.name.lower() not in ('python.exe', 'pythonw.exe') or not interpreter.is_file()
            or host != REPO / 'experiments/chrome_handoff/native_host.py' or config_arg != config_path):
        raise ValueError('native_launcher_path_unverified')
    if production and interpreter != Path(sys.executable).resolve():
        raise ValueError('production_python_mismatch')
    return config


def executor_paths():
    from cli_dispatcher.acp_cursor import AcpError, hidden_agent_acp_command
    from cli_dispatcher.providers.codex_cli import find_codex_exe

    errors = []
    try:
        cursor = hidden_agent_acp_command()
        if (len(cursor) not in (2, 3) or cursor[-1] != 'acp'
                or not all(Path(part).is_absolute() and Path(part).is_file() for part in cursor[:-1])):
            raise ValueError('cursor_acp_entry_unverified')
    except (AcpError, OSError, ValueError):
        cursor = None
        errors.append('cursor_acp_entry_unverified')
    codex = find_codex_exe()
    if codex is None or not codex.is_absolute() or not codex.is_file():
        codex = None
        errors.append('codex_entry_unverified')
    return dict(cursor_acp=cursor, codex=str(codex) if codex else None, blockers=errors)


def read_registration(fixture):
    if fixture is not None:
        return json_file(fixture / 'registration.json')['manifest']
    if os.name != 'nt':
        raise ValueError('registry_requires_windows')
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            value, kind = winreg.QueryValueEx(key, '')
            if kind != winreg.REG_SZ:
                raise ValueError('unsupported_registration_type')
            return value
    except FileNotFoundError:
        return None


def set_registration(fixture, value):
    if fixture is not None:
        write_json(fixture / 'registration.json', {'manifest': value})
    else:
        import winreg
        if value is not None:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
                winreg.SetValueEx(key, '', 0, winreg.REG_SZ, value)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, '')
            except FileNotFoundError:
                pass
    if read_registration(fixture) != value:
        raise ValueError('registration_readback_mismatch')


def machine_registration():
    if os.name != 'nt':
        return False
    import winreg
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY, 0, winreg.KEY_READ | view) as key:
                winreg.QueryValueEx(key, '')
                return True
        except FileNotFoundError:
            continue
    return False


def processes(fixture):
    if fixture is not None:
        rows = json_file(fixture / 'writers.json')
        if not isinstance(rows, list):
            raise ValueError('writer_inventory_unverified')
        return rows
    host = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    query = ('$ErrorActionPreference="Stop"; '
             'Get-CimInstance Win32_Process | Select-Object Name,ProcessId,CommandLine,CreationDate | '
             'ConvertTo-Json -Compress')
    reply = subprocess.run([str(host), '-NoProfile', '-NonInteractive', '-Command', query],
                           capture_output=True, timeout=30, check=True)
    rows = json.loads(reply.stdout)
    if not isinstance(rows, list) or not rows:
        raise ValueError('writer_inventory_unverified')
    found = []
    for row in rows:
        name = (row.get('Name') or '').lower()
        command = (row.get('CommandLine') or '').lower()
        potential = name in ('python.exe', 'pythonw.exe', 'chrome.exe', 'node.exe', 'codex.exe',
                             'agent.exe', 'cursor-agent.exe', 'cmd.exe')
        role = None
        if name == 'chrome.exe':
            role = 'chrome'
        elif potential and not command:
            role = 'unverified_writer'
        elif potential and re.search(r'native_host\.py|bridge_native\.cmd', command):
            role = 'native_host'
        elif potential and re.search(r'launch_react_r2\.py|launch_production\.py|desktop_main\.py', command):
            role = 'bridge'
        elif potential and re.search(r'cursor-agent.*\bacp\b|\bcodex(?:\.exe)?"?\s+exec\b', command):
            role = 'executor'
        if role:
            found.append(dict(pid=row['ProcessId'], role=role, created=row.get('CreationDate')))
    return found


def active_data(root, inbox):
    blockers = []
    state = root / 'state'
    prefs_path = state / 'transfer_mode_prefs.json'
    prefs = json_file(prefs_path) if prefs_path.is_file() else {}
    if prefs.get('auto_send') or prefs.get('auto_return'):
        blockers.append('automation_enabled')
    if any((state / 'multi_agent/transitions').glob('*.json')):
        blockers.append('unfinished_claims')
    queue_path = state / 'gpt_return/queue.json'
    if queue_path.is_file():
        for item in json_file(queue_path)['items']:
            if item.get('status') == 'sending':
                blockers.append('return_sending')
                break
    projects = state / 'project_tasks.json'
    if projects.is_file():
        rows = json_file(projects)
        if rows.get('lease') or any(row.get('state') in NONTERMINAL_STATES for row in rows['tasks']):
            blockers.append('project_task_active')
    database = inbox / 'experimental-inbox.sqlite3'
    if database.is_file():
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            pending = db.execute("SELECT id FROM events WHERE state='pending' ORDER BY id").fetchall()
            blockers.extend(f'inbox_pending:{event_id}' for (event_id,) in pending)
    return blockers


def writer_gate(root, inbox, fixture, *, allow_pending=False):
    running = processes(fixture)
    if running:
        raise ValueError('writers_active:' + json.dumps(running))
    result = detect_writers(root, inbox)
    if not result['quiescent']:
        raise ValueError('writers_active:' + ','.join(result['findings']))
    blockers = active_data(root, inbox)
    if allow_pending:
        # A stopped Production may still contain unsettled work. Preserve it in
        # its own root and backup, without replay or importing it into Sandbox.
        blockers = [item for item in blockers if item == 'automation_enabled']
    if blockers:
        raise ValueError('active_data:' + ','.join(blockers))


def verified_backup(source, inbox, destination):
    snapshot = backup_bundle(source, inbox, destination)['entities']
    copied = entity_snapshot(destination / 'state', destination / 'inbox')
    problems = compare_snapshots(snapshot, copied) + snapshot_problems(copied)
    if problems:
        raise ValueError('backup_identity_changed:' + ','.join(problems))


def log(run, stage):
    with (run / 'journal.jsonl').open('a', encoding='utf-8') as file:
        file.write(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), step=stage)) + '\n')
        file.flush()
        os.fsync(file.fileno())
    print(stage, flush=True)


def install_extension(paths, source, expected, interrupt):
    destination = paths['extension']
    suffix = uuid.uuid4().hex[:12]
    staged = destination.with_name(destination.name + '.m05-staged-' + suffix)
    retained = destination.with_name(destination.name + '.m05-retained-' + suffix)
    canonical(staged)
    canonical(retained)
    shutil.copytree(source, staged)
    if extension_version(staged) != expected:
        raise ValueError('extension_stage_mismatch')
    if destination.exists():
        destination.rename(retained)
    interrupt('extension_aside')
    staged.rename(destination)
    if extension_version(destination) != expected:
        raise ValueError('extension_readback_mismatch')


def production_args(root):
    return [sys.executable, str(REPO/'launch_production.py'), '--data-dir', str(root), '--inbox', str(root)]


def start_production(root):
    with (root / 'state/m05-launch.log').open('ab') as log_file:
        subprocess.Popen(production_args(root), cwd=REPO, stdin=subprocess.DEVNULL,
                         stdout=log_file, stderr=log_file)


def confirm_rebind(root, bundle):
    config = verify_native(root, production=True)
    epoch = runtime_epoch(root / 'config.json', config, required=True)
    with closing(sqlite3.connect(Path(config['inbox']).as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
        row = db.execute(
            'SELECT s.pin,s.lease,e.lease_hash,e.binding_id,e.epoch,b.version,b.build,b.origin,b.chooser_loaded '
            'FROM source s JOIN source_epoch e ON s.id=e.id JOIN source_build b ON s.id=b.id '
            'AND s.doc=b.doc AND e.lease_hash=b.lease_hash WHERE s.id=1').fetchone()
    expected = bundle['new_extension']
    return bool(row and row[0] == config['pin'] and row[2] == hashlib.sha256(row[1].encode()).hexdigest()
                and row[3:7] == (epoch['binding_id'], epoch['epoch'], expected['version'], expected['build'])
                and row[7] == f"chrome-extension://{config['extension_id']}/" and row[8] == 1)


def switch(paths, fixture, interrupt):
    box, inbox, prod, extension, run = (paths[key] for key in PLAN_KEYS)
    writer_gate(box, inbox, fixture)
    if run.exists() or prod.exists():
        raise ValueError('fresh_run_and_production_paths_required')
    if not (box / 'BRIDGE_R2_SANDBOX').is_file():
        raise ValueError('sandbox_marker_missing')
    config = verify_native(inbox)
    if fixture is None:
        identity = extension_identity(inbox, extension, observe_chrome=True)
        if identity['config_extension_id'] != identity['extension_path_id']:
            raise ValueError('extension_path_id_mismatch')
        if identity.get('chrome_enabled_ids') != [identity['extension_path_id']]:
            raise ValueError('chrome_loaded_id_mismatch')
    old_reg = read_registration(fixture)
    if old_reg is not None and canonical(old_reg) != inbox / 'native-host.json':
        raise ValueError('sandbox_registration_mismatch')
    if fixture is None and machine_registration():
        raise ValueError('machine_registration_requires_review')
    if fixture is None and (cli_blockers := executor_paths()['blockers']):
        raise ValueError('executor_preflight:' + ','.join(cli_blockers))
    previous = extension_version(extension)
    plan = plan_migration(box, prod, inbox=inbox, require_inbox=True)
    if plan.blockers:
        raise ValueError('migration_blockers:' + ','.join(plan.blockers))
    run.mkdir(parents=True, exist_ok=False)
    with InstanceLock(run):
        log(run, 'writers_quiescent')
        verified_backup(box, inbox, run / 'sandbox_before')
        shutil.copy2(inbox / 'native-host.json', run / 'native_host_before.json')
        shutil.copytree(extension, run / 'extension_before')
        if extension_version(run / 'extension_before') != previous:
            raise ValueError('extension_backup_mismatch')
        write_json(run / 'registration_before.json', {'manifest': old_reg})
        log(run, 'backup_verified')
        new = run / 'extension_production'
        new.mkdir()
        assemble(new)
        verify(new)
        baseline = dict(paths={k: str(v) for k,v in paths.items()}, previous_registration=old_reg,
                        previous_extension=previous, new_extension=extension_version(new),
                        previous_native_host=sha256_file(run / 'native_host_before.json'))
        write_json(run / 'baseline.json', baseline)
        writer_gate(box, inbox, fixture)
        dry = migrate_bundle(box, inbox, prod, dry_run=True, require_inbox=True)
        if prod.exists() or dry.get('blockers'):
            raise ValueError('migration_dry_run_not_clean')
        log(run, 'migration_dry_run')
        migrate_bundle(box, inbox, prod, require_inbox=True)
        if not verify_migration(prod)['ok']:
            raise ValueError('migration_verification_failed')
        log(run, 'migration_verified')
        interrupt('after_migration')
        commit_recreation(inbox / 'config.json', prod)
        prepare(config['extension_id'], config['pin'], prod)
        verify_native(prod, production=True)
        log(run, 'production_channel_prepared')
        subprocess.run([*production_args(prod), '--dry-ui'], cwd=REPO, check=True, timeout=30)
        log(run, 'production_backend_checked')
        writer_gate(box, inbox, fixture)
        writer_gate(prod, prod, fixture)
        if read_registration(fixture) != old_reg or extension_version(extension) != previous:
            raise ValueError('activation_inputs_changed')
        install_extension(paths, new, baseline['new_extension'], interrupt)
        log(run, 'extension_verified')
        writer_gate(box, inbox, fixture)
        writer_gate(prod, prod, fixture)
        set_registration(fixture, str(prod / 'native-host.json'))
        log(run, 'registration_verified')
        interrupt('after_registration')
        if fixture is None:
            start_production(prod)
            log(run, 'production_launch_requested')
        log(run, 'awaiting_owner_rebind')


def rollback_switch(paths, fixture, interrupt):
    box, inbox, prod, extension, run = (paths[key] for key in PLAN_KEYS)
    baseline = json_file(run / 'baseline.json')
    if baseline['paths'] != {k: str(v) for k,v in paths.items()}:
        raise ValueError('rollback_plan_mismatch')
    with InstanceLock(run):
        writer_gate(prod, prod, fixture, allow_pending=True)
        writer_gate(box, inbox, fixture)
        if prod.is_dir():
            destination = run / 'post-production' / uuid.uuid4().hex
            verified_backup(prod, prod, destination)
            log(run, 'new_production_data_preserved')
        current = read_registration(fixture)
        previous = baseline['previous_registration']
        if current not in (previous, str(prod / 'native-host.json')):
            raise ValueError('registration_changed_outside_switch')
        old = baseline['previous_extension']
        if extension_version(run / 'extension_before') != old:
            raise ValueError('extension_backup_mismatch')
        if extension.exists() and extension_version(extension) not in (old, baseline['new_extension']):
            raise ValueError('extension_changed_outside_switch')
        backup = run / 'native_host_before.json'
        if backup.is_file():
            if baseline.get('previous_native_host') != sha256_file(backup):
                raise ValueError('native_host_backup_mismatch')
            shutil.copy2(backup, inbox / 'native-host.json')
            if sha256_file(inbox / 'native-host.json') != baseline['previous_native_host']:
                raise ValueError('native_host_restore_mismatch')
        elif previous is not None:
            verify_native(inbox)
        writer_gate(box, inbox, fixture)
        writer_gate(prod, prod, fixture, allow_pending=True)
        if not extension.exists() or extension_version(extension) != old:
            install_extension(paths, run / 'extension_before', old, interrupt)
        log(run, 'previous_extension_restored')
        writer_gate(box, inbox, fixture)
        writer_gate(prod, prod, fixture, allow_pending=True)
        set_registration(fixture, previous)
        log(run, 'previous_registration_restored')
        if fixture is None:
            launcher = REPO / 'launch_react_r2.py'
            with (run / 'sandbox-launch.log').open('ab') as log_file:
                subprocess.Popen([sys.executable, str(launcher)], cwd=REPO,
                                 stdin=subprocess.DEVNULL, stdout=log_file, stderr=log_file)
        log(run, 'sandbox_restore_complete')


def audit(paths, fixture, action):
    box, inbox, prod, extension, run = (paths[key] for key in PLAN_KEYS)
    identity = extension_identity(inbox, extension, observe_chrome=fixture is None)
    info = dict(mode='Audit', action=action, blockers=active_data(box, inbox),
                writers=processes(fixture), extension=extension_version(extension),
                registration=read_registration(fixture), extension_identity=identity)
    if identity['verify_native'] != 'ok':
        info['blockers'] = list(info['blockers']) + [identity['verify_native']]
    if fixture is None:
        if identity['config_extension_id'] != identity['extension_path_id']:
            info['blockers'].append('extension_path_id_mismatch')
        enabled = identity.get('chrome_enabled_ids') or []
        if enabled != [identity['extension_path_id']]:
            info['blockers'].append('chrome_loaded_id_mismatch')
    if (run / 'baseline.json').is_file() and (prod / 'config.json').is_file():
        try:
            info['production_rebind_verified'] = confirm_rebind(prod, json_file(run / 'baseline.json'))
        except (ValueError, sqlite3.Error):
            info['production_rebind_verified'] = False
    if action == 'switch':
        info['migration_blockers'] = plan_migration(box, prod, inbox=inbox, require_inbox=True).blockers
    if fixture is None:
        info['executor_paths'] = executor_paths()
    print(json.dumps(info, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('switch', 'rollback'))
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--mode', choices=('Audit', 'Rehearse', 'Apply'), default='Audit')
    parser.add_argument('--go')
    parser.add_argument('--interrupt-at', choices=INTERRUPT_POINTS)
    args = parser.parse_args()
    required_go = 'M0.5b-' + args.action.upper()
    if args.mode == 'Apply' and args.go != required_go:
        parser.error('apply_requires_explicit_owner_go:' + required_go)
    if args.interrupt_at and args.mode != 'Rehearse':
        parser.error('simulated_interrupt_requires_rehearsal')
    run = None
    try:
        paths, fixture = load_plan(args.plan, args.mode)
        if args.mode == 'Audit':
            audit(paths, fixture, args.action)
            return 0
        run = paths['run']

        def interrupt(stage):
            if args.interrupt_at == stage:
                log(run, 'interrupted:' + stage)
                raise RuntimeError('rehearsal_interrupted:' + stage)

        operation = switch if args.action == 'switch' else rollback_switch
        operation(paths, fixture, interrupt)
        return 0
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f'M0.5 stopped: {exc}', file=sys.stderr)
        if run is not None and (run / 'journal.jsonl').is_file():
            log(run, 'stopped:' + type(exc).__name__)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
