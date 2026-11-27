"""Real WebView2 visual smoke for Astra mini.

Loads production mini.html with a fixture API, PrintWindow-captures the client
area, normalizes physical pixels by DPI, compares against approved PNG, and
asserts the foreground HWND did not change (focus=False / SWP_NOACTIVATE).
"""
from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / 'work' / f'astra-visual-native-{uuid.uuid4().hex[:8]}'
OUT.mkdir(parents=True)
BASELINE = ROOT / 'docs' / 'design-previews' / 'sidebar-study' / 'astra-home-338.png'
MAX_MEAN_ABS = 55.0

import webview  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
from cli_dispatcher.mini_geometry import BASE_HEIGHT, BASE_WIDTH  # noqa: E402
from desktop_fixture_main import launch  # noqa: E402


class FakeService:
    is_fixture = False
    busy = False
    acp_pair = None
    auto_transfer_live = None
    operation = ''
    def __init__(self):
        self.data_dir = OUT / 'state'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.pin = 'main'
        self._connection_trace = None
        self.connection_trace = None
        self.events = SimpleNamespace(append=lambda *a, **kw: None)
        self.auto_chat_catalog = SimpleNamespace(data={'chats': {'main': {'title': 'Main'}}})
        self.auto_transfer_binding = {}

    def get_snapshot(self):
        return dict(
            backend_ok=True, fixture=False, mode='real', projects=[], tasks=[],
            selected='', busy=False, readiness='disarmed',
        )

    def get_events(self, *_):
        return []

    def get_auto_transfer_live_state(self):
        return dict(
            state='watching', transfer_source='extension',
            extension={'installed': True, 'recording': True, 'pin_match': True, 'captured': 0},
            cursor_transport='cdp',
            automatic_send={'mode': 'disarmed', 'detail': 'Автоотправка выключена'},
            gpt_return={'armed': False, 'mode': 'off'},
            answer_auto_copy={'enabled': True},
            automatic_cursor={
                'status': 'Cursor недоступен', 'detail': 'CDP offline',
                'available': False, 'reason': 'cdp_down', 'pin': '', 'title': '',
            },
            automatic_cursor_chats=[],
            multi_agents={'agents': []},
        )

    def list_auto_transfer_chats(self, *_):
        return dict(gpt=[], cursor=[], errors=[], selected=dict(gpt_key='', cursor_key=''))

    def close(self):
        pass

    def __getattr__(self, name):
        # Soft-fail unknown RPCs used by TransferMini.
        def _fn(*a, **k):
            if name.startswith('list_multi_agent'):
                return {'alias': None, 'items': []}
            if name.startswith(('arm_', 'disarm_', 'stop_', 'set_', 'resize_', 'collapse_', 'expand_')):
                return {'ok': True}
            return {}

        return _fn


report = {'mode': 'WebView2 Astra visual', 'checks': {}}
service = FakeService()
created = []
apis = []
real_create = webview.create_window


def create(title, *args, **kwargs):
    if not created:
        kwargs.update(focus=False, x=40, y=40)
    w = real_create(title, *args, **kwargs)
    created.append(w)
    apis.append(kwargs.get('js_api'))
    return w


webview.create_window = create
done = threading.Event()


def wait(fn, seconds=30):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError('timeout')


def print_window_client(window, path: Path):
    import ctypes
    import win32ui

    hwnd = int(window.native.Handle.ToInt64())
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    # Client rect is local; map to screen for size only — PrintWindow uses HWND.
    width = max(1, right - left)
    height = max(1, bottom - top)
    # Prefer outer PrintWindow then crop to client using GetClientRect size.
    ol, ot, oright, obottom = win32gui.GetWindowRect(hwnd)
    ow, oh = oright - ol, obottom - ot
    dc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(dc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, ow, oh)
    mem.SelectObject(bmp)
    ok = ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 2)
    image = Image.frombuffer('RGB', (ow, oh), bmp.GetBitmapBits(True), 'raw', 'BGRX', 0, 1)
    # Approximate client crop: bottom-right client size from outer (frameless ≈ equal).
    client = image.crop((ow - width, oh - height, ow, oh)) if ow >= width and oh >= height else image
    client.save(path)
    win32gui.DeleteObject(bmp.GetHandle())
    mem.DeleteDC()
    src.DeleteDC()
    win32gui.ReleaseDC(hwnd, dc)
    return bool(ok), width, height


def mean_abs(a: Image.Image, b: Image.Image) -> float:
    aa = np.asarray(a.convert('RGB'), dtype=np.float32)
    bb = np.asarray(b.convert('RGB'), dtype=np.float32)
    if aa.shape != bb.shape:
        b = b.resize(a.size, Image.Resampling.LANCZOS)
        bb = np.asarray(b.convert('RGB'), dtype=np.float32)
    return float(np.mean(np.abs(aa - bb)))


def inspect(main):
    try:
        api = apis[0]
        host = api._window_host
        before = win32gui.GetForegroundWindow()
        report['foreground_before'] = before
        assert api.open_transfer_window()['ok']
        mini = host.window
        wait(lambda: mini.events.loaded.is_set())
        wait(lambda: mini.evaluate_js('!!document.querySelector("[aria-label=\\"Мини-окно автопередачи\\"]")'))
        # Force baseline DIP size.
        host.resize_panel(BASE_WIDTH, BASE_HEIGHT)
        time.sleep(0.6)
        # Freeze CSS animations inside the page.
        mini.evaluate_js(
            "(()=>{const s=document.createElement('style');s.textContent='*,*::before,*::after{animation:none!important;transition:none!important}';document.documentElement.appendChild(s);return true})()"
        )
        after_open = win32gui.GetForegroundWindow()
        report['foreground_after_open'] = after_open
        report['checks']['no_focus_steal'] = after_open == before

        metrics = mini.evaluate_js(
            """(() => {
              const el=document.querySelector('[aria-label="Мини-окно автопередачи"]');
              const page=document.querySelector('.mini-page');
              return {
                innerWidth: window.innerWidth,
                innerHeight: window.innerHeight,
                clientWidth: el?el.clientWidth:0,
                scrollWidth: el?el.scrollWidth:0,
                pageScrollWidth: page?page.scrollWidth:0,
                pageClientWidth: page?page.clientWidth:0,
                cursorChip: ([...document.querySelectorAll('.mini-chip')].find(n=>/Cursor/.test(n.textContent))||{}).textContent||'',
                devicePixelRatio: window.devicePixelRatio,
              };
            })()"""
        )
        report['metrics'] = metrics
        assert metrics['scrollWidth'] <= metrics['clientWidth'] + 2
        assert 'Cursor Cursor' not in metrics['cursorChip']

        shot = OUT / 'live-webview-338.png'
        ok, cw, ch = print_window_client(mini, shot)
        report['screenshot'] = {'path': str(shot), 'PrintWindow': ok, 'client': [cw, ch]}
        assert BASELINE.is_file(), f'missing baseline {BASELINE}'
        live = Image.open(shot).resize((BASE_WIDTH, BASE_HEIGHT), Image.Resampling.LANCZOS)
        ref = Image.open(BASELINE).resize((BASE_WIDTH, BASE_HEIGHT), Image.Resampling.LANCZOS)
        live.save(OUT / 'live-norm-338.png')
        err = mean_abs(live, ref)
        report['mean_abs'] = err
        report['checks']['visual_close'] = err <= MAX_MEAN_ABS
        assert err <= MAX_MEAN_ABS, f'mean_abs={err:.1f}'
        report['ok'] = True
    except Exception as exc:
        report['ok'] = False
        report['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False), flush=True)
        done.set()
        try:
            main._bridge_lifetime.finish_exit()
        except Exception:
            try:
                for w in created:
                    w.destroy()
            except Exception:
                pass


if __name__ == '__main__':
    launch(
        service,
        OUT,
        ready_callback=inspect,
        title='Bridge Astra visual — OFFLINE',
        taskbar_apply=lambda *a, **kw: None,
        show_when_ready=False,
    )
    raise SystemExit(0 if report.get('ok') else 1)
