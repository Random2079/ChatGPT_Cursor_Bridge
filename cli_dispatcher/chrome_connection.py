"""Single-flight, send-free Chrome bootstrap. Never activates native windows."""
from __future__ import annotations

import re
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from bridge.cdp.launch import (BRIDGE_CHROME_PROFILE, cdp_json_version,
                               start_bridge_chrome, minimize_bridge_chrome_windows,
                               show_bridge_chrome_windows)
from bridge.cdp.client import list_targets
from cli_dispatcher.chrome_setup import conversation_id, create_tab


def owns_bridge_endpoint(port, profile):
    """Refuse a foreign Chrome on the configured port; do not inspect its tabs."""
    if os.name != 'nt':
        return False  # This launcher is the Windows R2 path.
    try:
        command = ("Get-CimInstance Win32_Process -Filter \"Name = 'chrome.exe'\" | "
                   "Select-Object -ExpandProperty CommandLine | ConvertTo-Json -Compress")
        result = subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],
                                capture_output=True,text=True,timeout=8,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        rows = json.loads(result.stdout or '[]')
        if isinstance(rows,str):rows=[rows]
        for cmd in rows:
            if not isinstance(cmd,str) or '--type=' in cmd:
                continue
            if not re.search(r'--remote-debugging-port[= ]'+str(int(port))+r'(?:\s|$)',cmd):
                continue
            match = re.search(r'--user-data-dir=(?:"([^"]+)"|([^\s"]+))',cmd)
            if match and Path(match.group(1) or match.group(2)).resolve()==Path(profile).resolve():
                return True
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return False


def connect_chrome_readonly(pin: str, port=9222, *, profile: Path = BRIDGE_CHROME_PROFILE,
                            timeout=25, cancelled=lambda: False):
    from cli_dispatcher.desktop_r2 import _probe_chat_readonly, clear_readiness_cache
    if not re.fullmatch(r'[a-zA-Z0-9-]+', pin or ''):
        return dict(state='failed', message='Выберите конкретный чат GPT.')
    if cdp_json_version(port) and not owns_bridge_endpoint(port,profile):
        return dict(state='failed', message='Порт CDP занят другим профилем Chrome. Его окна не изменялись.')
    launch = start_bridge_chrome(port=port, profile=profile,
                                url='https://chatgpt.com/c/' + pin, background=True, windowless=True)
    if launch.get('error'):
        return dict(state='failed', message=launch['error'])
    if not owns_bridge_endpoint(port,profile):
        return dict(state='failed', message='Не удалось подтвердить отдельный профиль Chrome Bridge. Вкладки не изменялись.')
    # The owner explicitly wants the dedicated Chrome kept in the background,
    # including when it already exists. Never minimize an unverified profile.
    hidden = minimize_bridge_chrome_windows(port)
    if not hidden.get('ok'):
        return dict(state='failed', message='Не удалось свернуть Chrome Bridge. Подключение не готово.')
    deadline = time.monotonic() + timeout
    created = False
    last = {}
    while time.monotonic() < deadline and not cancelled():
        if not cdp_json_version(port):
            return dict(state='failed', message='Chrome Bridge запущен, но CDP недоступен.')
        pages = [t for t in list_targets(port) if t.get('type') == 'page']
        matches = [t for t in pages if conversation_id(t.get('url', '')) == pin]
        if len(matches) > 1:
            return dict(state='failed', message='Найдены две вкладки выбранного чата. Оставьте одну в Chrome Bridge.')
        if matches:
            last = _probe_chat_readonly(pin, port)
            if last.get('authorized'):
                clear_readiness_cache()
                return dict(state='connected', message='GPT подключён в фоне. Отправок не было.',
                            chat=last, started=bool(launch.get('started')))
        # A fresh launch already opened the URL. Do not duplicate its loading tab.
        elif launch.get('already') and not created:
            create_tab(port, 'https://chatgpt.com/c/' + pin, minimized=not pages)
            created = True
            hidden = minimize_bridge_chrome_windows(port)
            if not hidden.get('ok'):
                return dict(state='failed', message='Не удалось свернуть новое окно Chrome Bridge.')
        if any('/auth/' in t.get('url','') or '/log-in' in t.get('url','')
               or '/uc/' in t.get('url','') for t in pages):
            return dict(state='login_required', message='Войдите в ChatGPT в отдельном Chrome Bridge, затем нажмите «Подключить GPT».')
        time.sleep(.25)
    clear_readiness_cache()
    return dict(state='stopped' if cancelled() else 'not_ready', chat=last,
                message='Подключение остановлено.' if cancelled() else
                'GPT пока не готов. Проверьте вход в отдельном Chrome Bridge и повторите подключение.')


class ChromeConnection:
    def __init__(self, pin, port=9222, *, connector=connect_chrome_readonly):
        self.pin, self.port, self.connector = pin, port, connector
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.worker = None
        self.result = dict(state='idle', message='')

    def start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return dict(self.result)
            if self.cancel.is_set():
                return dict(state='stopped', message='Приложение закрывается.')
            self.result = dict(state='connecting', message='Подключаю GPT в фоне…')
            def work():
                try:
                    result = self.connector(self.pin, self.port, cancelled=self.cancel.is_set)
                except Exception:
                    result = dict(state='failed', message='Не удалось подключить Chrome Bridge. Проверьте вход и CDP.')
                with self.lock:
                    self.result = result
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return dict(self.result)

    def snapshot(self):
        with self.lock:
            return dict(self.result)

    def show_login(self):
        """Explicit owner action only; never called by background bootstrap."""
        if not owns_bridge_endpoint(self.port, BRIDGE_CHROME_PROFILE):
            raise ValueError('Не удалось подтвердить браузер Bridge. Другой браузер не открывался.')
        result = show_bridge_chrome_windows(self.port)
        if not result.get('ok'):
            raise ValueError('Не удалось показать браузер GPT. Повторите подключение.')
        return {}

    def close(self):
        self.cancel.set()
