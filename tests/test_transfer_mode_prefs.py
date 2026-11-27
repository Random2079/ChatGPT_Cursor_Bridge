from pathlib import Path

from cli_dispatcher import transfer_mode_prefs as prefs


def test_prefs_default_off_and_roundtrip(tmp_path: Path):
    path = tmp_path / 'transfer_mode_prefs.json'
    assert prefs.load(path) == dict(auto_send=False, auto_return=False)
    prefs.save(path, auto_send=True, auto_return=True)
    assert prefs.load(path) == dict(auto_send=True, auto_return=True)
    prefs.save(path, auto_send=False)
    assert prefs.load(path) == dict(auto_send=False, auto_return=True)


def test_apply_on_startup_rearms_without_granting_if_off(tmp_path: Path):
    path = tmp_path / 'modes.json'
    calls = []
    prefs.save(path, auto_send=True, auto_return=False)
    prefs.apply_on_startup(path, arm_send=lambda: calls.append('send'), arm_return=lambda: calls.append('return'))
    assert calls == ['send']
    prefs.save(path, auto_send=False, auto_return=True)
    calls.clear()
    prefs.apply_on_startup(path, arm_send=lambda: calls.append('send'), arm_return=lambda: calls.append('return'))
    assert calls == ['return']
