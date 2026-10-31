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
