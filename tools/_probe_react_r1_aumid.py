"""One-shot: stamp AUMID on React R1 shortcuts and read live HWND props."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cli_dispatcher.react_win_taskbar import (  # noqa: E402
    AUMID,
    DISPLAY_NAME,
    apply_to_hwnd,
    icon_path,
    relaunch_command,
)


def set_lnk_aumid(lnk: Path) -> None:
    import pythoncom
    from win32com.propsys import propsys, pscon
    from win32com.shell import shell

    shortcut = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    persist = shortcut.QueryInterface(pythoncom.IID_IPersistFile)
    persist.Load(str(lnk))
    store = shortcut.QueryInterface(propsys.IID_IPropertyStore)
    ico = icon_path()
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(AUMID))
    store.SetValue(
        pscon.PKEY_AppUserModel_RelaunchCommand,
        propsys.PROPVARIANTType(relaunch_command()),
    )
    store.SetValue(
        pscon.PKEY_AppUserModel_RelaunchDisplayNameResource,
        propsys.PROPVARIANTType(DISPLAY_NAME),
    )
    if ico:
        store.SetValue(
            pscon.PKEY_AppUserModel_RelaunchIconResource,
            propsys.PROPVARIANTType(f"{ico},0"),
        )
    store.Commit()
    persist.Save(str(lnk), True)


def stamp(path: Path) -> None:
    if not path.exists():
        print("missing", path)
        return
    tmp = Path.home() / "AppData" / "Local" / "Temp" / f"{path.stem}-aumid.lnk"
    tmp.write_bytes(path.read_bytes())
    set_lnk_aumid(tmp)
    path.write_bytes(tmp.read_bytes())
    tmp.unlink(missing_ok=True)
    print("wrote", path)


def bridge_hwnds() -> list[int]:
    user32 = ctypes.windll.user32
    found: list[int] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if "Bridge R1" in buf.value:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def main() -> int:
    desk = Path.home() / "OneDrive" / "Desktop" / "Bridge — React (тестовый).lnk"
    pin = (
        Path.home()
        / "AppData"
        / "Roaming"
        / "Microsoft"
        / "Internet Explorer"
        / "Quick Launch"
        / "User Pinned"
        / "TaskBar"
        / "Bridge — React (тестовый).lnk"
    )
    for p in (desk, pin):
        try:
            stamp(p)
        except Exception as exc:  # noqa: BLE001
            print("FAIL", p, exc)

    hwnds = bridge_hwnds()
    print("hwnds", hwnds)
    if not hwnds:
        return 0
    print("apply", apply_to_hwnd(hwnds[0]))
    from win32com.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreForWindow(hwnds[0], propsys.IID_IPropertyStore)
    print("ID", store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue())
    print("RELAUNCH", store.GetValue(pscon.PKEY_AppUserModel_RelaunchCommand).GetValue())
    print("NAME", store.GetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource).GetValue())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
