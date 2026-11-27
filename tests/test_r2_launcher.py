"""R2 launcher routing, no real windows or providers."""
import sys
import pytest
import launch_react_r2 as launcher

@pytest.fixture
def isolated_launcher(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'argv', ['launch_react_r2.py'])
    monkeypatch.setattr('cli_dispatcher.react_win_taskbar_r2.set_process_aumid', lambda: None)
    monkeypatch.setattr(launcher, '_LOG', tmp_path/'error.log')
    monkeypatch.setattr(launcher, '_message', lambda *a, **k: None)


def test_second_click_only_focuses_existing_r2(isolated_launcher, monkeypatch):
    monkeypatch.setattr(launcher, '_focus_existing_r2', lambda: True)
    monkeypatch.setattr(launcher, '_preflight', lambda: pytest.fail('must not start backend twice'))
    assert launcher.main() == 0
    assert not launcher._LOG.exists()


def test_startup_race_is_not_reported_as_launch_failure(isolated_launcher, monkeypatch):
    monkeypatch.setattr(launcher, '_focus_existing_r2', lambda: False)
    def locked(): raise RuntimeError('Эти данные уже открыты другим окном Bridge.')
    monkeypatch.setattr(launcher, '_preflight', locked)
    messages=[]
    monkeypatch.setattr(launcher, '_message', lambda text, **kw: messages.append((text,kw)))
    assert launcher.main() == 0
    assert messages[0][1]['error'] is False
    assert not launcher._LOG.exists()


def test_real_startup_error_remains_visible(isolated_launcher, monkeypatch):
    monkeypatch.setattr(launcher, '_focus_existing_r2', lambda: False)
    def broken(): raise RuntimeError('missing WebView')
    monkeypatch.setattr(launcher, '_preflight', broken)
    assert launcher.main() == 1
    assert 'missing WebView' in launcher._LOG.read_text(encoding='utf-8')


def test_desktop_start_leaves_chrome_for_manual_connect(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import desktop_main

    opened = []
    service = SimpleNamespace(get_snapshot=lambda: {},
                              ensure_connection=lambda: pytest.fail('Chrome launch at startup'))
    monkeypatch.setattr(sys, 'argv', ['desktop_main.py', '--data-dir', str(tmp_path)])
    monkeypatch.setattr(desktop_main, 'set_r2_aumid', lambda: None)
    monkeypatch.setattr(desktop_main, 'make_r3_service', lambda *args, **kwargs: service)
    monkeypatch.setattr(desktop_main, 'launch', lambda obj, *_args, **_kw: opened.append(obj))
    desktop_main.main()
    assert opened == [service]
    assert service.connection.snapshot()['state'] == 'idle'


def test_window_command_must_use_current_checkout(monkeypatch,tmp_path):
    monkeypatch.setattr(launcher,'_ROOT',tmp_path/'main bridge')
    current=tmp_path/'main bridge'/'launch_react_r2.py'
    old=tmp_path/'old bridge'/'launch_react_r2.py'
    assert launcher._command_uses_current_launcher(f'"pythonw.exe" "{current}"')
    assert not launcher._command_uses_current_launcher(f'"pythonw.exe" "{old}"')
    assert not launcher._command_uses_current_launcher(f'"pythonw.exe" "{old}" --argument "{current}"')
    assert not launcher._command_uses_current_launcher('pythonw.exe launch_react_r2.py')
    assert not launcher._command_uses_current_launcher(f'"pythonw.exe" "{current}.bak"')


def test_foreign_window_is_not_activated_and_new_title_is_recognized(monkeypatch):
    from types import SimpleNamespace
    calls=[]
    def find(*a):return 0
    def iconic(hwnd):return False
    def visible(hwnd):return True
    def show(hwnd,state):calls.append(('show',hwnd,state))
    def foreground(hwnd):calls.append(('foreground',hwnd));return True
    def text(hwnd,buffer,size):buffer.value='Bridge R2 — проекты и задачи'
    def enum(callback,data):
        callback(11,0);callback(22,0)
    user=SimpleNamespace(FindWindowW=find,IsIconic=iconic,IsWindowVisible=visible,
                         ShowWindow=show,SetForegroundWindow=foreground,GetWindowTextW=text,EnumWindows=enum)
    monkeypatch.setattr(launcher.ctypes.windll,'user32',user)
    monkeypatch.setattr(launcher,'_window_belongs_to_current_root',lambda hwnd:hwnd==22)
    assert launcher._focus_existing_r2()
    assert calls==[('show',22,5),('foreground',22)]


def test_main_taskbar_identity_is_separate_from_archived_r2_and_fixture():
    from cli_dispatcher import react_win_taskbar_r2 as main
    from cli_dispatcher import react_win_taskbar as fixture
    assert main.AUMID != 'Yan.DS.BridgeReactR2Hello'
    assert main.AUMID != fixture.AUMID
    assert str(launcher._ROOT/'launch_react_r2.py') in main.relaunch_command(launcher._ROOT)
