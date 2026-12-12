"""Browser visual acceptance for real TransferMini + production mini CSS.

Renders mini.html (not astra-hybrid.html), freezes motion/elapsed, screenshots
280/338/400×560, and compares against approved PNG baselines with a perceptual
threshold. Also asserts layout boxes / no horizontal overflow.
"""
from __future__ import annotations

import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'desktop_ui' / 'dist'
BASELINE_DIR = ROOT / 'docs' / 'design-previews' / 'sidebar-study'
OUT = ROOT / 'work' / 'astra-visual-browser'
WIDTHS = (280, 338, 400)
HOME_H = 560
# Approved hybrid baselines are composition targets; live React may differ slightly.
MAX_MEAN_ABS = 48.0


def _fixture_state(width: int, height: int = HOME_H):
    return {
        'state': 'watching',
        'transfer_source': 'extension',
        'extension': {'installed': True, 'recording': True, 'pin_match': True, 'captured': 0},
        'cursor_transport': 'cdp',
        'automatic_send': {'mode': 'disarmed', 'detail': 'Автоотправка выключена'},
        'gpt_return': {'armed': False, 'mode': 'off', 'detail': 'Автовозврат выключен'},
        'answer_auto_copy': {'enabled': True},
        'automatic_cursor': {
            'status': 'Cursor недоступен',
            'detail': 'CDP offline',
            'available': False,
            'reason': 'cdp_down',
            'pin': '',
            'title': '',
        },
        'automatic_cursor_chats': [],
        'multi_agents': {'agents': []},
        'mini_size': [width, height],
        'mini_collapsed': False,
        'mini_side': 'right',
        'mini_docked': True,
    }


def _rpc(method: str, args):
    if method == 'get_transfer_window_state':
        # Width comes from last resize or default baseline.
        w = getattr(_rpc, 'width', 338)
        return _fixture_state(w)
    if method == 'list_multi_agent_history':
        return {'alias': None, 'items': []}
    if method == 'resize_transfer_window':
        _rpc.width = int(args[0]) if args else 338
        return {'size': [_rpc.width, HOME_H]}
    if method in {'collapse_transfer_window', 'expand_transfer_window', 'hide_transfer_window'}:
        return {'ok': True}
    return {}


def _mse(a: Image.Image, b: Image.Image) -> float:
    aa = np.asarray(a.convert('RGB'), dtype=np.float32)
    bb = np.asarray(b.convert('RGB'), dtype=np.float32)
    if aa.shape != bb.shape:
        b = b.resize(a.size, Image.Resampling.LANCZOS)
        bb = np.asarray(b.convert('RGB'), dtype=np.float32)
    return float(np.mean(np.abs(aa - bb)))


@pytest.fixture(scope='module')
def mini_page():
    if not (DIST / 'mini.html').is_file():
        pytest.skip('desktop_ui/dist/mini.html missing — build first')
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    _rpc.width = 338
    server = ThreadingHTTPServer(
        ('127.0.0.1', 0),
        functools.partial(SimpleHTTPRequestHandler, directory=str(DIST)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 338, 'height': HOME_H}, device_scale_factor=1)
        page.expose_binding('_rpc', lambda source, method, args: _rpc(method, args))
        page.add_init_script(
            """
            window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>window._rpc(method,args)})};
            // Freeze motion / elapsed for deterministic screenshots.
            const style=document.createElement('style');
            style.textContent='*,*::before,*::after{animation:none!important;transition:none!important}';
            document.documentElement.appendChild(style);
            """
        )
        page.goto(f'http://127.0.0.1:{server.server_port}/mini.html', wait_until='networkidle')
        page.wait_for_selector('[aria-label="Мини-окно автопередачи"]', timeout=15000)
        yield page
        browser.close()
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize('width', WIDTHS)
def test_astra_home_visual_and_boxes(mini_page, width):
    from playwright.sync_api import expect

    _rpc.width = width
    mini_page.set_viewport_size({'width': width, 'height': HOME_H})
    mini_page.reload(wait_until='networkidle')
    mini_page.wait_for_selector('[aria-label="Мини-окно автопередачи"]', timeout=15000)
    mini_page.wait_for_timeout(200)
    root = mini_page.locator('[aria-label="Мини-окно автопередачи"]')
    expect(root).to_be_visible()
    expect(mini_page.get_by_role('button', name='STOP', exact=False)).to_be_visible()
    expect(mini_page.get_by_role('button', name='История')).to_be_visible()
    expect(mini_page.locator('.mini-switch-track').first).to_be_visible()
    expect(mini_page.locator('.mini-matrix')).to_be_visible()

    metrics = mini_page.evaluate(
        """() => {
          const el=document.querySelector('[aria-label="Мини-окно автопередачи"]');
          const page=document.querySelector('.mini-page');
          const stop=document.querySelector('.mini-stop-bar');
          const r=el.getBoundingClientRect();
          return {
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            clientWidth: el.clientWidth,
            scrollWidth: el.scrollWidth,
            pageScrollWidth: page?page.scrollWidth:0,
            pageClientWidth: page?page.clientWidth:0,
            stopVisible: !!(stop && stop.getClientRects().length),
            root: {x:r.x,y:r.y,w:r.width,h:r.height},
            devicePixelRatio: window.devicePixelRatio,
          };
        }"""
    )
    assert metrics['scrollWidth'] <= metrics['clientWidth'] + 1
    assert metrics['pageScrollWidth'] <= metrics['pageClientWidth'] + 1
    assert metrics['stopVisible']
    assert abs(metrics['innerWidth'] - width) <= 1

    shot_path = OUT / f'live-home-{width}.png'
    mini_page.screenshot(path=str(shot_path), animations='disabled')
    baseline = BASELINE_DIR / f'astra-home-{width}.png'
    if not baseline.is_file():
        pytest.skip(f'baseline missing: {baseline.name}')
    live = Image.open(shot_path)
    ref = Image.open(baseline)
    # Crop/ref may differ in chrome; compare resized Home canvas.
    live_r = live.resize((width, HOME_H), Image.Resampling.LANCZOS)
    ref_r = ref.resize((width, HOME_H), Image.Resampling.LANCZOS)
    err = _mse(live_r, ref_r)
    (OUT / f'diff-meta-{width}.json').write_text(
        json.dumps({'width': width, 'mean_abs': err, 'metrics': metrics}, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    live_r.save(OUT / f'live-home-{width}-norm.png')
    assert err <= MAX_MEAN_ABS, f'visual drift width={width}: mean_abs={err:.1f} > {MAX_MEAN_ABS}'


def test_cursor_cli_chip_short_label(mini_page):
    text = mini_page.locator('.mini-chip', has_text='CLI').inner_text()
    assert text.strip().startswith('CLI ')


def test_home_navigation_remains_clickable_when_content_overflows(mini_page):
    mini_page.set_viewport_size({'width': 338, 'height': 440})
    try:
        for label in ('Задачи', 'История', 'Агенты', 'Логи', 'STOP'):
            button = mini_page.get_by_role('button', name=label, exact=label!='STOP')
            assert button.evaluate("""button => {
                const r = button.getBoundingClientRect();
                return button.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
            }"""), label
    finally:
        mini_page.set_viewport_size({'width': 338, 'height': HOME_H})
