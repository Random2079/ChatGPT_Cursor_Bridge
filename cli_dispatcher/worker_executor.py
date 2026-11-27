"""Bridge Worker executor for multi-agent tasks.

Modes:
- worker      Direct structured tools (no neural net)
- worker_ai   Same tools via local Ollama qwen3:4b-instruct

Uses the existing MultiAgentHub transport. No shell, no paid API.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

from cli_dispatcher.bridge_worker import (
    MODEL,
    ChangeJournal,
    parse_worker_body,
    probe_ollama,
    run_parsed,
)


class WorkerAutomaticExecutor:
    def __init__(self, journal_root: Path):
        self.journal_root = Path(journal_root)
        self.journal_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._journals: dict[str, ChangeJournal] = {}

    def _key(self, alias: str, repo: str) -> str:
        return alias + '|' + str(Path(repo).resolve()).casefold()

    def _journal(self, alias: str, repo: str) -> ChangeJournal:
        key = self._key(alias, repo)
        with self._lock:
            journal = self._journals.get(key)
            if journal is None:
                folder = self.journal_root / re.sub(r'[^A-Za-z0-9_.-]+', '_', alias)[:80]
                folder.mkdir(parents=True, exist_ok=True)
                journal = ChangeJournal(folder / 'journal.jsonl')
                self._journals[key] = journal
            return journal

    def probe(self, agent) -> dict:
        repo = Path(getattr(agent, 'repo', '') or '')
        if not repo.is_dir():
            return dict(available=False, detail='repo_not_found')
        executor = getattr(agent, 'executor', 'worker')
        if executor == 'worker':
            return dict(available=True, detail='worker_direct_ready')
        if executor == 'worker_ai':
            ollama = probe_ollama()
            if ollama.get('available') is True:
                return dict(available=True, detail='worker_ai_ready')
            return dict(available=False, detail=ollama.get('detail') or 'ollama_unavailable')
        return dict(available=False, detail='unknown_worker_mode')

    def run(self, task, *, should_stop) -> dict:
        probe = self.probe(task)
        if probe.get('available') is not True:
            return dict(status='unavailable', text='', detail=probe.get('detail') or 'worker_unavailable')
        repo = Path(task.repo)
        try:
            root = repo.resolve(strict=True)
        except OSError:
            return dict(status='unavailable', text='', detail='repo_not_found')
        default_mode = 'ai' if getattr(task, 'executor', 'worker') == 'worker_ai' else 'direct'
        try:
            parsed = parse_worker_body(task.body, default_mode=default_mode)
        except ValueError as exc:
            return dict(status='error', text='', detail=str(exc)[:200])
        if parsed['mode'] == 'ai' and getattr(task, 'executor', '') == 'worker':
            return dict(status='error', text='', detail='ai_requires_worker_ai_executor')
        if parsed['mode'] == 'direct' and getattr(task, 'executor', '') == 'worker_ai':
            # Explicit DIRECT marker inside an AI lane is still allowed: same tools.
            pass
        if should_stop and should_stop():
            return dict(status='stopped', text='', detail='stopped')
        journal = self._journal(task.alias, str(root))
        return run_parsed(root, parsed, journal, should_stop=should_stop, model=MODEL)
