"""Run fake-provider Tk tests on a private desktop without switching user desktops."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import uuid

user32 = ctypes.WinDLL('user32', use_last_error=True)
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
name = 'DispatcherOffline_' + uuid.uuid4().hex[:12]
desktop = user32.CreateDesktopW(name, None, None, 0, 0x01FF, None)
if not desktop:
    raise SystemExit('Private test desktop unavailable; user desktop was not used. Error=' + str(ctypes.get_last_error()))
try:
    if sys.argv[1:] == ['--probe']:
        print('Private desktop available; no SwitchDesktop, input, capture or clipboard calls.')
    else:
        startup = subprocess.STARTUPINFO()
        startup.lpDesktop = 'winsta0\\' + name
        env = dict(os.environ)
        env['DISPATCHER_NATIVE_TESTS'] = '1'
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'tests') + os.pathsep + env.get('PYTHONPATH', '')
        command = [sys.executable, '-m', 'pytest', '-p', 'dispatcher_test_isolation',
                   '-p', 'no:cacheprovider', '-q', '--tb=short', *sys.argv[1:]]
        result = subprocess.run(command, env=env, startupinfo=startup, timeout=240)
        sys.exit(result.returncode)
finally:
    user32.CloseDesktop(desktop)
