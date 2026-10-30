"""Windows taskbar identity for Bridge React R1 (icon + pin relaunch).

Process-level AUMID alone is not enough when the host is pythonw: pinning the
live window still collapses to Python unless HWND AppUserModel.Relaunch*
points at a Bridge-owned command (preferably ReactR1Launcher.exe).
"""
from __future__ import annotations

import sys
from pathlib import Path

AUMID = "Yan.DS.BridgeReactR1Fixture"
DISPLAY_NAME = "Bridge — React (тестовый)"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def icon_path(root: Path | None = None) -> Path | None:
    base = root or repo_root()
    for name in ("react_r1_taskbar.ico", "app.ico", "bridge_taskbar.ico"):
        p = base / "launch" / name
        if p.is_file():
            return p
    return None


def launcher_exe(root: Path | None = None) -> Path | None:
    exe = (root or repo_root()) / "launch" / "ReactR1Launcher.exe"
    return exe if exe.is_file() else None


def relaunch_command(root: Path | None = None) -> str:
    """Prefer the stable WinExe stub so a pin never targets bare pythonw."""
    base = (root or repo_root()).resolve()
    exe = launcher_exe(base)
    if exe is not None:
        return f'"{exe}"'
    gui = base / "launch_react_gui.py"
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
    """Set AppUserModel props on a top-level HWND. None = ok; else short error."""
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
    """pywebview WinForms window → HWND property store."""
    try:
        form = window.native
        handle = form.Handle
        hwnd = int(handle.ToInt64()) if hasattr(handle, "ToInt64") else int(handle)
    except Exception as exc:  # noqa: BLE001
        return f"no native HWND: {exc}"
    if not hwnd:
        return "HWND not ready"
    return apply_to_hwnd(hwnd, root_dir=root_dir)
