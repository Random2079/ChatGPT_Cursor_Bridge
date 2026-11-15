"""Offline developer entrypoint. Only disposable projects and fake agents."""
from __future__ import annotations
import argparse
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from cli_dispatcher.desktop_fixture import FixtureProvider, create_fixture, fixture_command
from cli_dispatcher.desktop_service import DesktopApi, DesktopService


def make_service(root: Path, *, delay=1.0):
    root = root.resolve()
    marker = root / 'BRIDGE_R1_FIXTURE'
    if root.exists() and not marker.exists():
        raise RuntimeError('Нужна новая папка fixture, а не существующая рабочая папка')
    root.mkdir(parents=True, exist_ok=True)
    marker.write_text('Disposable R1 data only', encoding='utf-8')
    index = root / 'projects.json'
    if index.exists():
        projects = [Path(p).resolve() for p in json.loads(index.read_text(encoding='utf-8'))]
        if any(not p.is_relative_to(root / 'projects') for p in projects):
            raise ValueError('Fixture project escaped data root')
    else:
        projects = [create_fixture(root / 'projects') for _ in range(2)]
        index.write_text(json.dumps([str(p) for p in projects]), encoding='utf-8')
    return DesktopService(root / 'state', projects,
        lambda p: (FixtureProvider(p, 'coordinator', delay), FixtureProvider(p, 'cursor', delay)),
        fixture_command())


def launch(service, root, *, ready_callback=None,
           title='Bridge R1 — тестовые агенты, без отправки',
           taskbar_apply=None, show_when_ready=False):
    import webview
    dist = Path(__file__).parent / 'desktop_ui' / 'dist' / 'index.html'
    if not dist.is_file():
        raise RuntimeError('Нет сборки UI. Выполните npm ci и npm run build в desktop_ui.')
    webview.settings['ALLOW_DOWNLOADS'] = False
    webview.settings['ALLOW_FILE_URLS'] = False
    shown = threading.Event()
    host_closed = threading.Event()
    startup_failed = threading.Event()
    reveal_lock = threading.Lock()

    def reveal():
        if not show_when_ready:
            return
        with reveal_lock:
            if not shown.is_set() and not host_closed.is_set():
                window.show()
                shown.set()
                service.events.append('ui-startup', 'status', 'Интерфейс готов')

    def choose_folder():
        result = window.create_file_dialog(webview.FileDialog.FOLDER)
        return result[0] if result else ''
    def choose_analysis_file():
        result = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False, file_types=('JSON (*.json)',))
        return result[0] if result else ''
    window = webview.create_window(title,
        str(dist), js_api=DesktopApi(service, on_ui_ready=reveal, on_choose_folder=choose_folder,
            on_choose_analysis_file=choose_analysis_file), width=1100, height=780,
        min_size=(600, 450), text_select=True, zoomable=True, hidden=show_when_ready)
    window.events.closed += lambda: host_closed.set()

    def startup_watch():
        if not shown.wait(30) and not host_closed.is_set():
            startup_failed.set()
            window.destroy()

    if show_when_ready:
        window.events.before_show += lambda: threading.Thread(target=startup_watch, daemon=True).start()

    closing = threading.Event()

    def on_close():
        if not service.get_snapshot()['busy']:
            return True
        if closing.is_set():
            return False
        if window.create_confirmation_dialog('Завершить работу?',
                'Остановить текущую тестовую задачу и закрыть окно?'):
            closing.set()
            service.stop_task(service.operation)
            def wait_close():
                while service.get_snapshot()['busy']:
                    time.sleep(.1)
                window.destroy()
            threading.Thread(target=wait_close, daemon=True).start()
        return False
    window.events.closing += on_close
    # Only local assets enter this privileged window. Engine-level navigation guard
    # is installed synchronously before the form becomes visible.
    def guard():
        # Taskbar identity before the form is shown (AUMID + Relaunch* → pin ≠ pythonw).
        # R2 passes its own apply fn so relaunch never opens R1 fixture.
        try:
            apply = taskbar_apply
            if apply is None:
                from cli_dispatcher.react_win_taskbar import apply_to_webview_window as apply
            apply(window, root_dir=Path(__file__).resolve().parent)
        except Exception:
            pass
        form = window.native
        browser = form.browser.webview
        origin = {'value': None}
        def navigating(sender, args):
            from urllib.parse import urlsplit
            uri = urlsplit(str(args.Uri))
            allowed = uri.scheme == 'http' and uri.hostname in ('127.0.0.1', 'localhost')
            current = (uri.scheme, uri.netloc)
            if allowed and origin['value'] is None:
                origin['value'] = current
            if not allowed or current != origin['value']:
                args.Cancel = True
        browser.NavigationStarting += navigating
    window.events.before_show += guard
    if ready_callback:
        window.events.loaded += lambda: threading.Thread(target=ready_callback, args=(window,), daemon=True).start()
    try:
        webview.start(gui='edgechromium', debug=False, http_server=True,
                      storage_path=str(root / 'webview'))
        if startup_failed.is_set():
            raise RuntimeError('Интерфейс Bridge не подготовился за 30 секунд. Переоткройте приложение.')
    finally:
        # Stop active work + flush events before any Chrome teardown.
        host_closed.set()
        if service.busy:
            service.stop_task(service.operation)
            if service.worker is not None:
                service.worker.join()
        try:
            service.close()
        finally:
            # Belt-and-suspenders: ownership-aware; no-op if attach/foreign/not launched.
            try:
                from bridge.cdp.launch import stop_owned_bridge_chrome
                stop_owned_bridge_chrome(
                    log=lambda m: service.events.append(
                        service.operation or '', 'chrome_teardown', m, source='host'
                    )
                )
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path,
                        default=Path(tempfile.gettempdir()) / 'Bridge-React-R1-demo')
    args = parser.parse_args()
    launch(make_service(args.data_dir), args.data_dir)


if __name__ == '__main__':
    main()
