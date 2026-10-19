"""Probe and optionally start CDP endpoints — never kill user Chrome/Cursor."""

from __future__ import annotations

import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BRIDGE_CHROME_PROFILE = ROOT / ".chrome-bridge"
CHROME_PORT = 9222
CURSOR_PORT = 9226


def port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def cdp_json_version(port: int, timeout: float = 1.5) -> dict[str, Any] | None:
    """Return /json/version payload if a real CDP endpoint answers."""
    url = f"http://127.0.0.1:{port}/json/version"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            import json

            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(data, dict) and data.get("webSocketDebuggerUrl"):
                return data
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    return None


def probe_cdp(port: int) -> dict[str, Any]:
    listening = port_open("127.0.0.1", port)
    version = cdp_json_version(port) if listening else None
    return {
        "port": port,
        "listening": listening,
        "cdp_ok": bool(version),
        "browser": (version or {}).get("Browser"),
        "ws": (version or {}).get("webSocketDebuggerUrl"),
    }


def find_chrome_exe() -> Path | None:
    env = os.environ.get("CHROME_PATH") or os.environ.get("BRIDGE_CHROME_PATH")
    if env and Path(env).is_file():
        return Path(env)
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google/Chrome/Application/chrome.exe",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def start_bridge_chrome(
    *,
    port: int = CHROME_PORT,
    profile: Path = BRIDGE_CHROME_PROFILE,
    url: str = "https://chatgpt.com/",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Start a separate Chrome with dedicated Bridge profile + remote debugging.
    Does not touch the user's default Chrome profile. Does not kill processes.
    """
    _log = log or (lambda _m: None)
    if cdp_json_version(port):
        _log(f"Chrome CDP already up on :{port} — not starting another")
        return {"started": False, "already": True, "port": port}

    exe = find_chrome_exe()
    if not exe:
        return {
            "started": False,
            "already": False,
            "port": port,
            "error": "chrome.exe not found (set CHROME_PATH)",
        }

    profile.mkdir(parents=True, exist_ok=True)
    args = [
        str(exe),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        url,
    ]
    _log(f"Starting Bridge Chrome profile={profile} port={port}")
    # DETACHED — do not steal focus intentionally; Chrome may still open a window.
    creation = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    subprocess.Popen(  # noqa: S603
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=creation,
        close_fds=True,
    )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if cdp_json_version(port):
            return {"started": True, "already": False, "port": port}
        time.sleep(0.4)
    return {
        "started": False,
        "already": False,
        "port": port,
        "error": f"Chrome started but CDP :{port} not ready in 20s",
    }


def ensure_cdp_ready(
    *,
    chrome_port: int = CHROME_PORT,
    cursor_port: int = CURSOR_PORT,
    start_chrome_if_needed: bool = True,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Probe Chrome :9222 and Cursor :9226.
    May start Bridge Chrome profile if :9222 CDP is down.
    Never kills/restarts user Chrome or Cursor. Cursor is probe-only.
    """
    notes: list[str] = []
    chrome = probe_cdp(chrome_port)
    cursor = probe_cdp(cursor_port)

    if chrome["cdp_ok"]:
        notes.append(f"Chrome CDP OK :{chrome_port} ({chrome.get('browser') or 'unknown'})")
    elif chrome["listening"] and not chrome["cdp_ok"]:
        notes.append(
            f"Port :{chrome_port} is open but /json/version failed — not a usable CDP endpoint"
        )
    elif start_chrome_if_needed:
        launch = start_bridge_chrome(port=chrome_port, log=log)
        if launch.get("error"):
            notes.append(f"Bridge Chrome launch failed: {launch['error']}")
        elif launch.get("started"):
            notes.append(f"Started Bridge Chrome (.chrome-bridge) on :{chrome_port}")
        elif launch.get("already"):
            notes.append(f"Chrome CDP already on :{chrome_port}")
        chrome = probe_cdp(chrome_port)
        if chrome["cdp_ok"]:
            notes.append(f"Chrome CDP OK :{chrome_port} after launch")
    else:
        notes.append(
            f"Chrome CDP missing on :{chrome_port} — start Bridge profile or enable debugging"
        )

    if cursor["cdp_ok"]:
        notes.append(f"Cursor CDP OK :{cursor_port} ({cursor.get('browser') or 'unknown'})")
    elif cursor["listening"] and not cursor["cdp_ok"]:
        notes.append(
            f"Port :{cursor_port} listening but not CDP — already-running Cursor often "
            "cannot take a new --remote-debugging-port; restart Cursor with the flag manually"
        )
    else:
        notes.append(
            f"Cursor CDP missing on :{cursor_port} — will not auto-restart Cursor. "
            "Launch Cursor with --remote-debugging-port=9226 yourself, then Connect CDP again."
        )

    return {
        "chrome": chrome,
        "cursor": cursor,
        "chrome_ok": bool(chrome.get("cdp_ok")),
        "cursor_ok": bool(cursor.get("cdp_ok")),
        "notes": notes,
    }
