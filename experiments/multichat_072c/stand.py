"""Build and probe an isolated Native Messaging stand. Does not touch Production."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from cli_dispatcher.gpt_channels import GptChannelRegistry
from cli_dispatcher.native_channel import commit_recreation, read_live_bridge_generation
from cli_dispatcher.storage_root import ensure_production_root
from experiments.multichat_072c.registry import (
    PRODUCTION_HOST,
    TEST_HOST,
    production_snapshot,
    read_host,
    register_test_host,
    unregister_test_host,
)

SRC_EXT = REPO / 'experiments' / 'chrome_handoff' / 'extension'
HOST_PY = REPO / 'experiments' / 'chrome_handoff' / 'native_host.py'
INSTALLED_EXT = REPO / 'work' / 'bimg2b' / 'extension_test'
PRODUCTION_ROOT = Path(os.environ['LOCALAPPDATA']) / 'Bridge'
CHROME = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
PIN = '0000c001-0000-4000-8000-00000000c001'
PIN_B = '0000c002-0000-4000-8000-00000000c002'
TEST_EXTENSION_ID = 'fedhbiflfbbhimfpblkkcjmiiaekmhoj'
TEST_EXTENSION_KEY = (
    'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAtHgChB3hO/2HTAfmaRcPwHj0weLK8VJwLsW/'
    'xoC4G+dQpDmTzlhR5gP6EnyuS0AYZOPlYJhVkw8AK36EMVyW13uzW6jplTJ94vWpoBcBSOa5J6t+0H0R'
    '7ObgjzJ6p60+kfp2SiFB6wc56pbrAgV8cbD4jh5GAGlHPiIKpA0NsFZUiuJshWGziYQe/5mZ+cPbkHKs'
    'T7Vtca6HyKCVplS7tbqFSjS+aVk4M7k33PUmpvLGESK41ddFKKbzglrdsxFzdzXg2l1EZyqbBFoqcKwe'
    'ToySDdRSPvmyHil4e2w9WNDhfrnN2Jg4zjzeFjhCI0nembOQRNX8OQshXydJMfWFZwIDAQAB'
)
EXT_FILES = (
    'worker.js', 'core.js', 'content.js', 'return_dom.js', 'return_model.js',
    'return_attachment_chooser.js', 'capture_trace.js', 'popup.html', 'popup.js',
    'manifest.json',
)


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def production_files() -> dict:
    installed = {}
    if INSTALLED_EXT.is_dir():
        for name in ('manifest.json', 'worker.js', 'build-info.json'):
            installed[name] = _sha256(INSTALLED_EXT / name)
    return dict(
        registry=production_snapshot(),
        config=_sha256(PRODUCTION_ROOT / 'config.json'),
        native_host=_sha256(PRODUCTION_ROOT / 'native-host.json'),
        installed=installed,
        test_host=read_host(TEST_HOST),
    )


def assemble_extension(output: Path) -> Path:
    output = Path(output)
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    for name in EXT_FILES:
        shutil.copy2(SRC_EXT / name, output / name)
    worker = (output / 'worker.js').read_text(encoding='utf-8')
    old = "const HOST='com.bridge.experimental_handoff';"
    new = f"const HOST='{TEST_HOST}';"
    if old not in worker:
        raise RuntimeError('worker_host_marker_missing')
    (output / 'worker.js').write_text(worker.replace(old, new, 1), encoding='utf-8')
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    manifest['name'] = 'Bridge — multichat test host'
    manifest['key'] = TEST_EXTENSION_KEY
    manifest['host_permissions'] = ['https://chatgpt.com/*']
    (output / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return output


def prepare_catalog(root: Path) -> Path:
    root = ensure_production_root(root)
    source = root.parent / 'source-config.json'
    source.write_text(json.dumps(dict(
        pin=PIN, extension_id=TEST_EXTENSION_ID,
        inbox=str(root.parent / 'unused.sqlite3'))), encoding='utf-8')
    commit_recreation(source, root, binding_id='c' * 32)
    config_path = root / 'config.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    config['gpt_channel_registry'] = 'isolated'
    config['extension_id'] = TEST_EXTENSION_ID
    config_path.write_text(json.dumps(config), encoding='utf-8')
    registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
    registry.register(PIN)
    registry.register(PIN_B)
    launcher = root / 'bridge_native.cmd'
    if any('"' in str(path) or '%' in str(path) for path in (root, HOST_PY, Path(sys.executable))):
        raise RuntimeError('unsupported_path_characters')
    launcher.write_text(
        '@echo off\n"' + sys.executable + '" -I "' + str(HOST_PY) + '" "'
        + str(config_path) + '" %*\n', encoding='utf-8')
    manifest = root / 'native-host.json'
    manifest.write_text(json.dumps(dict(
        name=TEST_HOST, description='Bridge isolated multichat test host',
        path=str(launcher), type='stdio',
        allowed_origins=['chrome-extension://' + TEST_EXTENSION_ID + '/'],
    ), indent=2), encoding='utf-8')
    return root


def _free_port() -> int:
    import socket
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _wait_debugger(port: int, timeout: float = 12.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=1) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except Exception as exc:
            last = exc
            time.sleep(0.2)
    raise TimeoutError(f'chrome_debugger_unavailable:{last}')


async def _load_unpacked(browser_ws: str, path: Path) -> str:
    import websockets
    async with websockets.connect(browser_ws) as ws:
        await ws.send(json.dumps({
            'id': 1, 'method': 'Extensions.loadUnpacked',
            'params': {'path': str(path.resolve())},
        }))
        reply = json.loads(await ws.recv())
        if 'error' in reply:
            raise RuntimeError(reply['error'])
        return reply['result']['id']


async def _native_probe(debug_port: int, extension_id: str, host_name: str) -> dict:
    import websockets
    deadline = time.time() + 12
    target = None
    while time.time() < deadline and target is None:
        with urllib.request.urlopen(f'http://127.0.0.1:{debug_port}/json/list', timeout=1) as resp:
            rows = json.loads(resp.read().decode('utf-8'))
        for row in rows:
            url = str(row.get('url') or '')
            if row.get('type') == 'service_worker' and extension_id in url:
                target = row
                break
        if target is None:
            time.sleep(0.2)
    if target is None:
        raise TimeoutError('extension_worker_missing')
    expression = f'''
      new Promise((resolve) => {{
        const port = chrome.runtime.connectNative({json.dumps(host_name)});
        const timer = setTimeout(() => resolve({{ok:false, error:'native_timeout'}}), 8000);
        port.onMessage.addListener((msg) => {{ clearTimeout(timer); resolve(msg); }});
        port.onDisconnect.addListener(() => {{
          clearTimeout(timer);
          resolve({{ok:false, error: chrome.runtime.lastError && chrome.runtime.lastError.message || 'native_disconnected'}});
        }});
        port.postMessage({{kind:'channel_registry'}});
      }})
    '''
    async with websockets.connect(target['webSocketDebuggerUrl']) as ws:
        await ws.send(json.dumps({'id': 1, 'method': 'Runtime.enable'}))
        await ws.recv()
        await ws.send(json.dumps({
            'id': 2, 'method': 'Runtime.evaluate',
            'params': {'expression': expression, 'awaitPromise': True, 'returnByValue': True},
        }))
        while True:
            reply = json.loads(await ws.recv())
            if reply.get('id') == 2:
                break
    result = (((reply.get('result') or {}).get('result') or {}).get('value'))
    if not isinstance(result, dict):
        raise RuntimeError(f'native_probe_invalid:{reply}')
    return result


def run_stand() -> dict:
    report = dict(ok=False, errors=[], notes=[])
    before = production_files()
    report['production_before'] = before
    if before['registry']['manifest'] is None:
        report['errors'].append('production_host_missing')
        return report
    if before['test_host'] is not None:
        report['errors'].append('test_host_already_registered')
        return report
    if not CHROME.is_file():
        report['errors'].append('chrome_missing')
        return report

    scratch = Path(tempfile.mkdtemp(prefix='multichat072c-'))
    report['scratch'] = str(scratch)
    extension = assemble_extension(scratch / 'extension')
    catalog = prepare_catalog(scratch / 'bridge')
    manifest = catalog / 'native-host.json'
    service = None
    chrome = None
    registered = False
    try:
        from cli_dispatcher.desktop_production import make_production_service
        service = make_production_service(catalog)
        live = read_live_bridge_generation(catalog)
        report['generation'] = bool(live)
        if not live:
            raise RuntimeError('generation_missing')
        register_test_host(manifest)
        registered = True
        report['test_host'] = read_host(TEST_HOST)
        if production_snapshot() != before['registry']:
            raise RuntimeError('production_host_changed')

        profile = scratch / 'chrome-profile'
        profile.mkdir()
        if 'google\\chrome\\user data' in str(profile).lower():
            raise RuntimeError('refused_default_profile')
        debug_port = _free_port()
        creation = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        chrome = subprocess.Popen(
            [str(CHROME), f'--user-data-dir={profile}', '--headless=new',
             '--enable-unsafe-extension-debugging', f'--remote-debugging-port={debug_port}',
             '--no-first-run', '--no-default-browser-check', '--disable-sync',
             '--disable-background-networking', '--disable-gpu', 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=creation)
        version = _wait_debugger(debug_port)
        extension_id = asyncio.run(_load_unpacked(version['webSocketDebuggerUrl'], extension))
        report['extension_id'] = extension_id
        if extension_id != TEST_EXTENSION_ID:
            raise RuntimeError('extension_id_mismatch')
        test_reply = asyncio.run(_native_probe(debug_port, extension_id, TEST_HOST))
        prod_reply = asyncio.run(_native_probe(debug_port, extension_id, PRODUCTION_HOST))
        report['test_native'] = test_reply
        report['production_native'] = prod_reply
        if test_reply != dict(ok=True, mode='isolated'):
            raise RuntimeError('test_host_not_isolated')
        if prod_reply.get('ok') is True:
            raise RuntimeError('production_host_accepted_test_extension')
        after = production_files()
        report['production_after'] = after
        if after['registry'] != before['registry'] or after['config'] != before['config'] \
                or after['native_host'] != before['native_host'] \
                or after['installed'] != before['installed']:
            raise RuntimeError('production_files_changed')
        report['ok'] = True
    except Exception as exc:
        report['errors'].append(str(exc))
    finally:
        cleanup_errors = []
        if chrome is not None and chrome.poll() is None:
            chrome.kill()
            try:
                chrome.wait(timeout=10)
            except Exception as exc:
                cleanup_errors.append(f'chrome_stop:{exc}')
        if registered:
            try:
                unregister_test_host(manifest)
            except Exception as exc:
                cleanup_errors.append(f'unregister:{exc}')
        if service is not None:
            try:
                service.close()
            except Exception as exc:
                cleanup_errors.append(f'service_close:{exc}')
        leftover = read_host(TEST_HOST)
        report['test_host_after'] = leftover
        if leftover is not None:
            cleanup_errors.append('test_host_left_registered')
        if cleanup_errors:
            report['errors'].extend(cleanup_errors)
            report['ok'] = False
        report['production_final'] = production_files()
    return report


def run_delivery_stand() -> dict:
    from experiments.multichat_072c.delivery import run_delivery

    report = dict(ok=False, errors=[], notes=['delivery'])
    before = production_files()
    report['production_before'] = before
    if before['registry']['manifest'] is None:
        report['errors'].append('production_host_missing')
        return report
    if before['test_host'] is not None:
        report['errors'].append('test_host_already_registered')
        return report
    if not CHROME.is_file():
        report['errors'].append('chrome_missing')
        return report

    scratch = Path(tempfile.mkdtemp(prefix='multichat072d-'))
    report['scratch'] = str(scratch)
    extension = assemble_extension(scratch / 'extension')
    catalog = prepare_catalog(scratch / 'bridge')
    manifest = catalog / 'native-host.json'
    service = None
    chrome = None
    registered = False
    try:
        from cli_dispatcher.desktop_production import make_production_service
        service = make_production_service(catalog)
        if not read_live_bridge_generation(catalog):
            raise RuntimeError('generation_missing')
        register_test_host(manifest)
        registered = True
        profile = scratch / 'chrome-profile'
        profile.mkdir()
        debug_port = _free_port()
        chrome = subprocess.Popen(
            [str(CHROME), f'--user-data-dir={profile}', '--headless=new',
             '--enable-unsafe-extension-debugging', f'--remote-debugging-port={debug_port}',
             '--no-first-run', '--no-default-browser-check', '--disable-sync',
             '--disable-background-networking', '--disable-gpu',
             '--ignore-certificate-errors',
             '--host-resolver-rules=MAP chatgpt.com 127.0.0.1,MAP *.chatgpt.com 127.0.0.1,MAP *.openai.com 127.0.0.1',
             'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        version = _wait_debugger(debug_port)
        extension_id = asyncio.run(_load_unpacked(version['webSocketDebuggerUrl'], extension))
        if extension_id != TEST_EXTENSION_ID:
            raise RuntimeError('extension_id_mismatch')
        os.environ['PW_CHROMIUM_ATTACH_TO_OTHER'] = '1'
        delivered = run_delivery(dict(
            service=service, catalog=catalog, debug_port=debug_port,
            extension_id=extension_id,
            registry=GptChannelRegistry(catalog / 'gpt-channels.json', generation_root=catalog),
        ))
        report['delivery'] = delivered
        if not delivered.get('ok'):
            raise RuntimeError(delivered.get('error') or delivered.get('place') or 'delivery_failed')
        after = production_files()
        if after['registry'] != before['registry'] or after['config'] != before['config'] \
                or after['native_host'] != before['native_host'] \
                or after['installed'] != before['installed']:
            raise RuntimeError('production_files_changed')
        report['ok'] = True
    except Exception as exc:
        report['errors'].append(str(exc))
    finally:
        cleanup_errors = []
        if chrome is not None and chrome.poll() is None:
            chrome.kill()
            try:
                chrome.wait(timeout=10)
            except Exception as exc:
                cleanup_errors.append(f'chrome_stop:{exc}')
        if registered:
            try:
                unregister_test_host(manifest)
            except Exception as exc:
                cleanup_errors.append(f'unregister:{exc}')
        if service is not None:
            try:
                service.close()
            except Exception as exc:
                cleanup_errors.append(f'service_close:{exc}')
        leftover = read_host(TEST_HOST)
        report['test_host_after'] = leftover
        if leftover is not None:
            cleanup_errors.append('test_host_left_registered')
        if cleanup_errors:
            report['errors'].extend(cleanup_errors)
            report['ok'] = False
        report['production_final'] = production_files()
    return report


if __name__ == '__main__':
    result = run_delivery_stand() if '--delivery' in sys.argv else run_stand()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result.get('ok') else 1)
