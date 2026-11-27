"""Probe and optionally start CDP endpoints — never kill user Chrome/Cursor."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BRIDGE_CHROME_PROFILE = ROOT / ".chrome-bridge"
CHROME_PORT = 9222
CURSOR_PORT = 9226

# Cursor may still raise its own window on first start; we avoid OS focus APIs.
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
)


@dataclass
class ChromeOwnership:
    """Session ownership of a Chrome instance Bridge itself launched."""

    owned: bool = False
    pid: int | None = None
    port: int | None = None
    profile: str | None = None


_chrome_ownership = ChromeOwnership()
_chrome_ownership_lock = threading.Lock()


def chrome_ownership_snapshot() -> ChromeOwnership:
    """Copy of current session ownership (owned only if this process launched Chrome)."""
    with _chrome_ownership_lock:
        return ChromeOwnership(
            owned=_chrome_ownership.owned,
            pid=_chrome_ownership.pid,
            port=_chrome_ownership.port,
            profile=_chrome_ownership.profile,
        )


def _clear_chrome_ownership() -> None:
    with _chrome_ownership_lock:
        _chrome_ownership.owned = False
        _chrome_ownership.pid = None
        _chrome_ownership.port = None
        _chrome_ownership.profile = None


def _record_launched_chrome(*, pid: int, port: int, profile: Path) -> None:
    with _chrome_ownership_lock:
        _chrome_ownership.owned = True
        _chrome_ownership.pid = int(pid)
        _chrome_ownership.port = int(port)
        _chrome_ownership.profile = str(Path(profile).resolve())


def _cmdline_matches_bridge_endpoint(cmd: str, port: int, profile: Path) -> bool:
    if not cmd or "--type=" in cmd:
        return False
    if not re.search(
        rf"--remote-debugging-port[= ]{int(port)}(?:\s|$)",
        cmd,
        re.I,
    ):
        return False
    match = re.search(r'--user-data-dir=(?:"([^"]+)"|([^\s"]+))', cmd, re.I)
    if not match:
        return False
    raw = match.group(1) or match.group(2)
    try:
        return Path(raw).resolve() == Path(profile).resolve()
    except OSError:
        return False


def list_bridge_chrome_processes(
    port: int = CHROME_PORT,
    profile: Path = BRIDGE_CHROME_PROFILE,
) -> list[dict[str, Any]]:
    """
    Browser chrome.exe rows for Bridge profile + debugging port.
    Excludes utility/renderer (--type=). Never kills.
    """
    if os.name != "nt":
        return []
    try:
        command = (
            "Get-CimInstance Win32_Process -Filter \"Name = 'chrome.exe'\" | "
            "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
        )
        result = subprocess.run(  # noqa: S603
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
            ],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
        raw = (result.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        rows = data if isinstance(data, list) else [data]
        out: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            cmd = str(row.get("CommandLine") or "")
            if not _cmdline_matches_bridge_endpoint(cmd, port, profile):
                continue
            try:
                pid_i = int(row.get("ProcessId"))
            except (TypeError, ValueError):
                continue
            out.append({"pid": pid_i, "commandline": cmd})
        return out
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def owns_bridge_chrome_endpoint(
    port: int = CHROME_PORT,
    profile: Path = BRIDGE_CHROME_PROFILE,
) -> bool:
    """True when a Bridge-profile Chrome is listening with the given CDP port."""
    return bool(list_bridge_chrome_processes(port, profile))


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            result = subprocess.run(  # noqa: S603
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    f"Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue | "
                    "Select-Object -ExpandProperty Id",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_CREATE_NO_WINDOW,
            )
            return bool((result.stdout or "").strip())
        except (OSError, subprocess.SubprocessError):
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _terminate_process_tree(pid: int, *, force: bool = False) -> dict[str, Any]:
    """Terminate one PID tree. Never uses image-name kill (no /IM chrome.exe)."""
    if pid <= 0:
        return {"ok": False, "error": "invalid pid"}
    if os.name != "nt":
        try:
            os.kill(pid, 15)
            return {"ok": True, "pid": pid, "forced": False}
        except OSError as exc:
            return {"ok": False, "pid": pid, "error": str(exc)}
    args = ["taskkill", "/PID", str(int(pid)), "/T"]
    if force:
        args.append("/F")
    try:
        result = subprocess.run(  # noqa: S603
            args,
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=_CREATE_NO_WINDOW,
        )
        return {
            "ok": result.returncode == 0,
            "pid": pid,
            "forced": force,
            "returncode": result.returncode,
            "stdout": (result.stdout or "").strip(),
            "stderr": (result.stderr or "").strip(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "pid": pid, "forced": force, "error": str(exc)}


def _cdp_browser_close(port: int) -> dict[str, Any]:
    """Best-effort Browser.close on the CDP endpoint Bridge owns."""
    try:
        from bridge.cdp.client import SyncCdp, browser_ws_url
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    try:
        client = SyncCdp(browser_ws_url(port), enable_runtime=False)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"browser ws: {exc}"}
    try:
        client.call("Browser.close", {})
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


def stop_owned_bridge_chrome(
    *,
    port: int = CHROME_PORT,
    profile: Path = BRIDGE_CHROME_PROFILE,
    wait_s: float = 12.0,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Stop Chrome only if this Bridge process launched it.

    Attach-to-existing → no-op. Never kills by image name. Foreign profile on
    the same port is refused. On failure logs a diagnostic and leaves processes alone.
    """
    _log = log or (lambda _m: None)
    snap = chrome_ownership_snapshot()
    if not snap.owned:
        _log("Chrome teardown: skip (not Bridge-owned this session)")
        return {
            "stopped": False,
            "reason": "not_owned",
            "port": port,
            "port_free": not port_open("127.0.0.1", port),
        }

    owned_procs = list_bridge_chrome_processes(port, profile)
    if not owned_procs:
        # Owned flag set but Bridge profile not on this port — refuse foreign kill.
        if cdp_json_version(port) or port_open("127.0.0.1", port):
            msg = (
                f"Chrome teardown diagnostic: session marked owned (pid={snap.pid}) "
                f"but :{port} is not the Bridge profile {Path(profile).resolve()} — "
                "refusing kill of foreign/unknown process"
            )
            _log(msg)
            _clear_chrome_ownership()
            return {
                "stopped": False,
                "reason": "foreign_or_mismatch",
                "port": port,
                "message": msg,
                "port_free": False,
            }
        _log("Chrome teardown: owned Chrome already exited; port free")
        _clear_chrome_ownership()
        return {
            "stopped": False,
            "reason": "already_exited",
            "port": port,
            "port_free": True,
        }

    target_pids = sorted({int(p["pid"]) for p in owned_procs})
    # Prefer the recorded launch PID when it is still one of the Bridge browsers.
    if snap.pid and snap.pid in target_pids:
        kill_order = [snap.pid] + [p for p in target_pids if p != snap.pid]
    else:
        kill_order = target_pids

    graceful = _cdp_browser_close(port)
    if graceful.get("ok"):
        _log(f"Chrome teardown: Browser.close sent on :{port}")
    else:
        _log(
            "Chrome teardown diagnostic: Browser.close failed "
            f"({graceful.get('error') or 'unknown'}); will try owned PID tree only"
        )

    deadline = time.monotonic() + max(0.5, float(wait_s))
    while time.monotonic() < deadline:
        if not list_bridge_chrome_processes(port, profile) and not cdp_json_version(port):
            _clear_chrome_ownership()
            _log(f"Chrome teardown: owned Chrome stopped; :{port} free")
            return {
                "stopped": True,
                "reason": "graceful",
                "port": port,
                "pids": kill_order,
                "port_free": True,
            }
        time.sleep(0.25)

    # Still alive — terminate only verified Bridge-profile PIDs (never /IM).
    kill_results: list[dict[str, Any]] = []
    still = list_bridge_chrome_processes(port, profile)
    for pid in [p["pid"] for p in still]:
        soft = _terminate_process_tree(int(pid), force=False)
        kill_results.append(soft)
        if _pid_alive(int(pid)):
            hard = _terminate_process_tree(int(pid), force=True)
            kill_results.append(hard)

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not list_bridge_chrome_processes(port, profile) and not cdp_json_version(port):
            _clear_chrome_ownership()
            _log(f"Chrome teardown: owned PID tree stopped; :{port} free")
            return {
                "stopped": True,
                "reason": "terminated",
                "port": port,
                "pids": kill_order,
                "kills": kill_results,
                "port_free": True,
            }
        time.sleep(0.25)

    leftover = list_bridge_chrome_processes(port, profile)
    msg = (
        f"Chrome teardown diagnostic: owned Chrome did not exit cleanly "
        f"(pids left={[p['pid'] for p in leftover]}, port_open="
        f"{port_open('127.0.0.1', port)}); foreign processes were not targeted"
    )
    _log(msg)
    # Keep ownership cleared so a later retry does not thrash foreign PIDs.
    _clear_chrome_ownership()
    return {
        "stopped": False,
        "reason": "timeout",
        "port": port,
        "pids": kill_order,
        "kills": kill_results,
        "message": msg,
        "port_free": not port_open("127.0.0.1", port),
    }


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


def status_label(ok: bool, *, port: int, detail: str = "") -> str:
    """Short GUI badge text."""
    base = f"{'OK' if ok else '—'} :{port}"
    return f"{base} {detail}".strip() if detail else base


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


def find_cursor_exe() -> Path | None:
    env = os.environ.get("CURSOR_PATH") or os.environ.get("BRIDGE_CURSOR_PATH")
    if env and Path(env).is_file():
        return Path(env)
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        local / "Programs" / "cursor" / "Cursor.exe",
        local / "Programs" / "Cursor" / "Cursor.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Cursor" / "Cursor.exe",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def list_cursor_processes() -> list[dict[str, Any]]:
    """
    Best-effort list of running Cursor.exe processes (Windows).
    Never kills. Returns [{pid, name, commandline, has_cdp_flag}].
    """
    if os.name != "nt":
        return []
    try:
        # PowerShell: avoid focus; CREATE_NO_WINDOW hides console flash.
        ps = (
            "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
            "Where-Object { $_.Name -match '^Cursor(\\.exe)?$' } | "
            "Select-Object ProcessId, Name, ExecutablePath, CommandLine | "
            "ConvertTo-Json -Compress"
        )
        creation = _CREATE_NO_WINDOW
        proc = subprocess.run(  # noqa: S603
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps,
            ],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=creation,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        import json

        data = json.loads(raw)
        rows = data if isinstance(data, list) else [data]
        out: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            cmd = str(row.get("CommandLine") or "")
            pid = row.get("ProcessId")
            try:
                pid_i = int(pid)
            except (TypeError, ValueError):
                continue
            out.append(
                {
                    "pid": pid_i,
                    "name": str(row.get("Name") or "Cursor.exe"),
                    "executable": str(row.get("ExecutablePath") or ""),
                    "commandline": cmd,
                    "has_cdp_flag": bool(
                        re.search(r"--remote-debugging-port\s*=?\s*9226", cmd, re.I)
                    ),
                }
            )
        return out
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def diagnose_cursor(port: int = CURSOR_PORT) -> dict[str, Any]:
    """
    Classify Cursor CDP situation. Never starts/kills processes.

    action:
      None — ready
      offer_start — Cursor not running; GUI may offer launch with CDP flag
      offer_restart — running without usable CDP; GUI may offer guided restart
                    (user closes Cursor manually; we never kill)
    """
    probe = probe_cdp(port)
    procs = list_cursor_processes()
    running = len(procs) > 0
    with_flag = [p for p in procs if p.get("has_cdp_flag")]
    preferred = find_cursor_exe()
    preferred_key = str(preferred.resolve()).casefold() if preferred else ""
    running_exes = sorted({
        str(Path(p["executable"]).resolve())
        for p in procs if p.get("executable")
    }, key=str.casefold)
    main_exes = sorted({
        str(Path(p["executable"]).resolve())
        for p in procs
        if p.get("executable") and "--type=" not in str(p.get("commandline") or "")
    }, key=str.casefold)
    wrong_install = bool(
        preferred_key and main_exes
        and all(item.casefold() != preferred_key for item in main_exes)
    )

    if probe.get("cdp_ok"):
        if wrong_install:
            return {
                "probe": probe,
                "processes": procs,
                "running": running,
                "state": "wrong_install",
                "action": "offer_restart",
                "preferred_exe": str(preferred),
                "running_exes": running_exes,
                "message": (
                    "CDP отвечает, но запущена другая установка Cursor. "
                    "Закрой Cursor обычным способом и нажми «Восстановить подключения» — "
                    "Bridge запустит актуальную пользовательскую установку с CDP."
                ),
            }
        return {
            "probe": probe,
            "processes": procs,
            "running": running,
            "state": "ready",
            "action": None,
            "preferred_exe": str(preferred) if preferred else "",
            "running_exes": running_exes,
            "message": f"Cursor CDP OK :{port}",
        }

    if not running:
        return {
            "probe": probe,
            "processes": procs,
            "running": False,
            "state": "not_running",
            "action": "offer_start",
            "preferred_exe": str(preferred) if preferred else "",
            "running_exes": running_exes,
            "message": (
                f"Cursor не запущен. Можно стартовать с --remote-debugging-port={port} "
                "(откроется окно Cursor)."
            ),
        }

    # Running but CDP not usable. Current Cursor Desktop builds (e.g. 3.32.x) reject
    # --remote-debugging-port; treating that as an endless restart loop is wrong.
    preferred_running = bool(
        preferred_key and main_exes and any(item.casefold() == preferred_key for item in main_exes)
    )
    if preferred_running or (running and not wrong_install):
        flag_note = (
            f"Флаг CDP в командной строке есть, но :{port} не отвечает. "
            if with_flag else
            f"Процесс запущен без рабочего Desktop CDP (:{port}). "
        )
        return {
            "probe": probe,
            "processes": procs,
            "running": True,
            "state": "desktop_cdp_unsupported",
            "action": None,
            "preferred_exe": str(preferred) if preferred else "",
            "running_exes": running_exes,
            "message": (
                flag_note
                + "Официальный Desktop CDP на этой сборке Cursor не поддержан / недоступен. "
                "Bridge не будет крутить бесконечный restart-loop. "
                "Рабочая альтернатива — Cursor CLI/ACP с --resume / session/load "
                "существующей CLI-сессии (это не присоединение к IDE DOM-чату)."
            ),
        }

    # Fallback for odd process lists without a preferred path match.
    if with_flag:
        msg = (
            f"Cursor запущен с флагом CDP, но :{port} не отвечает. "
            "Сохрани работу, закрой Cursor вручную, затем Connect CDP снова."
        )
    else:
        msg = (
            f"Cursor уже запущен БЕЗ CDP (:{port} недоступен). "
            "Уже открытый процесс обычно не принимает новый --remote-debugging-port. "
            "Сохрани несохранённое, закрой Cursor сам — Bridge НИЧЕГО не убивает. "
            "После закрытия можно запустить Cursor с CDP из GUI."
        )
    return {
        "probe": probe,
        "processes": procs,
        "running": True,
        "state": "running_without_cdp",
        "action": "offer_restart",
        "preferred_exe": str(preferred) if preferred else "",
        "running_exes": running_exes,
        "message": msg,
    }


def start_cursor_with_cdp(
    *,
    port: int = CURSOR_PORT,
    wait_s: float = 25.0,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Start Cursor.exe with --remote-debugging-port only if no Cursor process is running.
    Never kills existing processes. Returns error if still running.
    """
    _log = log or (lambda _m: None)
    if cdp_json_version(port):
        _log(f"Cursor CDP already up on :{port}")
        return {"started": False, "already": True, "port": port, "cdp_ok": True}

    still = list_cursor_processes()
    if still:
        pids = ", ".join(str(p["pid"]) for p in still[:8])
        return {
            "started": False,
            "already": False,
            "port": port,
            "cdp_ok": False,
            "error": (
                f"Cursor still running (pid {pids}). "
                "Close it yourself (save work), then retry — Bridge will not kill it."
            ),
            "processes": still,
        }

    exe = find_cursor_exe()
    if not exe:
        return {
            "started": False,
            "already": False,
            "port": port,
            "cdp_ok": False,
            "error": "Cursor.exe not found (set CURSOR_PATH)",
        }

    args = [str(exe), f"--remote-debugging-port={port}"]
    _log(f"Starting Cursor with CDP :{port} ({exe})")
    process = subprocess.Popen(  # noqa: S603
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=_DETACHED,
        close_fds=True,
    )
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if cdp_json_version(port):
            return {"started": True, "already": False, "port": port, "cdp_ok": True}
        exit_code = process.poll()
        if exit_code is not None and exit_code != 0:
            return {
                "started": False, "already": False, "port": port, "cdp_ok": False,
                "error": (
                    "Cursor завершился при запуске с CDP. "
                    "Эта версия Cursor может не поддерживать порт отладки; "
                    "запустите Cursor обычным ярлыком."
                ),
            }
        time.sleep(0.5)
    return {
        "started": True,
        "already": False,
        "port": port,
        "cdp_ok": False,
        "error": f"Cursor started but CDP :{port} not ready in {wait_s:.0f}s",
    }


def set_bridge_chrome_window_state(
    port: int = CHROME_PORT,
    *,
    state: str = "normal",
    left: int = 80,
    top: int = 80,
    width: int = 1280,
    height: int = 900,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Show or hide Bridge Chrome windows via CDP (profile .chrome-bridge only).

    ``state``: ``normal`` (show on-screen) or ``minimized`` (hide to taskbar).
    Does not touch the user's personal Chrome. Non-fatal on partial failure.
    """
    _log = log or (lambda _m: None)
    want = (state or "normal").strip().lower()
    if want not in ("normal", "minimized"):
        return {"ok": False, "changed": 0, "error": f"bad state={state!r}"}
    if not cdp_json_version(port):
        return {"ok": False, "changed": 0, "error": f"no CDP on :{port}"}
    try:
        from bridge.cdp.client import SyncCdp, browser_ws_url, list_targets
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "changed": 0, "error": str(exc)}

    changed = 0
    errors: list[str] = []
    try:
        cdp = SyncCdp(browser_ws_url(port), enable_runtime=False)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "changed": 0, "error": f"browser ws: {exc}"}
    try:
        seen_windows: set[int] = set()
        for t in list_targets(port):
            if t.get("type") != "page":
                continue
            tid = t.get("id")
            if not tid:
                continue
            try:
                win = cdp.call("Browser.getWindowForTarget", {"targetId": tid})
                wid = win.get("windowId")
                if wid is None or int(wid) in seen_windows:
                    continue
                seen_windows.add(int(wid))
                bounds: dict[str, Any] = {"windowState": want}
                if want == "normal":
                    bounds.update(
                        {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
                    )
                cdp.call(
                    "Browser.setWindowBounds",
                    {"windowId": int(wid), "bounds": bounds},
                )
                changed += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
    finally:
        try:
            cdp.close()
        except Exception:  # noqa: BLE001
            pass
    _log(f"Bridge Chrome windowState={want} :{port} windows={changed}")
    return {
        "ok": changed > 0 or not errors,
        "changed": changed,
        "state": want,
        "minimized": changed if want == "minimized" else 0,
        "error": "; ".join(errors[:3]) if errors and changed == 0 else None,
    }


def minimize_bridge_chrome_windows(
    port: int = CHROME_PORT,
    *,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Hide Bridge Chrome to taskbar (CDP minimize)."""
    return set_bridge_chrome_window_state(port, state="minimized", log=log)


def show_bridge_chrome_windows(
    port: int = CHROME_PORT,
    *,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Bring Bridge Chrome on-screen for manual /c/ setup (explicit user action)."""
    return set_bridge_chrome_window_state(port, state="normal", log=log)


_created_bridge_tab = None


def created_bridge_tab(port, profile, browser_ws):
    receipt = _created_bridge_tab
    if (receipt and receipt['port'] == port
            and receipt['profile'] == str(Path(profile).resolve())
            and receipt['browser_ws'] == browser_ws):
        return dict(receipt)
    return None


def start_bridge_chrome(
    *,
    port: int = CHROME_PORT,
    profile: Path = BRIDGE_CHROME_PROFILE,
    url: str = "https://chatgpt.com/",
    log: Callable[[str], None] | None = None,
    background: bool = False,
    windowless: bool = False,
) -> dict[str, Any]:
    """
    Start a separate Chrome with dedicated Bridge profile + remote debugging.
    Does not touch the user's default Chrome profile. Does not kill processes.

    ``windowless=True``: start without a native startup window, then create a
    minimized window via CDP with explicit focus=False. Fail closed if unsupported.
    Existing CDP windows are never minimized, activated or navigated here.
    ``background=True`` alone retains the legacy minimized launch.
    Not full headless / not taskbar-free: CDP ``windowState`` has no hidden mode,
    ``--headless`` breaks ChatGPT composer/TXT attach, and OS-hide experiments
    previously dropped upload-menu rows. Keep verified minimized + no-focus.
    """
    _log = log or (lambda _m: None)
    if cdp_json_version(port):
        # Attach to existing — do not claim ownership (close must not kill it).
        _clear_chrome_ownership()
        _log(f"Chrome CDP already up on :{port} — not starting another (attach, not owned)")
        out: dict[str, Any] = {
            "started": False,
            "already": True,
            "owned": False,
            "port": port,
        }
        return out

    if port_open("127.0.0.1", port):
        _clear_chrome_ownership()
        return {
            "started": False,
            "owned": False,
            "port": port,
            "error": f"Port :{port} occupied by a non-CDP endpoint",
        }

    exe = find_chrome_exe()
    if not exe:
        return {
            "started": False,
            "already": False,
            "owned": False,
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
        "--window-size=1280,900",
        "--window-position=80,80",
    ]
    # Do not start minimized when background=False — user must see setup UI.
    if windowless:
        args.append("--no-startup-window")
    elif background:
        args.append("--start-minimized")
    if not windowless:
        args.append(url)
    _log(
        f"Starting Bridge Chrome profile={profile} port={port}"
        + (" background" if background else " visible-setup")
    )
    startup = None
    if background and os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 7  # SW_SHOWMINNOACTIVE: do not steal the user's focus.
    proc = subprocess.Popen(  # noqa: S603
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=_DETACHED,
        startupinfo=startup,
        close_fds=True,
    )
    launch_pid = int(getattr(proc, "pid", 0) or 0)
    if launch_pid > 0:
        _record_launched_chrome(pid=launch_pid, port=port, profile=profile)
    else:
        _clear_chrome_ownership()
        return {
            "started": False,
            "already": False,
            "owned": False,
            "port": port,
            "error": "Chrome Popen returned no PID — refusing ownership claim",
        }
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if cdp_json_version(port):
            out = {
                "started": True,
                "already": False,
                "owned": True,
                "pid": launch_pid,
                "port": port,
                "background": background,
            }
            if windowless:
                from bridge.cdp.client import SyncCdp, browser_ws_url
                launch_browser_ws = browser_ws_url(port)
                client = SyncCdp(launch_browser_ws, enable_runtime=False)
                try:
                    target = client.call('Target.createTarget', {
                        'url': url, 'background': True, 'focus': False,
                        'newWindow': True, 'windowState': 'minimized'}, timeout=8)
                    if not target.get('targetId'):
                        raise RuntimeError('background target was not created')
                finally:
                    client.close()  # No visible/activation fallback.
                out['background_target'] = target['targetId']
                global _created_bridge_tab
                _created_bridge_tab = dict(port=port, profile=str(Path(profile).resolve()),
                    browser_ws=launch_browser_ws, target_id=target['targetId'], url=url)
            elif background:
                time.sleep(0.6)
                out["minimize"] = minimize_bridge_chrome_windows(port, log=_log)
            else:
                time.sleep(0.4)
                out["show"] = show_bridge_chrome_windows(port, log=_log)
            return out
        time.sleep(0.4)
    # Launch attempted but CDP never came up — keep ownership so close can still
    # reap the orphaned Bridge-profile process tree if it matches.
    return {
        "started": False,
        "already": False,
        "owned": True,
        "pid": launch_pid,
        "port": port,
        "error": f"Chrome started but CDP :{port} not ready in 20s",
    }


def ensure_cdp_ready(
    *,
    chrome_port: int = CHROME_PORT,
    cursor_port: int = CURSOR_PORT,
    start_chrome_if_needed: bool = True,
    start_cursor_if_needed: bool = False,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Probe Chrome :9222 and Cursor :9226.
    May start Bridge Chrome profile if :9222 CDP is down.
    Cursor: by default diagnose only (GUI asks before start).
    Set start_cursor_if_needed=True only after user confirmed and Cursor is not running.
    Never kills/restarts user Chrome or Cursor.
    """
    notes: list[str] = []
    chrome = probe_cdp(chrome_port)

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

    cursor_diag = diagnose_cursor(cursor_port)
    cursor = cursor_diag["probe"]
    notes.append(cursor_diag["message"])

    if start_cursor_if_needed and cursor_diag.get("action") == "offer_start":
        launched = start_cursor_with_cdp(port=cursor_port, log=log)
        if launched.get("error"):
            notes.append(f"Cursor launch: {launched['error']}")
        elif launched.get("cdp_ok"):
            notes.append(f"Cursor CDP OK :{cursor_port} after launch")
        cursor_diag = diagnose_cursor(cursor_port)
        cursor = cursor_diag["probe"]

    return {
        "chrome": chrome,
        "cursor": cursor,
        "chrome_ok": bool(chrome.get("cdp_ok")),
        "cursor_ok": bool(cursor.get("cdp_ok")),
        "cursor_diag": cursor_diag,
        "notes": notes,
        "chrome_status": status_label(bool(chrome.get("cdp_ok")), port=chrome_port),
        "cursor_status": status_label(
            bool(cursor.get("cdp_ok")),
            port=cursor_port,
            detail=(cursor_diag.get("state") or "") if not cursor.get("cdp_ok") else "",
        ),
    }
