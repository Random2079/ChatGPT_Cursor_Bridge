"""Headless isolated Chrome probe for tab/document identity.

Uses a throwaway user-data-dir and a test extension. Does not open the user
profile, the installed Bridge extension, chatgpt.com or Production data.
Branded Chrome 137+ ignores --load-extension, so the probe loads the unpacked
test extension through CDP Extensions.loadUnpacked.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXT = ROOT / 'chrome_ext'
PAGE = (ROOT / 'chrome_pages' / 'chat.html').read_text(encoding='utf-8')
PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
CHROME = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')


class ReportBox:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = []

    def add(self, row):
        with self.lock:
            self.rows.append(row)

    def snapshot(self):
        with self.lock:
            return list(self.rows)

    def wait_for(self, predicate, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            rows = self.snapshot()
            match = [row for row in rows if predicate(row)]
            if match:
                return match[-1]
            time.sleep(0.1)
        raise TimeoutError('chrome_report_timeout')


def make_handler(box: ReportBox):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path in ('/', '/favicon.ico'):
                self.send_response(204)
                self.end_headers()
                return
            body = PAGE
            if path.startswith('/c/' + PIN_A):
                body = PAGE.replace(
                    '</body>',
                    f'<script>document.body.dataset.next="/c/{PIN_B}";</script></body>')
            data = body.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != '/report':
                self.send_error(404)
                return
            size = int(self.headers.get('Content-Length', '0'))
            raw = self.rfile.read(size)
            try:
                payload = json.loads(raw.decode('utf-8'))
            except ValueError:
                self.send_error(400)
                return
            box.add(payload)
            self.send_response(204)
            self.end_headers()

    return Handler


def free_port() -> int:
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def wait_debugger(port: int, timeout=10.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=1) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except Exception as exc:
            last = exc
            time.sleep(0.2)
    raise TimeoutError(f'chrome_debugger_unavailable: {last}')


def run_probe() -> dict:
    result = dict(ok=False, chrome=str(CHROME), isolated=True, engine='google_chrome_headless',
                  cases={}, errors=[], reports=[], notes=[])
    if not CHROME.is_file():
        result['errors'].append('chrome_missing')
        return result
    try:
        from playwright.sync_api import sync_playwright
        import asyncio
        import websockets
    except ImportError as exc:
        result['errors'].append(f'import_missing:{exc}')
        return result

    box = ReportBox()
    http_port = free_port()
    debug_port = free_port()
    server = ThreadingHTTPServer(('127.0.0.1', http_port), make_handler(box))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{http_port}'
    profile = Path(tempfile.mkdtemp(prefix='multichat02-chrome-'))
    result['profile'] = str(profile)
    result['origin'] = origin
    result['debug_port'] = debug_port
    proc = None
    try:
        proc = subprocess.Popen(
            [str(CHROME), f'--user-data-dir={profile}', '--headless=new',
             '--enable-unsafe-extension-debugging', f'--remote-debugging-port={debug_port}',
             '--no-first-run', '--no-default-browser-check', '--disable-sync',
             '--disable-background-networking', 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        version = wait_debugger(debug_port)
        result['browser'] = version.get('Browser')
        user_data_flag = str(profile).lower()
        if 'google\\chrome\\user data' in user_data_flag or 'google/chrome/user data' in user_data_flag:
            raise RuntimeError('refused_default_profile')

        async def load_extension():
            async with websockets.connect(version['webSocketDebuggerUrl']) as ws:
                await ws.send(json.dumps({
                    'id': 1, 'method': 'Extensions.loadUnpacked',
                    'params': {'path': str(EXT.resolve())},
                }))
                reply = json.loads(await ws.recv())
                if 'error' in reply:
                    raise RuntimeError(reply['error'])
                return reply['result']['id']

        extension_id = asyncio.run(load_extension())
        result['extension_id'] = extension_id

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(f'http://127.0.0.1:{debug_port}')
            context = browser.contexts[0]
            page_a = context.new_page()
            page_a.goto(f'{origin}/c/{PIN_A}', wait_until='domcontentloaded')
            report_a = box.wait_for(lambda row: row.get('pin') == PIN_A and row.get('event') == 'load')
            page_b = context.new_page()
            page_b.goto(f'{origin}/c/{PIN_B}', wait_until='domcontentloaded')
            report_b = box.wait_for(lambda row: row.get('pin') == PIN_B and row.get('event') == 'load')
            result['cases']['two_tabs'] = dict(
                a=report_a, b=report_b,
                distinct_tabs=report_a.get('tabId') != report_b.get('tabId'),
                distinct_documents=report_a.get('documentId') != report_b.get('documentId'),
                both_identified=bool(report_a.get('documentId') and report_b.get('documentId')),
            )

            before_reload = report_a.get('documentId')
            page_a.reload(wait_until='domcontentloaded')
            reloaded = box.wait_for(lambda row: row.get('pin') == PIN_A
                                    and row.get('event') == 'load'
                                    and row.get('documentId')
                                    and row.get('documentId') != before_reload)
            result['cases']['reload'] = dict(
                old_document=before_reload,
                new_document=reloaded.get('documentId'),
                same_tab=reloaded.get('tabId') == report_a.get('tabId'),
                document_changed=reloaded.get('documentId') != before_reload,
            )

            spa_before = reloaded.get('documentId')
            page_a.click('#spa')
            spa = box.wait_for(lambda row: row.get('event') == 'spa' and row.get('pin') == PIN_B)
            result['cases']['spa_a_to_b'] = dict(
                document_before=spa_before,
                document_after=spa.get('documentId'),
                document_kept=spa.get('documentId') == spa_before,
                pin_changed=spa.get('pin') == PIN_B,
                same_tab=spa.get('tabId') == reloaded.get('tabId'),
            )

            dup = context.new_page()
            dup.goto(f'{origin}/c/{PIN_A}', wait_until='domcontentloaded')
            known_tabs = {report_a.get('tabId'), report_b.get('tabId'), spa.get('tabId')}
            dup_report = box.wait_for(lambda row: row.get('pin') == PIN_A
                                      and row.get('event') == 'load'
                                      and row.get('tabId') not in known_tabs)
            result['cases']['duplicate_tab'] = dict(
                original_tab=report_a.get('tabId'),
                clone_tab=dup_report.get('tabId'),
                clone_document=dup_report.get('documentId'),
                same_pin=dup_report.get('pin') == PIN_A,
                new_tab=dup_report.get('tabId') != report_a.get('tabId'),
                new_document=dup_report.get('documentId') != before_reload,
                note='Opened a second page with the same local URL; Chrome UI Duplicate was not used.',
            )

            closed_tab = report_b.get('tabId')
            closed_document = report_b.get('documentId')
            page_b.close()
            time.sleep(0.4)
            reopen = context.new_page()
            reopen.goto(f'{origin}/g/g-p-TEAM1/c/{PIN_B}', wait_until='domcontentloaded')
            reopened = box.wait_for(lambda row: PIN_B in (row.get('href') or '')
                                    and row.get('event') == 'load'
                                    and row.get('tabId') != closed_tab)
            result['cases']['close_reopen'] = dict(
                closed_tab=closed_tab,
                closed_document=closed_document,
                new_tab=reopened.get('tabId'),
                new_document=reopened.get('documentId'),
                pin=reopened.get('pin'),
                tab_changed=reopened.get('tabId') != closed_tab,
                document_changed=reopened.get('documentId') != closed_document,
            )
            result['cases']['two_documents_one_pin'] = dict(
                pin=PIN_A,
                documents=sorted({row.get('documentId') for row in box.snapshot()
                                  if row.get('pin') == PIN_A and row.get('documentId')}),
            )
            result['reports'] = box.snapshot()
            result['ok'] = all([
                result['cases']['two_tabs']['distinct_tabs'],
                result['cases']['two_tabs']['both_identified'],
                result['cases']['reload']['document_changed'],
                result['cases']['spa_a_to_b']['document_kept'],
                result['cases']['spa_a_to_b']['pin_changed'],
                result['cases']['duplicate_tab']['new_tab'],
                result['cases']['close_reopen']['tab_changed'],
                result['cases']['close_reopen']['pin'] == PIN_B,
                len(result['cases']['two_documents_one_pin']['documents']) >= 2,
            ])
            browser.close()
    except Exception as exc:
        result['errors'].append(f'{type(exc).__name__}: {exc}')
        result['reports'] = box.snapshot()
    finally:
        server.shutdown()
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        result['notes'].append(
            'Frozen/discarded tab was not forced: headless Chrome does not reliably '
            'discard tabs without memory pressure.')
        result['notes'].append(
            'Pages are local fixtures, not chatgpt.com. Live pinOf() still requires '
            'https://chatgpt.com; this probe checks Chrome tabId/documentId only.')
        result['notes'].append(
            'User Chrome profile and the installed Bridge extension were not used.')
    return result


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'chrome_probe_result.json'
    data = run_probe()
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(ok=data['ok'], errors=data['errors'], browser=data.get('browser'),
                          cases={k: {kk: vv for kk, vv in v.items() if kk not in ('a', 'b')}
                                 for k, v in data.get('cases', {}).items()},
                          out=str(out)), ensure_ascii=False))
    return 0 if data['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
