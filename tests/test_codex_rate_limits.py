import subprocess
import sys
import threading
import time

from cli_dispatcher import codex_rate_limits as limits


def test_account_protocol_reads_windows_without_session_rpc(monkeypatch):
    script = """
import json
import sys

def receive(method):
    message = json.loads(sys.stdin.readline())
    assert message['method'] == method, message
    return message

init = receive('initialize')
print(json.dumps({'id': init['id'], 'result': {}}))
receive('initialized')
request = receive('account/rateLimits/read')
print(json.dumps({'method': 'account/rateLimits/updated', 'params': {}}))
print(json.dumps({'id': request['id'], 'result': {'rateLimits': {
    'primary': {'usedPercent': 27, 'windowDurationMins': 300, 'resetsAt': 1795892309},
    'secondary': {'usedPercent': 100, 'windowDurationMins': 10080, 'resetsAt': 1796373168},
}}}))
"""
    popen = subprocess.Popen

    def start(args, **kwargs):
        assert args == [sys.executable, 'app-server', '--listen', 'stdio://']
        return popen([sys.executable, '-u', '-c', script], **kwargs)

    monkeypatch.setattr(limits, 'find_codex_exe', lambda: sys.executable)
    monkeypatch.setattr(limits.subprocess, 'Popen', start)
    assert limits.read_codex_rate_limits() == [
        dict(period='primary', remaining_percent=73, duration_minutes=300, resets_at=1795892309),
        dict(period='secondary', remaining_percent=0, duration_minutes=10080, resets_at=1796373168),
    ]


def test_missing_account_data_never_produces_a_quota(monkeypatch):
    monkeypatch.setattr(limits, 'find_codex_exe', lambda: None)
    assert limits.read_codex_rate_limits() == []
    assert limits._windows({'rateLimits': {'primary': {'usedPercent': True, 'resetsAt': 0}}}) == [
        dict(period='primary', remaining_percent=None, duration_minutes=None, resets_at=None),
    ]


def test_refresh_during_startup_read_repeats_and_clears_stale_data_on_error(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    seen = []

    def read():
        seen.append(True)
        if len(seen) == 1:
            entered.set()
            assert release.wait(2)
            return [dict(period='primary', remaining_percent=73)]
        raise OSError('unavailable')

    monkeypatch.setattr(limits, 'read_codex_rate_limits', read)
    cache = limits.CodexRateLimits()
    cache.refresh()
    assert entered.wait(2)
    cache.refresh()
    assert cache.view()['refreshing']
    release.set()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    assert cache.view() == dict(windows=[], refreshing=False)
