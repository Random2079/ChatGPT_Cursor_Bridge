"""Compare process identities without treating a reused PID as the same owner."""
import os
from pathlib import Path


def _observe(pid):
    if type(pid) is not int or pid <= 0:
        return 'unknown', None
    if os.name == 'nt':
        import ctypes as c
        from ctypes import wintypes as w

        kernel = c.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
        kernel.OpenProcess.restype = w.HANDLE
        kernel.CloseHandle.argtypes = (w.HANDLE,)
        kernel.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
        kernel.WaitForSingleObject.restype = w.DWORD
        kernel.GetProcessTimes.argtypes = (w.HANDLE, *(c.POINTER(w.FILETIME),) * 4)
        handle = kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return ('gone' if c.get_last_error() == 87 else 'unknown'), None
        try:
            times = [w.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(c.byref(value) for value in times)):
                return 'unknown', None
            start = times[0]
            stamp = f'win:{(start.dwHighDateTime << 32) | start.dwLowDateTime}'
            wait = kernel.WaitForSingleObject(handle, 0)
            if wait == 0:
                return 'gone', stamp
            return ('alive' if wait == 258 else 'unknown'), stamp
        finally:
            kernel.CloseHandle(handle)
    if not Path('/proc/sys/kernel/random/boot_id').is_file():
        return 'unknown', None
    try:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return ('gone' if fields[0] == 'Z' else 'alive'), f'proc:{boot}:{fields[19]}'
    except FileNotFoundError:
        return 'gone', None
    except (OSError, IndexError):
        return 'unknown', None


def process_creation(pid):
    return _observe(pid)[1]


def process_identity_state(pid, created):
    if not isinstance(created, str) or not created:
        return 'unknown'
    state, actual = _observe(pid)
    if state == 'alive' and actual != created:
        return 'reused'
    return state
