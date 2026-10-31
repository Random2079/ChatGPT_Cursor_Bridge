"""Windows taskbar identity for Bridge React R2 (separate from R1 fixture).

R2 must NOT share R1 AUMID / RelaunchCommand — pinning R2 must not reopen R1.
"""
from __future__ import annotations

import sys
from pathlib import Path

AUMID = "Yan.DS.BridgeReactR2Hello"
DISPLAY_NAME = "Bridge — React R2 (hello, DISARMED)"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def icon_path(root: Path | None = None) -> Path | None:
    base = root or repo_root()
    for name in ("react_r1_taskbar.ico", "app.ico", "bridge_taskbar.ico"):
        p = base / "launch" / name
        if p.is_file():
            return p
    return None


def relaunch_command(root: Path | None = None) -> str:
    """Relaunch R2 launcher only — never ReactR1Launcher / launch_react_gui."""
    base = (root or repo_root()).resolve()
    gui = base / "launch_react_r2.py"
    host = Path(sys.executable)
    pyw = host.with_name("pythonw.exe")
    if not pyw.is_file():
        pyw = host
    return f'"{pyw}" "{gui}"'


def set_process_aumid() -> None:
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(AUMID)
    except Exception:
        pass


def apply_to_hwnd(hwnd: int, *, root_dir: Path | None = None) -> str | None:
    try:
        import ctypes

        from win32com.propsys import propsys, pscon
    except Exception as exc:  # noqa: BLE001
        return f"propsys unavailable: {exc}"

    try:
        hwnd = int(ctypes.windll.user32.GetAncestor(int(hwnd), 2) or hwnd)
        ico = icon_path(root_dir)
        if ico is None:
            return "no launch/*.ico"

        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(AUMID))
        store.SetValue(
            pscon.PKEY_AppUserModel_RelaunchCommand,
            propsys.PROPVARIANTType(relaunch_command(root_dir)),
        )
        store.SetValue(
            pscon.PKEY_AppUserModel_RelaunchDisplayNameResource,
            propsys.PROPVARIANTType(DISPLAY_NAME),
        )
        store.SetValue(
            pscon.PKEY_AppUserModel_RelaunchIconResource,
            propsys.PROPVARIANTType(f"{ico},0"),
        )
        store.Commit()
        return None
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def apply_to_webview_window(window, *, root_dir: Path | None = None) -> str | None:
    try:
        form = window.native
        handle = form.Handle
        hwnd = int(handle.ToInt64()) if hasattr(handle, "ToInt64") else int(handle)
    except Exception as exc:  # noqa: BLE001
        return f"no native HWND: {exc}"
    if not hwnd:
        return "HWND not ready"
    return apply_to_hwnd(hwnd, root_dir=root_dir)
