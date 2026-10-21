"""Windows taskbar identity for CLI Chat Dispatcher (icon + pin relaunch).

Without AppUserModelID + Relaunch* on the HWND, pinning a pythonw window
collapses to a generic Python button that relaunches bare pythonw.
"""

from __future__ import annotations

import sys
from pathlib import Path

AUMID = "Yan.DS.CliChatDispatcher"
DISPLAY_NAME = "CLI Chat Dispatcher"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def icon_path(root: Path | None = None) -> Path | None:
    base = root or repo_root()
    for name in ("dispatcher_taskbar.ico", "app.ico", "bridge_taskbar.ico"):
        p = base / "launch" / name
        if p.is_file():
            return p
    return None


def relaunch_command(root: Path | None = None) -> str:
    base = (root or repo_root()).resolve()
    gui = base / "launch_gui.py"
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if not pyw.is_file():
        pyw = exe
    return f'"{pyw}" "{gui}"'


def apply_to_tk_root(root, *, root_dir: Path | None = None) -> str | None:
    """Set AppUserModel props on toplevel HWND. None = ok; else short error."""
    try:
        import ctypes

        from win32com.propsys import propsys, pscon
    except Exception as exc:  # noqa: BLE001
        return f"propsys unavailable: {exc}"

    try:
        root.update_idletasks()
        hwnd = int(root.winfo_id())
        hwnd = int(ctypes.windll.user32.GetAncestor(hwnd, 2) or hwnd)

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
