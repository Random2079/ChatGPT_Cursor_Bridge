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
from cli_dispatcher.codex_catalog import CatalogError, read_session
from cli_dispatcher.providers.codex_cli import DEFAULT_BUDGET_S, CodexCliProvider, find_codex_exe


class CodexAutomaticExecutor:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._probe_at = 0.0
        self._probe = {}
        self._running = set()
        self._unconfirmed_pids = {}

    def _sessions(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            data = {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _session_key(alias: str, repo: str) -> str:
        return alias + '|' + str(Path(repo).resolve()).casefold()

    def session_view(self, alias: str, repo: str) -> dict:
        with self._lock:
            raw = self._sessions().get(self._session_key(alias, repo), '')
            if isinstance(raw, str):
                return dict(active=raw, known=[raw] if raw else [])
            if not isinstance(raw, dict):
                return dict(active='', known=[])
            known = list(dict.fromkeys(s for s in raw.get('known', []) if isinstance(s, str) and s))
            active = raw.get('active') if isinstance(raw.get('active'), str) else ''
            if active and active not in known:
                raise ValueError('Сохранённая сессия Codex не подтверждена')
            return dict(active=active, known=known)

    def select_session(self, alias: str, repo: str, session_id: str = '') -> dict:
        session_id = self.check_session(repo, session_id)
        return self._persist_selection(alias, repo, session_id)

    @staticmethod
    def check_session(repo, session_id):
        return read_session(session_id, repo)['id'] if session_id else ''

    def _persist_selection(self, alias, repo, session_id):
        with self._lock:
            view = self.session_view(alias, repo)
            data = self._sessions()
            key = self._session_key(alias, repo)
            prior = data.get(key)
            selected_at = prior.get('selected_at_ms', 0) if isinstance(prior, dict) else 0
            if session_id:
                if session_id in self._running:
                    raise CatalogError('Сессия Codex уже используется другим исполнителем Bridge')
                if session_id not in view['known']:
                    view['known'].append(session_id)
            if view['active'] != session_id:
                selected_at = time.time_ns() // 1_000_000
            view['active'] = session_id
            data[key] = dict(view, selected_at_ms=selected_at)
            write_state(self.path, json.dumps(data, ensure_ascii=False, indent=2))
            return view

    def _save_session(self, alias: str, repo: str, session_id: str):
        if not session_id:
            return
        with self._lock:
            view = self.session_view(alias, repo)
            if session_id not in view['known']:
                view['known'].append(session_id)
            view['active'] = session_id
            data = self._sessions()
            key = self._session_key(alias, repo)
            prior = data.get(key)
            data[key] = dict(view, selected_at_ms=prior.get('selected_at_ms', 0) if isinstance(prior, dict) else 0)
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

    def run(self, task, *, should_stop, checkpoint=None, save_partial=None, on_event=None) -> dict:
        from bridge.send_journal.store import _pid_alive

        probe = self.probe(task)
        if probe.get('available') is not True:
            return dict(status='unavailable', text='', detail=probe.get('detail') or 'codex_unavailable')
        with self._lock:
            prior_pid = self._unconfirmed_pids.get(task.alias)
            if prior_pid is not None:
                if _pid_alive(prior_pid):
                    return dict(status='unavailable', detail='codex_previous_process_alive')
                del self._unconfirmed_pids[task.alias]
            binding = self._sessions().get(self._session_key(task.alias, task.repo))
            received = getattr(task, 'received_at_ms', 0)
            if (received and isinstance(binding, dict)
                    and type(binding.get('selected_at_ms')) is int and received <= binding['selected_at_ms']):
                return dict(status='refused', text='', detail='executor_retargeted')
            session_id = self.session_view(task.alias, task.repo)['active'] or None
            if session_id and session_id in self._running:
                return dict(status='unavailable', text='', detail='codex_active_writer')
            if session_id:
                self._running.add(session_id)
        try:
            if session_id:
                try:
                    self.check_session(task.repo, session_id)
                except CatalogError as exc:
                    return dict(status='unavailable', text='', detail=str(exc))
            model = getattr(task, 'model', None)
            if model:
                from cli_dispatcher.codex_catalog import list_models
                try:
                    if model not in list_models():
                        return dict(status='refused', detail='model_unavailable')
                except CatalogError:
                    return dict(status='unavailable', detail='model_catalog_unavailable')
            if should_stop():
                return dict(status='stopped', text='', detail='stopped')
            provider = CodexCliProvider(
                Path(task.repo), sandbox='workspace-write', approve_for_me=True,
                timeout=getattr(task, 'budget_s', DEFAULT_BUDGET_S))
            def warn():
                task.budget_warning = True

            recovery = {}
            if checkpoint is not None:
                checkpoint(launching=True, session_id=session_id or '')
                recovery.update(on_process=lambda pid: checkpoint(executor_pid=pid),
                                on_partial=save_partial)
            # Visual attachments are validated once at routing; re-check before launch so a
            # deleted/changed file refuses instead of silently running text-only.
            images = list(getattr(task, 'images', ()) or ())
            image_meta = []
            if images:
                try:
                    from cli_dispatcher.visual_attachment import resolve_for_task
                    resolved, refusal = resolve_for_task(images, required=True)
                except Exception:
                    resolved, refusal = [], 'image_check_failed'
                if refusal:
                    refused_meta = []
                    try:
                        from cli_dispatcher.visual_attachment import load_image
                        refused_meta = [load_image(p).as_meta(delivered='refused') for p in images]
                    except Exception:
                        refused_meta = [dict(path=p, sha256='', bytes=0, delivered='refused') for p in images]
                    return dict(status='refused', text='', detail=refusal, images=refused_meta)
                images = [item.path for item in resolved]
                image_meta = [item.as_meta(delivered='attached') for item in resolved]

            result = provider.send(
                task.body, session_id=session_id, workspace=Path(task.repo),
                should_stop=should_stop, on_budget_warning=warn, on_event=on_event,
                images=images or None,
                **recovery, **({'model': model} if model else {}))
            pid = getattr(result, 'unconfirmed_pid', None)
            if pid is not None:
                with self._lock:
                    self._unconfirmed_pids[task.alias] = pid
            # Codex's native writer lock is authoritative if another process
            # acquires ownership in the interval between the check and resume.
            if 'already has an active writer' in (result.error or '').casefold():
                return dict(status='unavailable', text='', detail='codex_active_writer')
            if session_id and result.session_id and result.session_id != session_id:
                return dict(status='uncertain', text=result.text or '', detail='codex_resume_session_mismatch')
            if result.session_id:
                self._save_session(task.alias, task.repo, result.session_id)
        finally:
            with self._lock:
                self._running.discard(session_id)
        diagnostics = getattr(result, 'exit_diagnostics', None)
        exit_fields = {'codex_exit_diagnostics': diagnostics} if diagnostics else {}
        if image_meta:
            exit_fields['images'] = image_meta
        if result.stopped or should_stop():
            payload = dict(status='stopped', text=result.text or '', detail='stopped',
                           model=result.model or '', **exit_fields)
            if pid is not None:
                payload['unconfirmed_pid'] = pid
            return payload
        if result.outcome == 'ok' and result.text.strip():
            payload = dict(status='sent', text=result.text.strip(), session_id=result.session_id or '',
                           model=result.model or '', **exit_fields)
            if pid is not None:
                payload['unconfirmed_pid'] = pid
            return payload
        if pid is not None:
            return dict(status='uncertain', text=result.text or '', detail=result.error or 'exit_unconfirmed',
                        model=result.model or '', session_id=result.session_id or '', unconfirmed_pid=pid, **exit_fields)
        return dict(
            status='error' if result.outcome in ('error', 'disconnect', 'stalled') else 'uncertain',
            text=result.text or '', detail=result.error or result.outcome, model=result.model or '',
            session_id=result.session_id or '', **exit_fields)
