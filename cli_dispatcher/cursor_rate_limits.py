"""Read Cursor plan usage via GetCurrentPeriodUsage and the CLI DPAPI token."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request

DEFAULT_REFRESH_INTERVAL_S = 60
USAGE_URL = (
    'https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage'
)
_JWT_PREFIX = 'eyJ'


class CursorLimitsError(Exception):
    def __init__(self, reason, status=None):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def remaining_from_used(used):
    if isinstance(used, bool) or type(used) not in (int, float):
        return None
    if not 0 <= used <= 100:
        return None
    return 100 - used


def _resets_at(value):
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or type(value) not in (int, float):
        return None
    stamp = int(value)
    if stamp > 10_000_000_000:
        stamp //= 1000
    if 0 < stamp <= 8_640_000_000_000:
        return stamp
    return None


def parse_cursor_usage(payload):
    plan = payload.get('planUsage') if isinstance(payload, dict) else None
    if not isinstance(plan, dict):
        plan = {}
    reset = _resets_at(payload.get('billingCycleEnd') if isinstance(payload, dict) else None)
    windows = []
    for period, key in (('auto', 'autoPercentUsed'), ('api', 'apiPercentUsed')):
        windows.append(dict(
            period=period,
            remaining_percent=remaining_from_used(plan.get(key)),
            resets_at=reset,
        ))
    return dict(
        windows=windows,
        total_remaining_percent=remaining_from_used(plan.get('totalPercentUsed')),
        error=None,
    )


def _is_jwt(token):
    if not isinstance(token, str) or token.count('.') != 2:
        return False
    return token.startswith(_JWT_PREFIX)


def _auth_dpapi_paths():
    appdata = os.environ.get('APPDATA') or ''
    candidates = []
    if appdata:
        candidates.append(os.path.join(appdata, 'Cursor', 'auth.dpapi'))
    home = os.path.expanduser('~')
    candidates.append(os.path.join(home, '.cursor', 'auth.dpapi'))
    return candidates


def _decrypt_dpapi(blob: bytes) -> bytes | None:
    if os.name != 'nt':
        return None
    import ctypes
    import ctypes.wintypes as w

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [('cbData', w.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(blob, len(blob))
    inbound = DATA_BLOB(len(blob), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    outbound = DATA_BLOB()
    if not crypt32.CryptUnprotectData(
            ctypes.byref(inbound), None, None, None, None, 0, ctypes.byref(outbound)):
        return None
    try:
        return ctypes.string_at(outbound.pbData, outbound.cbData)
    finally:
        kernel32.LocalFree(outbound.pbData)


def _token_from_dpapi_file(path):
    try:
        raw = open(path, 'rb').read()
    except OSError:
        return None
    try:
        wrapper = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(wrapper, dict):
        return None
    encoded = wrapper.get('dpapi')
    if not isinstance(encoded, str) or not encoded:
        return None
    try:
        blob = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        return None
    plain = _decrypt_dpapi(blob)
    if plain is None:
        return None
    try:
        payload = json.loads(plain.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    token = payload.get('accessToken')
    return token if _is_jwt(token) else None


def _read_state_access_token():
    """Optional leftover path; only JWT-shaped values are accepted by the loader."""
    return None


def load_cli_access_token():
    for path in _auth_dpapi_paths():
        if not path or not os.path.isfile(path):
            continue
        token = _token_from_dpapi_file(path)
        if token:
            return token
    state_token = _read_state_access_token()
    return state_token if _is_jwt(state_token) else None


def _classify_http(status):
    if status == 401:
        return 'unauthorized'
    if status == 429:
        return 'rate_limited'
    if status >= 500:
        return 'server_error'
    return 'http_error'


def read_cursor_rate_limits(timeout=12):
    token = load_cli_access_token()
    if not token:
        return dict(windows=[], total_remaining_percent=None, error='no_auth')
    request = urllib.request.Request(
        USAGE_URL,
        data=b'{}',
        method='POST',
        headers={
            'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/json',
            'Connect-Protocol-Version': '1',
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except TimeoutError as exc:
        raise CursorLimitsError('timeout') from exc
    except urllib.error.HTTPError as exc:
        raise CursorLimitsError(_classify_http(exc.code), status=exc.code) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, 'reason', None)
        if isinstance(reason, TimeoutError) or 'timed out' in str(exc).lower():
            raise CursorLimitsError('timeout') from exc
        raise CursorLimitsError('network') from exc
    except OSError as exc:
        raise CursorLimitsError('network') from exc
    try:
        payload = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise CursorLimitsError('bad_payload') from exc
    if not isinstance(payload, dict):
        raise CursorLimitsError('bad_payload')
    return parse_cursor_usage(payload)


class CursorRateLimits:
    """Shared Cursor usage snapshot with the same coalesce/cache rules as Codex."""

    def __init__(self, interval_s=DEFAULT_REFRESH_INTERVAL_S, clock=time.time):
        self._lock = threading.Lock()
        self._windows = []
        self._total_remaining_percent = None
        self._refreshing = False
        self._refresh_again = False
        self._stale = False
        self._updated_at = None
        self._last_attempt_at = None
        self._error = None
        self._interval_s = max(1, float(interval_s))
        self._clock = clock
        self._stop = threading.Event()
        self._started = False
        self._bg = None

    def view(self):
        with self._lock:
            return dict(
                windows=list(self._windows),
                total_remaining_percent=self._total_remaining_percent,
                refreshing=self._refreshing,
                stale=self._stale,
                updated_at=self._updated_at,
                error=self._error,
            )

    def start(self):
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop.clear()
            try:
                self._bg = threading.Thread(
                    target=self._background, name='cursor-rate-limits-bg', daemon=True)
                self._bg.start()
            except RuntimeError:
                self._started = False
                self._bg = None

    def stop(self):
        self._stop.set()
        with self._lock:
            self._started = False
            self._bg = None

    def refresh(self):
        with self._lock:
            if self._refreshing:
                self._refresh_again = True
                return
            self._refreshing = True
            try:
                threading.Thread(target=self._update, name='cursor-rate-limits', daemon=True).start()
            except RuntimeError:
                self._refreshing = False

    def refresh_if_stale(self, max_age_s=None):
        age_limit = self._interval_s if max_age_s is None else max(0, float(max_age_s))
        with self._lock:
            if self._refreshing:
                return
            updated = self._updated_at
            attempted = self._last_attempt_at
            now = self._clock()
        if updated is None and attempted is None:
            self.refresh()
            return
        pivot = max(value for value in (updated, attempted) if value is not None)
        if (now - pivot) >= age_limit:
            self.refresh()

    def _background(self):
        self.refresh()
        while not self._stop.wait(self._interval_s):
            self.refresh()

    def _update(self):
        while True:
            snapshot = None
            failure = None
            try:
                snapshot = read_cursor_rate_limits()
            except CursorLimitsError as exc:
                failure = exc
            except (OSError, ValueError):
                failure = CursorLimitsError('network')
            with self._lock:
                self._last_attempt_at = self._clock()
                if failure is not None:
                    self._stale = True
                    self._error = failure.reason
                elif isinstance(snapshot, dict):
                    self._windows = list(snapshot.get('windows') or [])
                    self._total_remaining_percent = snapshot.get('total_remaining_percent')
                    self._error = snapshot.get('error')
                    self._stale = False
                    self._updated_at = self._last_attempt_at
                if not self._refresh_again:
                    self._refreshing = False
                    return
                self._refresh_again = False
