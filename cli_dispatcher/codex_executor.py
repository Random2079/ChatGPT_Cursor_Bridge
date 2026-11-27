"""Official Codex CLI executor for targeted Bridge tasks.

Uses the user's existing ChatGPT login. No API key or paid API transport is used.
The CLI is confined to the selected repository with workspace-write + automatic
review; Bridge STOP is checked throughout the turn. Sessions survive restarts.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path

from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.providers.codex_cli import CodexCliProvider, find_codex_exe


class CodexAutomaticExecutor:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._probe_at = 0.0
        self._probe = {}

    def _sessions(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            data = {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _session_key(alias: str, repo: str) -> str:
        return alias + '|' + str(Path(repo).resolve()).casefold()

    def _save_session(self, alias: str, repo: str, session_id: str):
        if not session_id:
            return
        with self._lock:
            data = self._sessions()
            data[self._session_key(alias, repo)] = session_id
            write_state(self.path, json.dumps(data, ensure_ascii=False, indent=2))

    def probe(self, agent) -> dict:
        repo = Path(agent.repo)
        exe = find_codex_exe()
        if exe is None:
            return dict(available=False, detail='codex_cli_not_found')
        if not repo.is_dir():
            return dict(available=False, detail='repo_not_found')
        now = time.monotonic()
        with self._lock:
            if self._probe and now - self._probe_at < 20:
                return dict(self._probe)
        try:
            result = subprocess.run(
                [str(exe), 'login', 'status'], capture_output=True, text=True,
                timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            output = ((result.stdout or '') + '\n' + (result.stderr or '')).strip()
            logged = result.returncode == 0 and 'chatgpt' in output.lower()
            probe = dict(available=logged, detail='chatgpt_login' if logged else 'codex_login_required')
        except (OSError, subprocess.SubprocessError):
            probe = dict(available=False, detail='codex_probe_failed')
        with self._lock:
            self._probe_at = now
            self._probe = dict(probe)
        return probe

    def run(self, task, *, should_stop) -> dict:
        probe = self.probe(task)
        if probe.get('available') is not True:
            return dict(status='unavailable', text='', detail=probe.get('detail') or 'codex_unavailable')
        with self._lock:
            session_id = str(self._sessions().get(self._session_key(task.alias, task.repo)) or '') or None
        provider = CodexCliProvider(
            Path(task.repo), sandbox='workspace-write', approve_for_me=True)
        result = provider.send(
            task.body, session_id=session_id, workspace=Path(task.repo),
            should_stop=should_stop)
        if result.session_id:
            self._save_session(task.alias, task.repo, result.session_id)
        if result.stopped or should_stop():
            return dict(status='stopped', text=result.text or '', detail='stopped')
        if result.outcome == 'ok' and result.text.strip():
            return dict(status='sent', text=result.text.strip(), session_id=result.session_id or '')
        return dict(
            status='error' if result.outcome in ('error', 'disconnect', 'stalled') else 'uncertain',
            text=result.text or '', detail=result.error or result.outcome)
