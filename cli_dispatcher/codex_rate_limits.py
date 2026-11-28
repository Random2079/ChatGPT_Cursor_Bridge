"""Read account quotas through a short-lived, session-free Codex app-server."""

from __future__ import annotations

import json
import subprocess
import threading
import time

from cli_dispatcher.providers.codex_cli import CREATE_NO_WINDOW, find_codex_exe
from cli_dispatcher.stream_watch import StreamStall, iter_stdout_lines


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
    """One account snapshot shared by startup, task completion and manual refresh."""

    def __init__(self):
        self._lock = threading.Lock()
        self._windows = []
        self._refreshing = False
        self._refresh_again = False

    def view(self):
        with self._lock:
            return dict(windows=list(self._windows), refreshing=self._refreshing)

    def refresh(self):
        with self._lock:
            if self._refreshing:
                self._refresh_again = True
                return
            self._refreshing = True
            try:
                threading.Thread(target=self._update, name='codex-rate-limits', daemon=True).start()
            except RuntimeError:
                self._windows = []
                self._refreshing = False

    def _update(self):
        while True:
            try:
                windows = read_codex_rate_limits()
            except (OSError, ValueError, subprocess.SubprocessError, StreamStall):
                windows = []
            with self._lock:
                self._windows = windows
                if not self._refresh_again:
                    self._refreshing = False
                    return
                self._refresh_again = False
