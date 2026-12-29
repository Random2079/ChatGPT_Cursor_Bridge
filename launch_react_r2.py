"""Safe desktop launcher for Bridge React R2 (DISARMED real adapters).

Separate from R1 fixture launcher/shortcuts. Does NOT arm Live Send.
Does NOT replace launch_react_gui.py / ReactR1Launcher / Tk Dispatcher.
"""
from __future__ import annotations

import ctypes
import os
import json
import re
import subprocess
import sys
import traceback
import winreg
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_LOG = _ROOT / "_react_r2_launch_error.log"
_TITLE = "Bridge"
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _append_launch_log(line: str) -> None:
    try:
        with _LOG.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    except OSError:
        pass


def _startup_log(event: str) -> None:
    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
    _append_launch_log(f"{timestamp} pid={os.getpid()} {event}")


def _message(text: str, *, error: bool = True) -> None:
    flags = 0x10 if error else 0x40
    ctypes.windll.user32.MessageBoxW(None, text, _TITLE, flags)


def _reg_pv(hive: int, path: str) -> str | None:
    try:
        with winreg.OpenKey(hive, path) as key:
            value, _ = winreg.QueryValueEx(key, "pv")
            text = str(value or "").strip()
            if text and text != "0.0.0.0":
                return text
    except OSError:
        return None
    return None


def _webview2_version() -> str | None:
    rel = rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"
    wow = rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"
    for hive, path in (
        (winreg.HKEY_LOCAL_MACHINE, wow),
        (winreg.HKEY_LOCAL_MACHINE, rel),
        (winreg.HKEY_CURRENT_USER, rel),
        (winreg.HKEY_CURRENT_USER, wow),
    ):
        found = _reg_pv(hive, path)
        if found:
            return found
    for folder in (
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "EdgeWebView"
        / "Application",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Microsoft"
        / "EdgeWebView"
        / "Application",
    ):
        if folder.is_dir() and any(folder.glob("*/msedgewebview2.exe")):
            return str(folder)
    return None


def _preflight() -> None:
    os.chdir(_ROOT)
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

    dist = _ROOT / "desktop_ui" / "dist" / "index.html"
    if not dist.is_file():
        raise RuntimeError(
            "Нет сборки React UI (desktop_ui/dist/index.html).\n\n"
            "В папке desktop_ui выполните:\n"
            "  npm ci\n"
            "  npm run build\n\n"
            f"Корень: {_ROOT}"
        )

    version = _webview2_version()
    if not version:
        raise RuntimeError(
            "WebView2 Runtime не найден.\n\n"
            "Установите «Microsoft Edge WebView2 Runtime» и повторите запуск.\n"
            f"Корень: {_ROOT}"
        )

    try:
        import webview  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Не установлен пакет pywebview.\n\n"
            "  python -m pip install -r requirements-desktop.txt\n\n"
            f"Детали: {exc}"
        ) from exc



def _command_uses_current_launcher(command: str) -> bool:
    expected = (_ROOT / 'launch_react_r2.py').resolve()
    for quoted, plain in re.findall(r'"([^\"]*)"|(\S+)', command):
        arg = quoted or plain
        if arg.lower().endswith('.py'):
            try:
                return Path(arg).is_absolute() and Path(arg).resolve() == expected
            except (OSError, ValueError):
                return False
    return False


def _window_belongs_to_current_root(hwnd: int) -> bool:
    from ctypes import wintypes
    pid = wintypes.DWORD()
    get_pid = ctypes.windll.user32.GetWindowThreadProcessId
    get_pid.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    get_pid.restype = wintypes.DWORD
    get_pid(hwnd, ctypes.byref(pid))
    if not pid.value:
        return False
    try:
        result = subprocess.run([
            'powershell', '-NoProfile', '-NonInteractive', '-Command',
            f'Get-CimInstance Win32_Process -Filter "ProcessId = {pid.value}" | '
            'Select-Object -ExpandProperty CommandLine | ConvertTo-Json -Compress'],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        command = json.loads(result.stdout or 'null')
        return isinstance(command, str) and _command_uses_current_launcher(command)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _focus_existing_r2() -> bool:
    """Product launcher action: restore only a specifically titled R2 window."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    titles = {'Bridge — проекты и задачи', 'Bridge R2 — проекты и задачи',
              'Bridge R2 — disposable hello (Live Send DISARMED)',
              'Bridge R2 — disposable hello (Live Send разрешён)'}
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _):
        text = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, text, len(text))
        if text.value in titles:
            windows.append(hwnd)
        return True
    callback = callback_type(collect)
    user32.EnumWindows(callback, 0)
    for hwnd in windows:
        if _window_belongs_to_current_root(hwnd):
            if not user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                return True  # R2 is preparing its first frame; do not expose the loader.
            user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)
            return bool(user32.SetForegroundWindow(hwnd))
    return False


def main() -> int:
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from cli_dispatcher.react_win_taskbar_r2 import set_process_aumid

    set_process_aumid()
    from cli_dispatcher.live_send_auth import disarm_live_send
    from cli_dispatcher.automatic_send_auth import reset_process_state
    disarm_live_send()
    reset_process_state()
    try:
        if any(arg.startswith('--live-send-confirm') for arg in sys.argv[1:]):
            raise ValueError('Safe R2 launcher stays DISARMED; use explicit desktop_main owner approval separately.')
        if not sys.argv[1:] and _focus_existing_r2():
            return 0
        _preflight()
        from desktop_main import main as r2_main

        _startup_log("launch.begin")
        r2_main(startup_log=_startup_log)
        return 0
    except Exception as exc:
        if str(exc) == 'Эти данные уже открыты другим окном Bridge.':
            if not _focus_existing_r2():
                _message('Данные использует другое окно Bridge. Если открыта старая версия, '
                         'закройте только её и откройте Bridge ярлыком с рабочего стола. '
                         'История и данные сохранятся.', error=False)
            return 0
        _startup_log("launch.error")
        _append_launch_log(traceback.format_exc())
        _message(
            f"Не удалось запустить Bridge React R2 (DISARMED).\n\n"
            f"{exc}\n\n"
            f"Полный лог:\n{_LOG}"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
