"""Windows taskbar identity for the Tk Bridge window (icon + pin relaunch).

Without RelaunchIconResource, a pythonw host shows the generic Python icon on the
taskbar even when the Desktop .lnk has a custom .ico.
"""

from __future__ import annotations

import sys
from pathlib import Path

AUMID = "Yan.DS.ChatGPTCursorBridge"
DISPLAY_NAME = "ChatGPT Cursor Bridge"


def icon_path(repo_root: Path | None = None) -> Path | None:
    root = repo_root or Path(__file__).resolve().parent.parent
    for name in ("bridge_taskbar.ico", "app.ico"):
        p = root / "launch" / name
        if p.is_file():
            return p
    return None


def relaunch_command(repo_root: Path | None = None) -> str:
    root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
    gui = root / "launch_gui.py"
    exe = Path(sys.executable)
    # Prefer pythonw next to python.exe
    pyw = exe.with_name("pythonw.exe")
    if not pyw.is_file():
        pyw = exe
    return f'"{pyw}" "{gui}"'


def apply_to_tk_root(root, *, repo_root: Path | None = None) -> str | None:
    """
    Set AppUserModel properties on the toplevel HWND.
    Returns None on success, or a short error string (non-fatal for the app).
    """
    try:
        import ctypes

        from win32com.propsys import propsys, pscon
    except Exception as exc:  # noqa: BLE001
        return f"propsys unavailable: {exc}"

    try:
        root.update_idletasks()
        hwnd = int(root.winfo_id())
        hwnd = int(ctypes.windll.user32.GetAncestor(hwnd, 2) or hwnd)

        ico = icon_path(repo_root)
        if ico is None:
            return "no launch/*.ico"

        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(AUMID))
        store.SetValue(
            pscon.PKEY_AppUserModel_RelaunchCommand,
            propsys.PROPVARIANTType(relaunch_command(repo_root)),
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
