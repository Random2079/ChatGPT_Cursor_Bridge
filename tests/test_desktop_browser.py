"""Browser GUI integration with real DesktopService/runner and injected fixtures."""
import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
from cli_dispatcher.desktop_service import DesktopApi
from cli_dispatcher.desktop_fixture import FixtureProvider
from tests.test_desktop_service import setup, until


@pytest.fixture
def page(setup):
    from playwright.sync_api import sync_playwright
    root=Path(__file__).resolve().parents[1]/'desktop_ui'/'dist'
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(SimpleHTTPRequestHandler,directory=str(root)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    service=setup[0];api=DesktopApi(service)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':960,'height':620})
        page.expose_binding('_rpc',lambda source,method,args:getattr(api,method)(*args))
        page.add_init_script('window.pywebview={api:new Proxy({}, {get:(_,method)=>(...args)=>window._rpc(method,args)})}')
        page.goto(f'http://127.0.0.1:{server.server_port}/')
        yield page
        browser.close()
    server.shutdown();server.server_close()


def test_browser_complete_and_reload(page,setup):
    from playwright.sync_api import expect
    s,p,_=setup
    page.get_by_role('button',name='Начать работу',exact=True).click()
    confirm=page.get_by_role('button',name='Подтвердить и запустить')
    expect(confirm).to_be_visible();assert not s.store.list()
    confirm.click()
    expect(page.get_by_role('heading',name='Работа завершена')).to_be_visible(timeout=15000)
    expect(page.get_by_role('region',name='Итоговый отчёт')).to_contain_text('PASS:')
    task=s.current_task
    page.reload()
    expect(page.get_by_role('heading',name='Работа завершена')).to_be_visible()
    assert len(s.store.list())==1 and s.current_task==task
    for w in (1280,960,720):
        page.set_viewport_size({'width':w,'height':620})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('fault',['uncertain','json'])
def test_browser_error_and_no_replay(page,setup,fault):
    from playwright.sync_api import expect
    s,p,_=setup
    pair=[FixtureProvider(p,'coordinator',.01,fault),FixtureProvider(p,'cursor',.01)]
    s.factory=lambda _:pair
    page.get_by_role('button',name='Начать работу',exact=True).click()
    page.get_by_role('button',name='Подтвердить и запустить').click()
    expect(page.get_by_role('heading',name='Нужно решение')).to_be_visible(timeout=15000)
    assert page.locator('.stages li[data-status=done]').count()==0
    page.reload();expect(page.get_by_role('heading',name='Нужно решение')).to_be_visible()
    assert pair[0].calls==1 and pair[1].calls==0


def test_browser_stop_and_cancel(page,setup):
    from playwright.sync_api import expect
    s,p,_=setup
    s.factory=lambda p:(FixtureProvider(p,'coordinator',2),FixtureProvider(p,'cursor',2))
    page.get_by_role('button',name='Начать работу',exact=True).click()
    page.get_by_role('button',name='Отмена',exact=True).click()
    assert not s.store.list()
    page.get_by_role('button',name='Начать работу',exact=True).click()
    page.get_by_role('button',name='Подтвердить и запустить').click()
    page.get_by_role('button',name='Остановить',exact=True).click()
    # RELEASE.2: pills GPT/Cursor also carry role="status", so the bare role locator
    # is ambiguous now. The feedback line is still a <p role="status">.
    expect(page.locator('p[role=status]').filter(has_text='Остановлено')).to_be_visible(timeout=15000)
    assert page.locator('.stages li[data-status=done]').count()==0
