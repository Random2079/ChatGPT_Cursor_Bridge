import ctypes
import json
import os
from pathlib import Path
import threading

import pytest
from cli_dispatcher.atomic_state import write_state


def test_bounded_sharing_retry_and_no_state_deletion(tmp_path,monkeypatch):
    p=tmp_path/'state.json';p.write_text('original',encoding='utf-8')
    original=Path.replace;calls=[]
    def busy(source,target):
        calls.append(source)
        assert p.read_text()=='original'
        if len(calls)<3:
            error=PermissionError('sharing handle');error.winerror=5;raise error
        return original(source,target)
    monkeypatch.setattr(Path,'replace',busy)
    monkeypatch.setattr('cli_dispatcher.atomic_state.time.sleep',lambda _:None)
    write_state(p,'updated')
    assert p.read_text()=='updated' and len(calls)==3 and len(set(calls))==1


def test_permanent_denial_keeps_original_and_diagnostic_temporary(tmp_path,monkeypatch):
    p=tmp_path/'state.json';p.write_text('original',encoding='utf-8');calls=[]
    def denied(source,target):
        calls.append(source);error=PermissionError('held');error.winerror=32;raise error
    monkeypatch.setattr(Path,'replace',denied)
    monkeypatch.setattr('cli_dispatcher.atomic_state.time.sleep',lambda _:None)
    with pytest.raises(PermissionError):write_state(p,'replacement')
    assert len(calls)==8 and p.read_text()=='original'
    assert calls[0].read_text()=='replacement'


def test_unrelated_io_error_is_not_retried(tmp_path,monkeypatch):
    calls=[]
    def fail(source,target):
        calls.append(source);raise OSError('disk error')
    monkeypatch.setattr(Path,'replace',fail)
    with pytest.raises(OSError):write_state(tmp_path/'state.json','x')
    assert len(calls)==1


@pytest.mark.skipif(os.name!='nt',reason='Windows sharing semantics')
def test_real_windows_handle_without_share_delete_reproduces_winerror(tmp_path,monkeypatch):
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    p=tmp_path/'state.json';p.write_text('old',encoding='utf-8')
    handle=kernel.CreateFileW(str(p),0x80000000,3,None,3,0x80,None)
    assert handle!=wintypes.HANDLE(-1).value
    errors=[];original=Path.replace
    def observe(source,target):
        try:return original(source,target)
        except OSError as exc:errors.append(exc.winerror);raise
    monkeypatch.setattr(Path,'replace',observe)
    release=threading.Timer(.15,lambda:kernel.CloseHandle(handle));release.start()
    try:write_state(p,'new')
    finally:release.join()
    assert errors and set(errors)<={5,32,33} and p.read_text()=='new'
