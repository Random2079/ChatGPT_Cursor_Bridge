"""Desktop launcher for Bridge React R1 fixture (double-click / shortcut).

Shows a clear message on failure instead of a silent pythonw exit.
Does not touch the Tk CLI Chat Dispatcher entrypoint.
"""
from __future__ import annotations

import ctypes
import os
import sys
import traceback
import winreg
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_LOG = _ROOT / "_react_fixture_launch_error.log"
_TITLE = "Bridge — React (тестовый)"
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _message(text: str, *, error: bool = True) -> None:
    flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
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
            "Другой режим (Tk / браузер) автоматически не подключается.\n\n"
            "Скачать: https://developer.microsoft.com/microsoft-edge/webview2/"
        )

    try:
        import webview  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Не установлен пакет pywebview.\n\n"
            "В том же Python, что запускает ярлык:\n"
            "  python -m pip install -r requirements-desktop.txt\n\n"
            f"Детали: {exc}"
        ) from exc


def main() -> int:
    # Must run before any HWND: same ID as ReactR1Launcher.exe / Desktop pin.
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from cli_dispatcher.react_win_taskbar import set_process_aumid

    set_process_aumid()
    try:
        _preflight()
        from desktop_fixture_main import main as fixture_main

        fixture_main()
        return 0
    except Exception as exc:
        detail = traceback.format_exc()
        try:
            _LOG.write_text(detail, encoding="utf-8")
        except OSError:
            pass
        _message(
            f"Не удалось запустить Bridge React (тестовый).\n\n"
            f"{exc}\n\n"
            f"Полный лог:\n{_LOG}"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
