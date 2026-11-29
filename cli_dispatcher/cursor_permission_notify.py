"""Windows notification for an ACP request. Never activates a Bridge window."""
import ctypes
from ctypes import wintypes
import os
import threading
import time


class _NotifyIconData(ctypes.Structure):
    _fields_ = [
        ('size', wintypes.DWORD), ('window', wintypes.HWND), ('id', wintypes.UINT),
        ('flags', wintypes.UINT), ('callback', wintypes.UINT), ('icon', wintypes.HICON),
        ('tip', wintypes.WCHAR * 128), ('state', wintypes.DWORD), ('state_mask', wintypes.DWORD),
        ('info', wintypes.WCHAR * 256), ('timeout', wintypes.UINT),
        ('title', wintypes.WCHAR * 64), ('info_flags', wintypes.DWORD),
        ('guid', wintypes.DWORD * 4), ('balloon_icon', wintypes.HICON),
    ]


def notify_permission(sound, still_waiting):
    if os.name == 'nt':
        threading.Thread(target=_notify_windows, args=(sound, still_waiting),
                         name='bridge-permission-notification', daemon=True).start()


def _notify_windows(sound, still_waiting):
    try:
        shell, user = ctypes.windll.shell32, ctypes.windll.user32
        state = ctypes.c_int()
        # QUNS_ACCEPTS_NOTIFICATIONS. Skip presentation, full-screen and quiet time.
        if not still_waiting() or shell.SHQueryUserNotificationState(ctypes.byref(state)) or state.value != 5:
            return
        create = user.CreateWindowExW
        create.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p)
        create.restype = wintypes.HWND
        user.DestroyWindow.argtypes = (wintypes.HWND,)
        user.LoadIconW.argtypes = (wintypes.HINSTANCE, ctypes.c_void_p)
        user.LoadIconW.restype = wintypes.HICON
        show = shell.Shell_NotifyIconW
        show.argtypes = (wintypes.DWORD, ctypes.POINTER(_NotifyIconData))
        show.restype = wintypes.BOOL
        window = create(0, 'STATIC', 'Bridge', 0x80000000, 0, 0, 0, 0, None, None, None, None)
        if not window:
            return
        data = _NotifyIconData(size=ctypes.sizeof(_NotifyIconData), window=window, id=1,
                               flags=0x6, icon=user.LoadIconW(None, 32512), tip='Bridge')
        try:
            if not show(0, ctypes.byref(data)):  # NIM_ADD, icon and tooltip
                return
            if not still_waiting():
                return
            data.flags = 0x10  # NIF_INFO
            data.title = 'Bridge'
            data.info = 'CursorCLI ожидает разрешения. Запрос доступен в пульте Bridge.'
            data.info_flags = 0x91  # NIIF_INFO | NIIF_NOSOUND | NIIF_RESPECT_QUIET_TIME
            if not show(1, ctypes.byref(data)):  # NIM_MODIFY
                return
            if sound and not shell.SHQueryUserNotificationState(ctypes.byref(state)) and state.value == 5:
                try:
                    import winsound
                    winsound.PlaySound('SystemNotification', winsound.SND_ALIAS | winsound.SND_ASYNC |
                                       winsound.SND_NODEFAULT)
                except RuntimeError:
                    pass
            deadline = time.monotonic() + 10
            while still_waiting() and time.monotonic() < deadline:
                time.sleep(0.25)
        finally:
            show(2, ctypes.byref(data))  # NIM_DELETE
            user.DestroyWindow(window)
    except (AttributeError, OSError):
        pass
