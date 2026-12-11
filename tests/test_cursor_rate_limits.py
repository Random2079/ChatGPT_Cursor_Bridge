import json
import threading
import time
import urllib.error

from cli_dispatcher import cursor_rate_limits as limits


SAMPLE = {
    'billingCycleStart': '1796554430000',
    'billingCycleEnd': '1799232830000',
    'planUsage': {
        'totalPercentUsed': 22.46868686868687,
        'autoPercentUsed': 24.715555555555554,
        'apiPercentUsed': 0.0,
        'includedSpend': 100,
        'limit': 2000,
    },
    'spendLimitUsage': {},
}


def test_parse_keeps_server_percents_and_never_invents_from_spend():
    view = limits.parse_cursor_usage(SAMPLE)
    assert view['windows'] == [
        dict(period='auto', remaining_percent=75.28444444444445, resets_at=1799232830),
        dict(period='api', remaining_percent=100.0, resets_at=1799232830),
    ]
    assert abs(view['total_remaining_percent'] - (100 - 22.46868686868687)) < 1e-9
    # Spend ratio would be ~95% remaining — must not be used.
    assert view['total_remaining_percent'] != 100 - (100 / 2000 * 100)


def test_parse_missing_fields_become_none_without_guessing():
    view = limits.parse_cursor_usage({
        'billingCycleEnd': None,
        'planUsage': {'autoPercentUsed': True, 'apiPercentUsed': 150},
    })
    assert view['windows'] == [
        dict(period='auto', remaining_percent=None, resets_at=None),
        dict(period='api', remaining_percent=None, resets_at=None),
    ]
    assert view['total_remaining_percent'] is None


def test_remaining_only_from_100_minus_used():
    assert limits.remaining_from_used(27) == 73
    assert limits.remaining_from_used(0) == 100
    assert limits.remaining_from_used(100) == 0
    assert limits.remaining_from_used(-1) is None
    assert limits.remaining_from_used(101) is None
    assert limits.remaining_from_used('12') is None
    assert limits.remaining_from_used(None) is None


def test_read_uses_cli_token_and_official_host(monkeypatch):
    seen = {}

    class Resp:
        status = 200

        def read(self):
            return json.dumps(SAMPLE).encode()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=12):
        seen['url'] = req.full_url
        seen['method'] = req.get_method()
        seen['auth'] = req.get_header('Authorization')
        seen['connect'] = req.get_header('Connect-protocol-version') or req.get_header('Connect-Protocol-Version')
        seen['timeout'] = timeout
        assert 'Bearer ' in (seen['auth'] or '')
        assert 'secret-token' in seen['auth']
        return Resp()

    monkeypatch.setattr(limits, 'load_cli_access_token', lambda: 'secret-token')
    monkeypatch.setattr(limits.urllib.request, 'urlopen', fake_urlopen)
    view = limits.read_cursor_rate_limits()
    assert seen['url'] == limits.USAGE_URL
    assert seen['method'] == 'POST'
    assert seen['connect'] == '1'
    assert seen['timeout'] == 12
    assert view['windows'][0]['period'] == 'auto'
    assert view['error'] is None


def test_read_without_auth_returns_empty_with_error(monkeypatch):
    monkeypatch.setattr(limits, 'load_cli_access_token', lambda: None)
    view = limits.read_cursor_rate_limits()
    assert view['windows'] == []
    assert view['total_remaining_percent'] is None
    assert view['error'] == 'no_auth'


def test_http_errors_raise_typed_failures(monkeypatch):
    monkeypatch.setattr(limits, 'load_cli_access_token', lambda: 'tok')

    class Err(urllib.error.HTTPError):
        def __init__(self, code):
            self.code = code
            self.msg = 'x'
            self.hdrs = None
            self.fp = None
            self.filename = limits.USAGE_URL

        def read(self):
            return b'{"code":"unauthenticated"}'

    def boom(req, timeout=12):
        raise Err(401)

    monkeypatch.setattr(limits.urllib.request, 'urlopen', boom)
    try:
        limits.read_cursor_rate_limits()
        assert False, 'expected error'
    except limits.CursorLimitsError as exc:
        assert exc.status == 401
        assert exc.reason == 'unauthorized'

    def boom429(req, timeout=12):
        raise Err(429)

    monkeypatch.setattr(limits.urllib.request, 'urlopen', boom429)
    try:
        limits.read_cursor_rate_limits()
        assert False
    except limits.CursorLimitsError as exc:
        assert exc.status == 429
        assert exc.reason == 'rate_limited'

    def boom500(req, timeout=12):
        raise Err(500)

    monkeypatch.setattr(limits.urllib.request, 'urlopen', boom500)
    try:
        limits.read_cursor_rate_limits()
        assert False
    except limits.CursorLimitsError as exc:
        assert exc.status == 500
        assert exc.reason == 'server_error'


def test_timeout_and_network_errors(monkeypatch):
    monkeypatch.setattr(limits, 'load_cli_access_token', lambda: 'tok')

    def timeout(req, timeout=12):
        raise TimeoutError('slow')

    monkeypatch.setattr(limits.urllib.request, 'urlopen', timeout)
    try:
        limits.read_cursor_rate_limits()
        assert False
    except limits.CursorLimitsError as exc:
        assert exc.reason == 'timeout'

    def offline(req, timeout=12):
        raise urllib.error.URLError('down')

    monkeypatch.setattr(limits.urllib.request, 'urlopen', offline)
    try:
        limits.read_cursor_rate_limits()
        assert False
    except limits.CursorLimitsError as exc:
        assert exc.reason == 'network'


def test_cache_coalesces_and_keeps_last_known_on_error(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    seen = []
    good = limits.parse_cursor_usage(SAMPLE)

    def read():
        seen.append(True)
        if len(seen) == 1:
            entered.set()
            assert release.wait(2)
            return good
        raise limits.CursorLimitsError('server_error', status=503)

    monkeypatch.setattr(limits, 'read_cursor_rate_limits', read)
    cache = limits.CursorRateLimits(clock=lambda: 1_700_000_000)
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
    assert view['windows'] == good['windows']
    assert view['total_remaining_percent'] == good['total_remaining_percent']
    assert view['stale'] is True
    assert view['updated_at'] == 1_700_000_000
    assert view['error'] == 'server_error'


def test_refresh_if_stale_skips_fresh_and_retries_aged(monkeypatch):
    seen = []
    monkeypatch.setattr(
        limits, 'read_cursor_rate_limits',
        lambda: seen.append(1) or limits.parse_cursor_usage(SAMPLE))
    now = {'t': 1000}
    cache = limits.CursorRateLimits(interval_s=60, clock=lambda: now['t'])
    cache.refresh_if_stale()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 1
    cache.refresh_if_stale()
    time.sleep(0.05)
    assert len(seen) == 1
    now['t'] = 1061
    cache.refresh_if_stale()
    deadline = time.monotonic() + 2
    while cache.view()['refreshing'] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    cache.stop()


def test_load_cli_access_token_never_returns_state_db_blob(monkeypatch, tmp_path):
    # Even if a non-JWT residue exists, loader must prefer DPAPI / refuse unsafe blobs.
    monkeypatch.setattr(limits, '_auth_dpapi_paths', lambda: [])
    monkeypatch.setattr(limits, '_read_state_access_token', lambda: 'not-a-jwt-blob' * 20)
    assert limits.load_cli_access_token() is None
