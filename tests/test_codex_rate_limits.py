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


def test_refresh_coalesces_parallel_calls_and_keeps_last_known_on_error(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    seen = []
    primary = [dict(period='primary', remaining_percent=73, duration_minutes=300, resets_at=100)]

    def read():
        seen.append(True)
        if len(seen) == 1:
            entered.set()
            assert release.wait(2)
            return list(primary)
        raise OSError('unavailable')

    monkeypatch.setattr(limits, 'read_codex_rate_limits', read)
    cache = limits.CodexRateLimits(clock=lambda: 1_700_000_000)
    cache.refresh()
    assert entered.wait(2)
    cache.refresh()
    assert cache.view()['refreshing']
    release.set()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    view = cache.view()
    assert view['windows'] == primary
    assert view['refreshing'] is False
    assert view['stale'] is True
    assert view['updated_at'] == 1_700_000_000


def test_successful_refresh_clears_stale_and_records_updated_at(monkeypatch):
    values = iter([
        [dict(period='primary', remaining_percent=50)],
        [dict(period='primary', remaining_percent=40)],
    ])
    now = {'t': 100}
    monkeypatch.setattr(limits, 'read_codex_rate_limits', lambda: next(values))
    cache = limits.CodexRateLimits(clock=lambda: now['t'])
    cache.refresh()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    first = cache.view()
    assert first == dict(
        windows=[dict(period='primary', remaining_percent=50)],
        refreshing=False,
        stale=False,
        updated_at=100,
    )
    now['t'] = 130
    monkeypatch.setattr(limits, 'read_codex_rate_limits', lambda: (_ for _ in ()).throw(OSError('x')))
    cache.refresh()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert cache.view()['stale'] is True
    assert cache.view()['windows'][0]['remaining_percent'] == 50
    assert cache.view()['updated_at'] == 100
    now['t'] = 160
    monkeypatch.setattr(limits, 'read_codex_rate_limits', lambda: next(values))
    cache.refresh()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert cache.view() == dict(
        windows=[dict(period='primary', remaining_percent=40)],
        refreshing=False,
        stale=False,
        updated_at=160,
    )


def test_background_refresh_uses_one_loop_and_skips_parallel_reads(monkeypatch):
    calls = []
    in_flight = 0
    max_in_flight = 0
    gate = threading.Event()
    release = threading.Event()
    lock = threading.Lock()

    def read():
        nonlocal in_flight, max_in_flight
        with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            calls.append(True)
            current = len(calls)
        try:
            if current == 1:
                gate.set()
                assert release.wait(2)
            return [dict(period='primary', remaining_percent=current)]
        finally:
            with lock:
                in_flight -= 1

    monkeypatch.setattr(limits, 'read_codex_rate_limits', read)
    cache = limits.CodexRateLimits(interval_s=0.05, clock=lambda: 10)
    cache.start()
    assert gate.wait(2)
    cache.refresh()
    cache.refresh_if_stale(max_age_s=0)
    release.set()
    deadline = time.monotonic() + 2
    while len(calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    cache.stop()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(calls) >= 2
    assert max_in_flight == 1
    final = cache.view()
    assert final['refreshing'] is False
    assert final['stale'] is False
    assert final['windows'][0]['remaining_percent'] >= 2


def test_refresh_if_stale_skips_fresh_cache_and_triggers_when_aged(monkeypatch):
    seen = []
    monkeypatch.setattr(limits, 'read_codex_rate_limits', lambda: seen.append(1) or [
        dict(period='primary', remaining_percent=10)])
    now = {'t': 1_000}
    cache = limits.CodexRateLimits(interval_s=60, clock=lambda: now['t'])
    cache.refresh_if_stale()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 1
    cache.refresh_if_stale()
    time.sleep(0.05)
    assert len(seen) == 1
    now['t'] = 1_061
    cache.refresh_if_stale()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    cache.stop()


def test_refresh_if_stale_does_not_hammer_while_marked_stale(monkeypatch):
    seen = []

    def read():
        seen.append(True)
        if len(seen) == 1:
            return [dict(period='primary', remaining_percent=9)]
        raise OSError('unavailable')

    now = {'t': 5_000}
    monkeypatch.setattr(limits, 'read_codex_rate_limits', read)
    cache = limits.CodexRateLimits(interval_s=60, clock=lambda: now['t'])
    cache.refresh()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    now['t'] = 5_010
    cache.refresh()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert cache.view()['stale'] is True
    assert len(seen) == 2
    cache.refresh_if_stale()
    time.sleep(0.05)
    assert len(seen) == 2
    now['t'] = 5_071
    cache.refresh_if_stale()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 3
    cache.stop()
