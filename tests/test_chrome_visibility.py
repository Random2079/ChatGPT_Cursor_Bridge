from types import SimpleNamespace
import pytest
from bridge.cdp import window_visibility as visibility


def test_only_verified_profile_pids_are_selected(monkeypatch):
    import win32gui,win32process
    monkeypatch.setattr('bridge.cdp.launch.list_bridge_chrome_processes',lambda *a:[{'pid':111}])
    monkeypatch.setattr(win32gui,'EnumWindows',lambda cb,data:[cb(h,data) for h in (10,20)])
    monkeypatch.setattr(win32gui,'GetClassName',lambda h:'Chrome_WidgetWin_1')
    monkeypatch.setattr(win32process,'GetWindowThreadProcessId',lambda h:(0,111 if h==10 else 222))
    assert visibility.bridge_hwnds()==[10]


@pytest.mark.parametrize('after_ok',[True,False])
def test_hidden_main_verified_or_safe_fallback_no_automatic_retry(monkeypatch,after_ok):
    changes=[];reads=[]
    monkeypatch.setattr(visibility,'bridge_hwnds',lambda *a:[10])
    monkeypatch.setattr(visibility,'native_visibility',lambda hs,show:changes.append(show))
    def probe():reads.append(1);return dict(ok=len(reads)==1 or after_ok,pin='main')
    owner=visibility.BridgeChromeVisibility();result=owner.ensure_hidden('main','target',probe)
    assert result['status']==('hidden' if after_ok else 'fallback')
    assert changes==([False] if after_ok else [False,True])
    owner.ensure_hidden('main','target',lambda:pytest.fail('No auto retry'))


def test_explicit_show_stays_visible_for_authorization(monkeypatch):
    changes=[]
    monkeypatch.setattr(visibility,'bridge_hwnds',lambda *a:[10])
    monkeypatch.setattr(visibility,'native_visibility',lambda hs,show:changes.append(show))
    monkeypatch.setattr('bridge.cdp.launch.show_bridge_chrome_windows',lambda *a:{'ok':True})
    owner=visibility.BridgeChromeVisibility();owner.show()
    assert owner.ensure_hidden('main','t',lambda:pytest.fail('User asked to show'))['status']=='visible'
    assert changes==[True]
