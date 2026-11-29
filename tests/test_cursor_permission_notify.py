import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cli_dispatcher import cursor_permission_notify as notification


@pytest.mark.parametrize('shell_state,sound,expected', [
    (3, True, []),
    (5, False, [0, 1, 2]),
    (5, True, [0, 1, 2]),
])
def test_windows_notification_honors_fullscreen_and_sound(monkeypatch, shell_state, sound, expected):
    def state(pointer):
        pointer._obj.value = shell_state
        return 0

    calls = []

    def show(action, pointer):
        calls.append(action)
        if action == 1:
            assert pointer._obj.info_flags & 0x90 == 0x90
        return True

    windows = SimpleNamespace(CreateWindowExW=Mock(return_value=101), DestroyWindow=Mock(),
                              LoadIconW=Mock(return_value=102))
    shell = SimpleNamespace(SHQueryUserNotificationState=state, Shell_NotifyIconW=Mock(side_effect=show))
    monkeypatch.setattr(notification.ctypes, 'windll', SimpleNamespace(shell32=shell, user32=windows), raising=False)
    player = Mock()
    monkeypatch.setitem(sys.modules, 'winsound', SimpleNamespace(
        PlaySound=player, SND_ALIAS=1, SND_ASYNC=2, SND_NODEFAULT=4))
    notification._notify_windows(sound, iter([True, True, False]).__next__)
    assert calls == expected
    assert player.call_count == int(bool(expected) and sound)
    if expected:
        assert windows.CreateWindowExW.call_args.args[3] == 0x80000000
        windows.DestroyWindow.assert_called_once_with(101)
    else:
        windows.CreateWindowExW.assert_not_called()
