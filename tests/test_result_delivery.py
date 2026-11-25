"""No live clipboard/notification/model calls: only injected OS boundaries."""
import base64
from types import SimpleNamespace

import pytest

from cli_dispatcher import result_delivery


@pytest.mark.parametrize('copy_fails,notify_fails',[(False,False),(True,False),(False,True),(True,True)])
def test_independent_delivery_errors(monkeypatch,copy_fails,notify_fails):
    calls=[]
    def copy(text):
        calls.append(('copy',text))
        if copy_fails:raise OSError('clipboard busy')
    def notify(copied):
        calls.append(('notify',copied))
        if notify_fails:raise OSError('notifications unavailable')
    monkeypatch.setattr(result_delivery,'copy_result',copy)
    monkeypatch.setattr(result_delivery,'notify_result',notify)
    result=result_delivery.deliver_result('FULL\n\nRESULT')
    assert calls==[('copy','FULL\n\nRESULT'),('notify',not copy_fails)]
    assert result['clipboard_status']==('error' if copy_fails else 'copied')
    assert result['notification_status']==('error' if notify_fails else 'submitted')
    assert bool(result['clipboard_error'])==copy_fails
    assert bool(result['notification_error'])==notify_fails


def test_hidden_native_notification_helper_and_failure(monkeypatch):
    monkeypatch.setattr(result_delivery,'os',SimpleNamespace(name='nt'))
    monkeypatch.setattr(result_delivery.subprocess,'CREATE_NO_WINDOW',0x08000000,raising=False)
    calls=[]
    def run(args,**kwargs):
        calls.append((args,kwargs));return SimpleNamespace(returncode=0,stderr=b'')
    monkeypatch.setattr(result_delivery.subprocess,'run',run)
    result_delivery.notify_result(True)
    args,options=calls[0]
    script=base64.b64decode(args[-1]).decode('utf-16-le')
    assert 'Ответ скопирован' in script and 'ShowBalloonTip' in script
    assert 'Hidden' in args and options['creationflags']==0x08000000
    assert options['timeout']==15 and 'SendKeys' not in script and '.Activate(' not in script
    monkeypatch.setattr(result_delivery.subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stderr=b'failure'))
    with pytest.raises(RuntimeError,match='notification failed'):result_delivery.notify_result(False)


@pytest.mark.parametrize('got',['exact\n\nanswer','different'])
def test_clipboard_exact_write_and_verification(monkeypatch,got):
    import pyperclip
    writes=[]
    monkeypatch.setattr('bridge.clipboard_util.write_clipboard',writes.append)
    monkeypatch.setattr(pyperclip,'paste',lambda:got)
    if got=='different':
        with pytest.raises(RuntimeError,match='подтвердить'):result_delivery.copy_result('exact\n\nanswer')
    else:result_delivery.copy_result('exact\n\nanswer')
    assert writes==['exact\n\nanswer']
