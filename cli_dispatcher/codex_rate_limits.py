"""Read account quotas through a short-lived, session-free Codex app-server."""

from __future__ import annotations

import json
import subprocess
import threading
import time

from cli_dispatcher.providers.codex_cli import CREATE_NO_WINDOW, find_codex_exe
from cli_dispatcher.stream_watch import StreamStall, iter_stdout_lines

DEFAULT_REFRESH_INTERVAL_S = 60


def _windows(result):
    limits = result.get('rateLimits')
    if not isinstance(limits, dict):
        return []
    windows = []
    for period in ('primary', 'secondary'):
        window = limits.get(period)
        if not isinstance(window, dict):
            continue
        used = window.get('usedPercent')
        remaining = 100 - used if type(used) in (float, int) and 0 <= used <= 100 else None
        duration = window.get('windowDurationMins')
        reset = window.get('resetsAt')
        windows.append(dict(
            period=period,
            remaining_percent=remaining,
            duration_minutes=duration if type(duration) is int and duration > 0 else None,
            resets_at=reset if type(reset) is int and 0 < reset <= 8_640_000_000_000 else None,
        ))
    return windows


def read_codex_rate_limits(timeout=12):
    exe = find_codex_exe()
    if exe is None:
        return []
    with subprocess.Popen(
        [str(exe), 'app-server', '--listen', 'stdio://'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding='utf-8', creationflags=CREATE_NO_WINDOW,
    ) as process:
        deadline = time.monotonic() + timeout
        lines = iter_stdout_lines(
            process.stdout, idle_timeout=timeout,
            should_stop=lambda: time.monotonic() >= deadline,
        )

        def send(method, request_id=None, **params):
            message = dict(method=method)
            if request_id is not None:
                message['id'] = request_id
            if params:
                message['params'] = params
            process.stdin.write(json.dumps(message) + '\n')
            process.stdin.flush()

        def receive(request_id):
            for line in lines:
                message = json.loads(line)
                if isinstance(message, dict) and message.get('id') == request_id:
                    result = message.get('result')
                    return result if isinstance(result, dict) else None
            return None

        try:
            send('initialize', 1, clientInfo=dict(name='bridge_limits', version='1.0.0'))
            if receive(1) is None:
                return []
            send('initialized')
            send('account/rateLimits/read', 2)
            return _windows(receive(2) or {})
        finally:
            lines.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()


class CodexRateLimits:
    """One account snapshot shared by startup, task completion and manual refresh.

    A single background loop refreshes on an interval. Concurrent refresh requests
    coalesce into one in-flight account/rateLimits/read — no parallel readers and
    no accumulated worker threads.
    """

    def __init__(self, interval_s=DEFAULT_REFRESH_INTERVAL_S, clock=time.time):
        self._lock = threading.Lock()
        self._windows = []
        self._refreshing = False
        self._refresh_again = False
        self._stale = False
        self._updated_at = None
        self._last_attempt_at = None
        self._interval_s = max(1, float(interval_s))
        self._clock = clock
        self._stop = threading.Event()
        self._started = False
        self._bg = None

    def view(self):
        with self._lock:
            return dict(
                windows=list(self._windows),
                refreshing=self._refreshing,
                stale=self._stale,
                updated_at=self._updated_at,
            )

    def start(self):
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop.clear()
            try:
                self._bg = threading.Thread(
                    target=self._background, name='codex-rate-limits-bg', daemon=True)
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
                threading.Thread(target=self._update, name='codex-rate-limits', daemon=True).start()
            except RuntimeError:
                self._refreshing = False

    def refresh_if_stale(self, max_age_s=None):
        """Refresh when never fetched or the last attempt is older than the interval.

        Transient failures keep cached windows marked stale for the UI; this helper
        does not retry every panel poll — only when the attempt age exceeds the limit.
        """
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
            try:
                windows = read_codex_rate_limits()
            except (OSError, ValueError, subprocess.SubprocessError, StreamStall):
                windows = None
            with self._lock:
                self._last_attempt_at = self._clock()
                if windows is None:
                    self._stale = True
                else:
                    self._windows = windows
                    self._stale = False
                    self._updated_at = self._last_attempt_at
                if not self._refresh_again:
                    self._refreshing = False
                    return
                self._refresh_again = False
