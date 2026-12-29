"""Multi-agent routing for Auto Transfer: registry, target:, per-agent queues.

Default path (no target) is unchanged. A known target: never falls through to
another agent's chat. Delivery still requires an exact Cursor chat_id and the
existing CDP insert/click gates. Unmounted / DOM-evicted panels stay fail-closed.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from cli_dispatcher.providers.codex_cli import DEFAULT_BUDGET_S

from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.acp_cursor import DEFAULT_ACP_BUDGET_S
from cli_dispatcher.process_identity import process_creation, process_identity_state

ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z')
CHAT = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
TARGET_LINE = re.compile(r'(?ai)^target:\s*([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\s*$')
MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._\[\]=,+-]{0,127}\Z')
STATUSES = ('available', 'busy', 'queued', 'unavailable', 'error')
# A task refused before any executor call is preserved, not executed.
QUARANTINE_STATUS = 'quarantined'
# Executors that never touch Cursor DOM / CDP send.
CURSOR_CLI_ALIAS = 'CursorCLI'
LOCAL_EXECUTORS = frozenset({'codex', 'worker', 'worker_ai', 'cursor_cli'})
DEFAULT_MAX_PARALLEL = 2
_MAX_PARALLEL_LIMIT = 32
_SEEN_DIGEST_CAP = 500
_TERMINAL_TASK = frozenset({
    'sent', 'answered', 'refused', 'stopped', 'unavailable', 'error', 'duplicate',
    'uncertain', 'quarantined', 'abandoned', 'budget_exhausted', 'disarmed',
})
_QUEUE_TASK_FIELDS = (
    'task_id', 'project_id', 'chat_id', 'alias', 'body', 'digest', 'source_id',
    'executor', 'repo', 'enqueued_at', 'cursor_mode', 'acp_session', 'gpt_binding', 'binding_epoch',
    'model', 'received_at_ms', 'budget_s', 'budget_warning', 'cursor_acp', 'images', 'visual', 'inbox_event_id',
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def repo_key(path: str) -> str:
    """Stable worktree identity so two aliases cannot mutate the same folder at once."""
    text = (path or '').strip()
    if not text:
        return ''
    try:
        return os.path.normcase(str(Path(text).resolve()))
    except (OSError, RuntimeError, ValueError):
        return os.path.normcase(str(Path(text)))


@dataclass(frozen=True)
class ParsedCommand:
    body: str
    target: str | None = None
    model: str | None = None
    from_block: bool = False
    from_bridge: bool = False
    mode: str | None = None
    session: str | None = None
    images: tuple[str, ...] = ()
    visual: str | None = None


def peel_target(body: str) -> tuple[str | None, str]:
    """Optional first-line ``target: <alias>`` inside a CURSOR_TASK body only."""
    if not isinstance(body, str):
        raise ValueError('Пустой блок CURSOR_TASK')
    lines = body.splitlines()
    if not lines:
        raise ValueError('Пустой блок CURSOR_TASK')
    match = TARGET_LINE.fullmatch(lines[0].strip())
    if not match:
        if not body.strip():
            raise ValueError('Пустой блок CURSOR_TASK')
        return None, body
    rest = '\n'.join(lines[1:]).strip('\n')
    if rest.startswith('\n'):
        rest = rest[1:]
    rest = rest.strip()
    if not rest:
        raise ValueError('После target: нужно непустое задание')
    return match.group(1), rest


@dataclass
class AgentRecord:
    alias: str
    title: str
    repo: str
    chat_id: str
    project_id: str
    executor: str = 'cursor'
    bound_at_ms: int = 0
    budget_s: int = DEFAULT_BUDGET_S
    cursor_mode: str = 'agent'
    cursor_model: str = 'auto'
    cursor_acp: bool = False
    acp_session_id: str = ''
    previous_acp_session_id: str = ''

    def public(self):
        result = dict(alias=self.alias, title=self.title, repo=self.repo,
                      chat_id=self.chat_id, project_id=self.project_id, executor=self.executor)
        if self.executor == 'cursor_cli':
            result.update(bound_at_ms=self.bound_at_ms, cursor_mode=self.cursor_mode, cursor_model=self.cursor_model)
            if self.cursor_acp:
                result.update(cursor_acp=True, acp_session_id=self.acp_session_id)
                if self.previous_acp_session_id:
                    result['previous_acp_session_id'] = self.previous_acp_session_id
        if self.executor == 'codex':
            result['budget_s'] = self.budget_s
        return result


class AgentRegistry:
    """Persistent alias → Cursor chat / repo bindings."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.agents: dict[str, AgentRecord] = {}
        self.default_alias = ''
        self.default_selected_at_ms = 0
        self.cursor_acp_budget_s = DEFAULT_ACP_BUDGET_S
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(data, dict) or not isinstance(data.get('agents'), dict):
            return
        saved_default = data.get('default_alias', '')
        self.default_alias = saved_default if isinstance(saved_default, str) else ''
        selected_at = data.get('default_selected_at_ms', 0)
        self.default_selected_at_ms = selected_at if type(selected_at) is int and selected_at >= 0 else 0
        budget = data.get('cursor_acp_budget_s')
        if self._valid_budget(budget):
            self.cursor_acp_budget_s = budget
        for alias, raw in data['agents'].items():
            if not isinstance(raw, dict):
                continue
            try:
                self.agents[alias] = self._validate(
                    alias=raw.get('alias', alias),
                    title=raw.get('title') or alias,
                    repo=raw.get('repo') or '',
                    chat_id=raw.get('chat_id') or '',
                    project_id=raw.get('project_id') or alias,
                    executor=raw.get('executor') or 'cursor',
                    bound_at_ms=raw.get('bound_at_ms', 0),
                    budget_s=raw.get('budget_s', DEFAULT_BUDGET_S),
                    cursor_mode=raw.get('cursor_mode', 'agent'),
                    cursor_model=raw.get('cursor_model') or 'auto',
                    cursor_acp=raw.get('cursor_acp', False),
                    acp_session_id=raw.get('acp_session_id', ''),
                    previous_acp_session_id=raw.get('previous_acp_session_id', ''),
                )
            except ValueError:
                continue

    def _save(self):
        payload = json.dumps(dict(
            version=1,
            default_alias=self.default_alias,
            default_selected_at_ms=self.default_selected_at_ms,
            cursor_acp_budget_s=self.cursor_acp_budget_s,
            agents={alias: agent.public() for alias, agent in sorted(self.agents.items())},
        ), ensure_ascii=False, indent=2)
        write_state(self.path, payload)

    @staticmethod
    def _valid_budget(seconds):
        # The WebView passes JavaScript integers to these same settings.
        return type(seconds) is int and 0 <= seconds <= 2**53 - 1

    @staticmethod
    def _validate(*, alias, title, repo, chat_id, project_id, executor='cursor', bound_at_ms=0,
                  budget_s=DEFAULT_BUDGET_S, cursor_mode='agent', cursor_model='auto', cursor_acp=False,
                  acp_session_id='', previous_acp_session_id=''):
        if not isinstance(alias, str) or not ALIAS.fullmatch(alias):
            raise ValueError('Некорректный alias агента')
        if executor != 'cursor' and executor not in LOCAL_EXECUTORS:
            raise ValueError('Неизвестный исполнитель')
        if executor == 'cursor':
            if not isinstance(chat_id, str) or not CHAT.fullmatch(chat_id) or chat_id.startswith('bc-'):
                raise ValueError('Некорректный Cursor chat ID')
            if chat_id == 'empty-state-draft':
                raise ValueError('Черновик нового чата нельзя привязать')
        elif executor == 'cursor_cli':
            from cli_dispatcher.cursor_cli_sessions import SESSION_RE
            if ((not cursor_acp and alias != CURSOR_CLI_ALIAS) or (cursor_acp and alias.casefold() == CURSOR_CLI_ALIAS.casefold())
                    or not SESSION_RE.fullmatch(chat_id or '')
                    or type(bound_at_ms) is not int or bound_at_ms <= 0):
                raise ValueError('Неверная привязка Cursor CLI')
            if type(cursor_acp) is not bool or (cursor_acp and (
                    cursor_mode not in ('agent', 'ask') or not isinstance(cursor_model, str)
                    or not MODEL_ID.fullmatch(cursor_model)
                    or not isinstance(acp_session_id, str)
                    or (acp_session_id and not SESSION_RE.fullmatch(acp_session_id))
                    or not isinstance(previous_acp_session_id, str)
                    or (previous_acp_session_id and not SESSION_RE.fullmatch(previous_acp_session_id)))):
                raise ValueError('Неверные настройки ACP')
        elif chat_id not in ('', None):
            raise ValueError('Локальный исполнитель не использует Cursor chat ID')
        chat_id = str(chat_id or '')
        if not isinstance(repo, str) or not repo.strip():
            raise ValueError('Нужен путь репозитория')
        repo_path = str(Path(repo))
        title = str(title or alias)[:120]
        project_id = str(project_id or alias).strip() or alias
        if len(project_id) > 128 or not re.fullmatch(r'[A-Za-z0-9_.-]+', project_id):
            raise ValueError('Некорректный project_id')
        if not AgentRegistry._valid_budget(budget_s):
            budget_s = DEFAULT_BUDGET_S
        return AgentRecord(alias=alias, title=title, repo=repo_path, chat_id=chat_id,
                           project_id=project_id, executor=executor, bound_at_ms=bound_at_ms, budget_s=budget_s,
                           cursor_mode=cursor_mode if cursor_mode in ('ask', 'agent') else 'agent',
                           cursor_model=cursor_model if isinstance(cursor_model, str) and MODEL_ID.fullmatch(cursor_model) else 'auto',
                           cursor_acp=cursor_acp, acp_session_id=acp_session_id,
                           previous_acp_session_id=previous_acp_session_id)

    def upsert(self, *, alias, chat_id='', repo, title='', project_id='', executor='cursor', bound_at_ms=0,
               cursor_acp=False, cursor_mode='agent', cursor_model='auto'):
        with self._lock:
            record = self._validate(
                alias=alias, title=title or alias, repo=repo,
                chat_id=chat_id, project_id=project_id or alias, executor=executor, bound_at_ms=bound_at_ms,
                cursor_acp=cursor_acp, cursor_mode=cursor_mode, cursor_model=cursor_model)
            prior = self.agents.get(alias)
            if any(name.casefold() == alias.casefold() and (cursor_acp or other.cursor_acp)
                   for name, other in self.agents.items()):
                raise ValueError('Название исполнителя уже занято')
            if prior and (prior.executor == 'cursor_cli') != (executor == 'cursor_cli'):
                raise ValueError('Alias уже используется другим исполнителем')
            if prior and prior.executor == executor == 'codex':
                record.budget_s = prior.budget_s
            if prior and executor == 'cursor_cli':
                record = replace(record, cursor_mode=prior.cursor_mode, cursor_model=prior.cursor_model,
                                 previous_acp_session_id=prior.previous_acp_session_id)
            for other in self.agents.values():
                if (record.executor == 'cursor' and other.executor == 'cursor'
                        and other.alias != record.alias and other.chat_id == record.chat_id):
                    raise ValueError('Этот Cursor-чат уже привязан к другому агенту')
            self.agents[record.alias] = record
            try:
                self._save()
            except OSError:
                if prior is None:
                    del self.agents[record.alias]
                else:
                    self.agents[record.alias] = prior
                raise
            return record

    def bind_acp_session(self, alias, chat_id, session_id, *, replace_session=None):
        from cli_dispatcher.cursor_cli_sessions import SESSION_RE

        with self._lock:
            agent = self.agents.get(alias)
            if (not agent or not agent.cursor_acp or agent.chat_id != chat_id
                    or not SESSION_RE.fullmatch(session_id or '')
                    or (replace_session is not None and agent.acp_session_id != replace_session)
                    or (replace_session is None and agent.acp_session_id and agent.acp_session_id != session_id)
                    or any(row.alias != alias and row.acp_session_id == session_id for row in self.agents.values())):
                raise ValueError('Неверная привязка сессии ACP')
            updated = replace(agent, acp_session_id=session_id,
                              previous_acp_session_id=agent.acp_session_id or agent.previous_acp_session_id)
            self.agents[alias] = updated
            try:
                self._save()
            except OSError:
                self.agents[alias] = agent
                raise
            return updated

    def restore_acp_session(self, alias, *, expected_session_id):
        """Return to the previous ACP session without replaying any task."""
        with self._lock:
            agent = self.agents.get(alias)
            previous = agent.previous_acp_session_id if agent else ''
            if (not agent or not agent.cursor_acp or not previous
                    or (expected_session_id is not None and agent.acp_session_id != expected_session_id)):
                raise ValueError('Предыдущая ACP-сессия недоступна')
            updated = replace(agent, acp_session_id=previous, previous_acp_session_id='')
            self.agents[alias] = updated
            try:
                self._save()
            except OSError:
                self.agents[alias] = agent
                raise
            return updated

    def clear_acp_session(self, alias):
        """Drop a bound ACP session ID without removing the executor."""
        with self._lock:
            agent = self.agents.get(alias)
            if not agent or not agent.cursor_acp:
                raise ValueError('Исполнитель CursorCLI не найден')
            if not agent.acp_session_id:
                return agent
            updated = replace(agent, acp_session_id='')
            self.agents[alias] = updated
            try:
                self._save()
            except OSError:
                self.agents[alias] = agent
                raise
            return updated

    def remove(self, alias: str):
        with self._lock:
            self.agents.pop(alias, None)
            self._save()

    def set_codex_budget(self, alias, seconds):
        if not self._valid_budget(seconds):
            raise ValueError('Укажите целое число секунд от 0')
        with self._lock:
            agent = self.agents.get(alias)
            if agent is None or agent.executor != 'codex':
                raise ValueError('Исполнитель Codex не найден')
            prior = agent.budget_s
            if seconds != prior:
                agent.budget_s = seconds
                try:
                    self._save()
                except OSError:
                    agent.budget_s = prior
                    raise

    def set_cursor_cli_preferences(self, alias, mode, model):
        if mode not in ('ask', 'agent') or not isinstance(model, str) or not MODEL_ID.fullmatch(model):
            raise ValueError('Укажите режим Ask или Agent и корректный ID модели')
        with self._lock:
            prior = self.agents.get(alias)
            if prior is None or prior.executor != 'cursor_cli':
                raise ValueError('Исполнитель CursorCLI не найден')
            agent = replace(prior, cursor_mode=mode, cursor_model=model)
            self.agents[alias] = agent
            try:
                self._save()
            except OSError:
                self.agents[alias] = prior
                raise
            return agent

    def set_cursor_acp_budget(self, seconds):
        if not self._valid_budget(seconds):
            raise ValueError('Укажите целое число секунд от 0')
        with self._lock:
            prior = self.cursor_acp_budget_s
            if prior == seconds:
                return
            self.cursor_acp_budget_s = seconds
            try:
                self._save()
            except OSError:
                self.cursor_acp_budget_s = prior
                raise

    def get(self, alias: str) -> AgentRecord:
        with self._lock:
            agent = self.agents.get(alias)
            if agent is None:
                raise KeyError(alias)
            return agent

    def resolve(self, target: str | None) -> AgentRecord | None:
        """None target → default lane (caller keeps legacy AutomaticCursor)."""
        if target is None:
            return None
        try:
            return self.get(target)
        except KeyError as exc:
            raise KeyError('unknown_target:' + target) from exc

    def list(self):
        with self._lock:
            return [agent.public() for agent in sorted(self.agents.values(), key=lambda a: a.alias)]

    def snapshot_bindings(self):
        with self._lock:
            return self.default_alias, sorted(self.agents.values(), key=lambda agent: agent.alias)

    def set_default(self, alias: str):
        with self._lock:
            if alias and alias not in self.agents:
                raise ValueError('Исполнитель не найден')
            self.default_alias = alias
            self.default_selected_at_ms = int(time.time() * 1000)
            self._save()


@dataclass
class QueuedTask:
    task_id: str
    project_id: str
    chat_id: str
    alias: str
    body: str
    digest: str
    source_id: str
    executor: str = 'cursor'
    repo: str = ''
    enqueued_at: float = field(default_factory=time.time)
    manual_permit: object | None = None
    cursor_mode: str = 'ask'
    acp_session: str | None = None
    gpt_binding: str | None = None
    binding_epoch: int | None = None
    model: str | None = None
    received_at_ms: int = 0
    budget_s: int = DEFAULT_BUDGET_S
    budget_warning: bool = False
    cursor_acp: bool = False
    images: tuple[str, ...] = ()
    visual: str = ''
    inbox_event_id: int | None = None


class AgentResultStore:
    """Per-task results on disk. Clipboard is never the only store."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, project_id: str, task_id: str) -> Path:
        safe_project = re.sub(r'[^A-Za-z0-9_.-]+', '_', project_id)[:80] or 'project'
        safe_task = re.sub(r'[^A-Za-z0-9_.-]+', '_', task_id)[:80] or 'task'
        directory = self.root / safe_project
        directory.mkdir(parents=True, exist_ok=True)
        return directory / (safe_task + '.json')

    def store(self, *, project_id, chat_id, task_id, alias, status, text='', detail='',
              request_text='', delivery='', title='', model='', session_id='', unconfirmed_pid=None,
              return_scope='', acp_diagnostics=None, codex_exit_diagnostics=None, images=None,
              gpt_binding=None, binding_epoch=None, return_intent_ns=None, executor='',
              compactions=None):
        with self._lock:
            existing = {}
            path = self._path(project_id, task_id)
            try:
                existing = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(existing, dict):
                    existing = {}
            except (OSError, ValueError, TypeError):
                existing = {}
            payload = dict(existing)
            payload.update(
                project_id=project_id, chat_id=chat_id, task_id=task_id, alias=alias,
                status=status, text=text if text != '' else existing.get('text', ''),
                detail=detail, stored_at=time.time(),
            )
            if request_text:
                payload['request_text'] = request_text
            elif 'request_text' not in payload and existing.get('request_text'):
                payload['request_text'] = existing['request_text']
            if delivery:
                payload['delivery'] = delivery
            if return_scope:
                payload['return_scope'] = return_scope
            if binding_epoch is not None:
                payload.update(binding_epoch=binding_epoch, gpt_binding=gpt_binding)
            if return_intent_ns is not None and 'return_intent_ns' not in payload:
                payload['return_intent_ns'] = return_intent_ns
            if acp_diagnostics is not None:
                payload['acp_diagnostics'] = acp_diagnostics
            if codex_exit_diagnostics is not None:
                payload['codex_exit_diagnostics'] = codex_exit_diagnostics
            if images is not None:
                payload['images'] = images
            if model:
                payload['model'] = model
            if session_id:
                payload['session_id'] = session_id
            if executor:
                payload['executor'] = executor
            if isinstance(compactions, dict):
                payload['compactions'] = dict(compactions)
            if unconfirmed_pid is not None:
                payload['unconfirmed_pid'] = unconfirmed_pid
            if title:
                payload['title'] = title
            elif not payload.get('title'):
                source = (request_text or payload.get('request_text') or text or detail or status or '').strip()
                first = next((line.strip() for line in source.splitlines() if line.strip()), '')
                for marker in ('<<<CURSOR_TASK>>>', '<<<END_CURSOR_TASK>>>', '<<<BRIDGE_RESULT>>>', '<<<END_BRIDGE_RESULT>>>'):
                    first = first.replace(marker, '').strip()
                payload['title'] = (first[:80] or status or 'Задача')
            write_state(path, json.dumps(payload, ensure_ascii=False, indent=2))
            return payload

    def get(self, project_id: str, task_id: str):
        path = self._path(project_id, task_id)
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def list_recent(self, *, alias: str | None = None, limit: int = 30):
        rows = []
        with self._lock:
            if not self.root.is_dir():
                return rows
            for path in self.root.glob('*/*.json'):
                try:
                    data = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError, TypeError):
                    continue
                if not isinstance(data, dict):
                    continue
                if alias and data.get('alias') != alias:
                    continue
                rows.append(data)
        rows.sort(key=lambda item: float(item.get('stored_at') or 0), reverse=True)
        return rows[: max(1, min(100, int(limit)))]

    def pending_returns(self):
        pending = []
        with self._lock:
            for path in self.root.glob('*/*.json'):
                item = self.get(path.parent.name, path.stem)
                if item and type(item.get('return_intent_ns')) is int and item['return_intent_ns'] > 0:
                    pending.append(item)
        return pending

    def finish_return_intent(self, project_id, task_id, intent_ns):
        with self._lock:
            item = self.get(project_id, task_id)
            if item and item.get('return_intent_ns') == intent_ns:
                item['return_intent_ns'] = 0
                write_state(self._path(project_id, task_id), json.dumps(item, ensure_ascii=False, indent=2))

    def knows_acp_session(self, *, project_id, chat_id, session_id):
        return bool(session_id and self._acp_session_results(project_id, chat_id, session_id))

    def last_completed_acp_session(self, *, project_id, chat_id):
        rows = self._acp_session_results(project_id, chat_id)
        completed = [row for row in rows if row.get('acp_diagnostics') and row.get('status') in ('sent', 'answered')]
        return max(completed, key=lambda row: row.get('stored_at') or 0, default={}).get('session_id')

    def last_acp_model(self, *, project_id, chat_id, session_id):
        rows = self._acp_session_results(project_id, chat_id, session_id)
        confirmed = [row for row in rows if row.get('model') and (
            row.get('status') in ('sent', 'answered') or
            (row.get('acp_diagnostics') or {}).get('prompt', {}).get('prompt_id'))]
        latest = max(confirmed, key=lambda row: row.get('stored_at') or 0, default={})
        return latest.get('model') or ''

    def _acp_session_results(self, project_id, chat_id, session_id=None):
        directory = self._path(project_id, 'lookup').parent
        matches = []
        with self._lock:
            for path in directory.glob('*.json'):
                item = self.get(project_id, path.stem)
                if (item and item.get('project_id') == project_id
                        and item.get('alias') == CURSOR_CLI_ALIAS and item.get('chat_id') == chat_id
                        and item.get('session_id')
                        and (session_id is None or item['session_id'] == session_id)):
                    matches.append(item)
        return matches


class AgentContextStore:
    """Compact per-project handoff for a GPT chat switch."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, project_id: str) -> Path:
        safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', project_id)[:80] or 'project'
        return self.root / (safe + '.json')

    def _load(self, project_id: str) -> dict:
        path = self._path(project_id)
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault('project_id', project_id)
        data.setdefault('tasks', [])
        data.setdefault('results', [])
        data.setdefault('decisions', [])
        data.setdefault('state_files', [])
        return data

    def note_task(self, project_id: str, task_id: str, summary: str):
        with self._lock:
            data = self._load(project_id)
            data['tasks'] = ([{'task_id': task_id, 'summary': summary[:240], 'at': time.time()}] + data['tasks'])[:20]
            write_state(self._path(project_id), json.dumps(data, ensure_ascii=False, indent=2))

    def note_result(self, project_id: str, task_id: str, status: str):
        with self._lock:
            data = self._load(project_id)
            data['results'] = ([{'task_id': task_id, 'status': status, 'at': time.time()}] + data['results'])[:20]
            write_state(self._path(project_id), json.dumps(data, ensure_ascii=False, indent=2))

    def note_decision(self, project_id: str, text: str):
        with self._lock:
            data = self._load(project_id)
            data['decisions'] = ([{'text': text[:240], 'at': time.time()}] + data['decisions'])[:20]
            write_state(self._path(project_id), json.dumps(data, ensure_ascii=False, indent=2))

    def link_state_file(self, project_id: str, path: str):
        with self._lock:
            data = self._load(project_id)
            if path not in data['state_files']:
                data['state_files'] = ([path] + data['state_files'])[:40]
            write_state(self._path(project_id), json.dumps(data, ensure_ascii=False, indent=2))

    def handoff(self, project_id: str, *, project_snapshot=None):
        if project_snapshot is not None:
            from cli_dispatcher.context_lifecycle import build_handoff

            return build_handoff(**project_snapshot)
        data = self._load(project_id)
        tasks = ', '.join(item['task_id'] for item in data.get('tasks', [])[:5]) or 'нет'
        results = ', '.join(f"{item['task_id']}:{item['status']}" for item in data.get('results', [])[:5]) or 'нет'
        decisions = '; '.join(item['text'] for item in data.get('decisions', [])[:3]) or 'нет'
        files = ', '.join(data.get('state_files', [])[:5]) or 'нет'
        return (
            f"project={project_id}\n"
            f"tasks={tasks}\n"
            f"results={results}\n"
            f"decisions={decisions}\n"
            f"state_files={files}\n"
        )


class AgentLane:
    """One agent: queue + busy flag + local stop. Does not block other lanes."""

    def __init__(self, agent: AgentRecord):
        self.agent = agent
        self.lock = threading.RLock()
        self.queue: list[QueuedTask] = []
        self.busy = False
        self.stop = threading.Event()
        self.last_error = ''
        self.seen_digests: set[str] = set()
        self.current: QueuedTask | None = None
        self.started_at_ms: int = 0

    def status(self, *, chat_available: bool | None, chat_error: str = '') -> str:
        if self.stop.is_set():
            return 'error' if self.last_error else 'unavailable'
        if chat_error:
            return 'error'
        if self.busy:
            return 'busy'
        if self.queue:
            return 'queued'
        if chat_available is True:
            return 'available'
        if chat_available is False:
            return 'unavailable'
        return 'unavailable'

    def enqueue(self, task: QueuedTask) -> str:
        with self.lock:
            if task.digest in self.seen_digests:
                return 'duplicate'
            if any(item.digest == task.digest for item in self.queue):
                return 'duplicate'
            if self.current and self.current.digest == task.digest:
                return 'duplicate'
            if self.stop.is_set():
                return 'stopped'
            self.seen_digests.add(task.digest)
            if len(self.seen_digests) > _SEEN_DIGEST_CAP:
                self.seen_digests = set(list(self.seen_digests)[-_SEEN_DIGEST_CAP:])
            self.queue.append(task)
            return 'queued'

    def peek(self, *, manual_only=False) -> QueuedTask | None:
        with self.lock:
            if self.stop.is_set() or self.busy or not self.queue:
                return None
            if manual_only:
                return next((task for task in self.queue if task.manual_permit is not None), None)
            return self.queue[0]

    def take(self, *, manual_only=False) -> QueuedTask | None:
        with self.lock:
            if self.stop.is_set() or self.busy or not self.queue:
                return None
            index = 0
            if manual_only:
                index = next((i for i, task in enumerate(self.queue) if task.manual_permit is not None), None)
                if index is None:
                    return None
            self.busy = True
            self.current = self.queue.pop(index)
            self.started_at_ms = int(time.time() * 1000)
            return self.current

    def cancel_queued(self, task_id: str) -> QueuedTask | None:
        with self.lock:
            for index, task in enumerate(self.queue):
                if task.task_id == task_id:
                    return self.queue.pop(index)
            return None

    def finish(self, ok: bool, detail: str = ''):
        with self.lock:
            if not ok:
                self.last_error = detail or self.last_error
            self.current = None
            self.busy = False
            self.started_at_ms = 0

    @staticmethod
    def _task_title(task: QueuedTask) -> str:
        source = (task.body or '').strip()
        for marker in ('<<<CURSOR_TASK>>>', '<<<END_CURSOR_TASK>>>', '<<<BRIDGE_RESULT>>>', '<<<END_BRIDGE_RESULT>>>'):
            source = source.replace(marker, '')
        lines = [line.strip() for line in source.splitlines() if line.strip()]
        while lines and lines[0].lower().startswith('target:'):
            lines.pop(0)
        first = lines[0] if lines else ''
        return (first[:80] or task.task_id or 'Задача')

    def request_stop(self):
        self.stop.set()
        with self.lock:
            dropped = list(self.queue)
            self.queue.clear()
            return dropped


def probe_chat_availability(rows, chat_id: str) -> tuple[str, str]:
    """Read-only: mounted / openable / absent. Never treats a hidden guess as ready."""
    identity = [row for row in rows if isinstance(row, dict) and row.get('pin') == chat_id]
    if not identity:
        return 'unavailable', 'chat_not_in_window'
    mounted = [row for row in identity if row.get('available') is True and row.get('ws_url')]
    if len(mounted) > 1:
        return 'error', 'ambiguous_panel'
    if len(mounted) == 1:
        return 'available', 'mounted'
    # Sidebar row exists but panel is not mounted / may be DOM-evicted.
    openable = [row for row in identity if row.get('selectable') is True and row.get('ws_url')]
    if len(openable) == 1:
        return 'needs_open', 'panel_not_mounted'
    return 'unavailable', 'panel_absent_from_dom'


class MultiAgentHub:
    """Registry + independent lanes + result/context stores."""

    def __init__(self, root: Path, *, list_chats=None, deliver=None, open_chat=None,
                 probe_executor=None, max_parallel: int | None = None, admission=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry = AgentRegistry(self.root / 'agents.json')
        self.results = AgentResultStore(self.root / 'results')
        self.contexts = AgentContextStore(self.root / 'contexts')
        from cli_dispatcher.task_activity import TaskActivityStore
        self.activity = TaskActivityStore(self.root / 'activity')
        self.queue_path = self.root / 'lanes_queue.json'
        self.list_chats = list_chats
        self.deliver = deliver
        self.open_chat = open_chat
        self.probe_executor = probe_executor
        self.admission = admission
        self._lanes: dict[str, AgentLane] = {}
        self._lock = threading.RLock()
        # Alias → operation id for an in-flight ACP transfer. Guarded by _lock.
        self._transfers: dict[str, str] = {}
        self.global_stop = threading.Event()
        self._stopped_bindings: set[str] = set()
        self.max_parallel = DEFAULT_MAX_PARALLEL
        # Per-executor probe/cache: Cursor CDP failure must not wipe Codex (and vice versa).
        self._probe_cache: dict[str, dict] = {}
        self._probe_lock = threading.RLock()
        self._completion_callbacks: list = []
        self._worker_reports: list[dict] = []
        self._worker_reports_lock = threading.Lock()
        self._workers: set[threading.Thread] = set()
        # Tasks refused before any executor call are kept here instead of being
        # dropped: the owner reviews them later. Never re-executed automatically.
        self.quarantine_path = self.root / 'quarantine.json'
        self.transitions = self.root / 'transitions'
        for agent in self.registry.list():
            self._lane(self.registry.get(agent['alias']))
        self._load_queues()
        self._recover_claims()
        if max_parallel is not None:
            self.set_max_parallel(max_parallel)

    def on_completion(self, callback) -> None:
        """Register inbox/result/gpt_return callback for async lane completions."""
        if callable(callback):
            self._completion_callbacks.append(callback)

    def begin_transfer(self, alias, operation_id='') -> str:
        """Mark an alias as transferring. New tasks for it are refused, not queued."""
        with self._lock:
            if alias in self._transfers:
                raise ValueError('Перенос этой сессии уже выполняется')
            self._transfers[alias] = str(operation_id or '')
            return self._transfers[alias]

    def end_transfer(self, alias) -> None:
        with self._lock:
            self._transfers.pop(alias, None)

    def transfer_state(self, alias) -> str:
        with self._lock:
            return 'running' if alias in self._transfers else 'idle'

    def activate_transfer(self, alias, chat_id, session_id, *, replace_session):
        """Bind the new session at the end of an in-flight transfer. Guard-exempt."""
        with self._lock:
            agent = self.registry.bind_acp_session(alias, chat_id, session_id, replace_session=replace_session)
            lane = self._lanes.get(alias)
            if lane is not None:
                lane.agent = agent
            return agent

    def _emit_completion(self, reports: list[dict]) -> None:
        if not reports:
            return
        for callback in list(self._completion_callbacks):
            try:
                callback(reports)
            except Exception:
                pass

    def _cache_probe(self, executor: str, payload: dict) -> dict:
        stamped = dict(payload)
        stamped.setdefault('checked_at_ms', int(time.time() * 1000))
        stamped.setdefault('source', executor)
        with self._probe_lock:
            self._probe_cache[executor] = stamped
        return stamped

    def _probe_cursor_chats(self) -> dict:
        try:
            chats = list(self.list_chats()) if callable(self.list_chats) else []
        except Exception as exc:
            return self._cache_probe('cursor', dict(
                ok=False, chats=[], error=type(exc).__name__,
                unavailable_reason=type(exc).__name__,
            ))
        return self._cache_probe('cursor', dict(ok=True, chats=chats, error='', unavailable_reason=None))

    def _probe_codex_agent(self, agent: AgentRecord) -> dict:
        return self._probe_local_agent(agent)

    def _probe_local_agent(self, agent: AgentRecord) -> dict:
        try:
            probe = self.probe_executor(agent) if callable(self.probe_executor) else {}
        except Exception as exc:
            probe = dict(available=False, detail=type(exc).__name__)
        ready = agent.executor + '_ready'
        missing = agent.executor + '_unavailable'
        payload = dict(
            ok=probe.get('available') is True,
            available=probe.get('available') is True,
            detail=str(probe.get('detail') or (
                ready if probe.get('available') is True else missing)),
            unavailable_reason=None if probe.get('available') is True else str(
                probe.get('detail') or missing),
        )
        # Cache per executor+alias so one local probe failure does not poison another.
        return self._cache_probe(agent.executor + ':' + agent.alias, payload)

    def _lane(self, agent: AgentRecord) -> AgentLane:
        with self._lock:
            lane = self._lanes.get(agent.alias)
            if lane is None or lane.stop.is_set():
                lane = AgentLane(agent)
                self._lanes[agent.alias] = lane
            else:
                lane.agent = agent
            return lane

    def register(self, *, alias, chat_id='', repo, title='', project_id='', executor='cursor', bound_at_ms=0,
                 cursor_acp=False, cursor_mode='agent', cursor_model='auto'):
        with self._lock:
            agent = self.registry.upsert(alias=alias, chat_id=chat_id, repo=repo,
                                         title=title, project_id=project_id, executor=executor,
                                         bound_at_ms=bound_at_ms, cursor_acp=cursor_acp,
                                         cursor_mode=cursor_mode, cursor_model=cursor_model)
            self._lane(agent)
        self.contexts.link_state_file(agent.project_id, str(self.root / 'agents.json'))
        return agent.public()

    def bind_cursor_acp_session(self, alias, chat_id, session_id, *, replace_session=None):
        with self._lock:
            if alias in self._transfers:
                raise ValueError('Идёт перенос ACP-сессии — привязку менять нельзя')
            agent = self.registry.bind_acp_session(alias, chat_id, session_id, replace_session=replace_session)
            lane = self._lanes.get(alias)
            if lane is not None:
                lane.agent = agent

    def clear_cursor_acp_session(self, alias):
        with self._lock:
            agent = self.registry.clear_acp_session(alias)
            lane = self._lanes.get(alias)
            if lane is not None:
                lane.agent = agent
            return agent

    def restore_cursor_acp_session(self, alias, *, expected_session_id=None):
        with self._lock:
            agent = self.registry.restore_acp_session(alias, expected_session_id=expected_session_id)
            lane = self._lanes.get(alias)
            if lane is not None:
                lane.agent = agent
            return agent

    def unregister(self, alias: str):
        with self._lock:
            lane = self._lanes.pop(alias, None)
            if lane:
                lane.request_stop()
            self.registry.remove(alias)
    def stop_all(self):
        self.global_stop.set()
        with self._lock:
            dropped = [task for lane in self._lanes.values() for task in lane.request_stop()]
            self._save_queues()
        self._report_stopped_queue(dropped)

    def stop_and_wait(self):
        self.global_stop.set()
        with self._lock:
            for lane in self._lanes.values():
                lane.stop.set()
            workers = list(self._workers)
        for worker in workers:
            worker.join()

    def stop_agent(self, alias: str):
        with self._lock:
            lane = self._lanes.get(alias)
            if lane is None:
                raise KeyError(alias)
            dropped = lane.request_stop()
            self._save_queues()
        self._report_stopped_queue(dropped)

    def stop_binding(self, binding_id: str):
        """Drop queued work of one GPT channel without stopping a shared agent lane."""
        if not isinstance(binding_id, str) or not binding_id:
            return
        dropped = []
        with self._lock:
            self._stopped_bindings.add(binding_id)
            for lane in self._lanes.values():
                with lane.lock:
                    keep = []
                    for task in lane.queue:
                        if task.gpt_binding == binding_id:
                            dropped.append(task)
                        else:
                            keep.append(task)
                    lane.queue = keep
            self._save_queues()
        self._report_stopped_queue(dropped)

    def clear_binding_stop(self, binding_id: str):
        if not isinstance(binding_id, str) or not binding_id:
            return
        with self._lock:
            self._stopped_bindings.discard(binding_id)

    def cancel_task(self, task_id: str) -> bool:
        """Drop one queued task by id. Running turns stay with stop_agent / STOP."""
        if not isinstance(task_id, str) or not task_id:
            return False
        dropped = None
        with self._lock:
            for lane in self._lanes.values():
                dropped = lane.cancel_queued(task_id)
                if dropped is not None:
                    self._save_queues()
                    break
        if dropped is None:
            return False
        self._report_stopped_queue([dropped])
        return True

    def set_max_parallel(self, value: int) -> int:
        if type(value) is not int or not 1 <= value <= _MAX_PARALLEL_LIMIT:
            raise ValueError(f'max_parallel must be 1..{_MAX_PARALLEL_LIMIT}')
        with self._lock:
            self.max_parallel = value
            self._save_queues()
        return value

    def _report_stopped_queue(self, tasks):
        reports = []
        for task in tasks:
            item = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='stopped', detail='stopped', request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'stopped')
            if task.manual_permit is None:
                reports.append(dict(result='stopped', task=item))
        self._emit_completion(reports)

    def _task_to_dict(self, task: QueuedTask) -> dict | None:
        # Owner one-shot permits are process-local and must not revive after restart.
        if task.manual_permit is not None:
            return None
        payload = {key: getattr(task, key) for key in _QUEUE_TASK_FIELDS}
        payload['images'] = list(task.images or ())
        return payload

    def _task_from_dict(self, raw) -> QueuedTask | None:
        if not isinstance(raw, dict):
            return None
        try:
            task = QueuedTask(
                task_id=str(raw['task_id']),
                project_id=str(raw.get('project_id') or ''),
                chat_id=str(raw.get('chat_id') or ''),
                alias=str(raw['alias']),
                body=str(raw.get('body') or ''),
                digest=str(raw['digest']),
                source_id=str(raw.get('source_id') or ''),
                executor=str(raw.get('executor') or 'cursor'),
                repo=str(raw.get('repo') or ''),
                enqueued_at=float(raw.get('enqueued_at') or time.time()),
                cursor_mode=str(raw.get('cursor_mode') or 'ask'),
                acp_session=raw.get('acp_session'),
                gpt_binding=raw.get('gpt_binding'),
                binding_epoch=raw.get('binding_epoch'),
                model=raw.get('model'),
                received_at_ms=int(raw.get('received_at_ms') or 0),
                budget_s=int(raw.get('budget_s') or DEFAULT_BUDGET_S),
                budget_warning=bool(raw.get('budget_warning')),
                cursor_acp=bool(raw.get('cursor_acp')),
                images=tuple(str(item) for item in (raw.get('images') or ()) if item),
                visual=str(raw.get('visual') or ''),
                inbox_event_id=raw.get('inbox_event_id'),
            )
        except (KeyError, TypeError, ValueError):
            return None
        if not task.task_id or not task.alias or not task.digest:
            return None
        return task

    def _save_queues(self):
        lanes = {}
        for alias, lane in sorted(self._lanes.items()):
            with lane.lock:
                queue = []
                for task in lane.queue:
                    payload = self._task_to_dict(task)
                    if payload is not None:
                        queue.append(payload)
                lanes[alias] = dict(
                    seen_digests=list(lane.seen_digests)[-_SEEN_DIGEST_CAP:],
                    queue=queue,
                )
        write_state(self.queue_path, json.dumps(dict(
            version=1, max_parallel=self.max_parallel, lanes=lanes,
        ), ensure_ascii=False, indent=2))

    def _claim_path(self, task_id):
        return self.transitions / f'{sha(task_id)}.json'

    def _journal_claim(self, task):
        payload = self._task_to_dict(task)
        if payload is None:  # Manual permits never survive the process.
            return
        owner = os.getpid()
        created = process_creation(owner)
        if created is None:
            raise RuntimeError('task_owner_identity_unavailable')
        write_state(self._claim_path(task.task_id), json.dumps(dict(
            owner_pid=owner, owner_created=created, task=payload), ensure_ascii=False),
            replace=False)

    def _finish_claim(self, task):
        result = self.results.get(task.project_id, task.task_id) or {}
        if result.get('status') in _TERMINAL_TASK:
            self._claim_path(task.task_id).unlink(missing_ok=True)

    def _recover_claims(self):
        for path in sorted(self.transitions.glob('*.json')):
            row = json.loads(path.read_text(encoding='utf-8'))
            task = self._task_from_dict(row['task'])
            if task is None or path != self._claim_path(task.task_id):
                raise ValueError('task_transition_invalid')
            state = process_identity_state(row.get('owner_pid'), row.get('owner_created'))
            lane = self._lanes.get(task.alias)
            if lane is not None:
                lane.queue = [item for item in lane.queue
                              if item.task_id != task.task_id and item.digest != task.digest]
                lane.seen_digests.add(task.digest)
            if state not in ('gone', 'reused'):
                continue  # Still owned or unverified. Keep the durable record fenced.
            existing = self.results.get(task.project_id, task.task_id) or {}
            if existing.get('status') not in _TERMINAL_TASK:
                self._quarantine_result(task, 'execution_outcome_unconfirmed')
            self._save_queues()
            path.unlink()

    def _load_queues(self):
        try:
            data = json.loads(self.queue_path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        parallel = data.get('max_parallel', DEFAULT_MAX_PARALLEL)
        if type(parallel) is int and 1 <= parallel <= _MAX_PARALLEL_LIMIT:
            self.max_parallel = parallel
        lanes = data.get('lanes')
        if not isinstance(lanes, dict):
            return
        for alias, raw in lanes.items():
            if not isinstance(raw, dict):
                continue
            lane = self._lanes.get(alias)
            if lane is None or lane.stop.is_set():
                continue
            digests = raw.get('seen_digests')
            queue_raw = raw.get('queue')
            with lane.lock:
                if isinstance(digests, list):
                    lane.seen_digests = {str(item) for item in digests if isinstance(item, str)}
                if isinstance(queue_raw, list):
                    restored = []
                    for item in queue_raw:
                        task = self._task_from_dict(item)
                        if task is None or task.alias != alias:
                            continue
                        if any(existing.digest == task.digest for existing in restored):
                            continue
                        restored.append(task)
                        lane.seen_digests.add(task.digest)
                    lane.queue = restored

    def _active_count(self) -> int:
        return sum(1 for lane in self._lanes.values() if lane.busy)

    def _may_start(self, lane: AgentLane, task: QueuedTask) -> bool:
        if self.global_stop.is_set() or lane.stop.is_set():
            return False
        if task.gpt_binding and task.gpt_binding in self._stopped_bindings:
            return False
        key = repo_key(task.repo)
        session = task.acp_session or lane.agent.acp_session_id or ''
        for other in self._lanes.values():
            if other is lane or not other.busy:
                continue
            current = other.current
            if current is None:
                continue
            if key and repo_key(current.repo) == key:
                return False
            other_session = current.acp_session or other.agent.acp_session_id or ''
            if session and other_session and session == other_session:
                return False
        return True

    def clear_global_stop(self):
        """New owner arm resumes global stop and recreates stopped lanes from the registry."""
        self.global_stop.clear()
        with self._lock:
            for item in self.registry.list():
                self._lane(self.registry.get(item['alias']))

    def snapshot(self):
        rows = []
        with self._lock:
            lanes = list(self._lanes.values())
        need_cursor = any(lane.agent.executor not in LOCAL_EXECUTORS for lane in lanes)
        cursor_probe = self._probe_cursor_chats() if need_cursor else dict(
            ok=True, chats=[], error='', checked_at_ms=int(time.time() * 1000), source='cursor')
        chats = list(cursor_probe.get('chats') or [])
        chat_error = '' if cursor_probe.get('ok') else str(cursor_probe.get('error') or 'cdp_down')
        for lane in sorted(lanes, key=lambda item: item.agent.alias):
            if lane.agent.executor in LOCAL_EXECUTORS:
                probe = self._probe_local_agent(lane.agent)
                availability = 'available' if probe.get('available') is True else 'unavailable'
                detail = str(probe.get('detail') or (
                    lane.agent.executor + '_ready' if availability == 'available'
                    else lane.agent.executor + '_unavailable'))
                source = lane.agent.executor
                checked_at_ms = int(probe.get('checked_at_ms') or 0)
                unavailable_reason = probe.get('unavailable_reason')
            else:
                availability, detail = (
                    ('unavailable', chat_error or 'cdp_down')
                    if chat_error else probe_chat_availability(chats, lane.agent.chat_id)
                )
                source = 'desktop-cdp'
                checked_at_ms = int(cursor_probe.get('checked_at_ms') or 0)
                unavailable_reason = None if availability == 'available' else detail
            status = lane.status(
                chat_available=(availability == 'available'),
                chat_error=(detail if availability == 'error' else (chat_error or ''))
                if lane.agent.executor not in LOCAL_EXECUTORS else '',
            )
            if availability == 'needs_open' and status == 'unavailable':
                # Openable but not proven mounted — still unavailable for Send.
                status = 'unavailable'
            rows.append(dict(
                **lane.agent.public(),
                status=status,
                queue_length=len(lane.queue),
                busy=lane.busy,
                availability=availability,
                detail=detail or lane.last_error,
                stopped=lane.stop.is_set(),
                source=source,
                checked_at_ms=checked_at_ms,
                unavailable_reason=unavailable_reason,
                stale=False,
            ))
        return dict(
            agents=rows,
            global_stop=self.global_stop.is_set(),
            default_alias=self.registry.default_alias,
            probes=dict(self._probe_cache),
        )

    def activity_snapshot(self):
        """Fast in-memory activity read; never probes Cursor or starts an agent."""
        with self._lock:
            lanes = list(self._lanes.values())
        rows = []
        for lane in lanes:
            with lane.lock:
                task = lane.current
                queue = [
                    dict(
                        task_id=item.task_id,
                        title=AgentLane._task_title(item),
                        received_at_ms=int(item.received_at_ms or 0),
                        enqueued_at_ms=int((item.enqueued_at or 0) * 1000),
                    )
                    for item in lane.queue
                ]
                rows.append(dict(
                    **lane.agent.public(), busy=bool(lane.busy),
                    queue_length=len(lane.queue), queue=queue,
                    stopped=lane.stop.is_set(),
                    current_task_id=(task.task_id if task else ''),
                    current_started_at_ms=int(lane.started_at_ms or 0) if task else 0,
                    current_title=(AgentLane._task_title(task) if task else ''),
                    **(dict(budget_warning=bool(task and task.budget_warning))
                       if lane.agent.executor == 'codex' else {}),
                ))
        return dict(agents=rows, global_stop=self.global_stop.is_set(),
                    default_alias=self.registry.default_alias,
                    max_parallel=self.max_parallel)

    def set_codex_budget(self, alias, seconds):
        with self._lock:
            self.registry.set_codex_budget(alias, seconds)

    def set_cursor_cli_preferences(self, alias, mode, model):
        with self._lock:
            if alias in self._transfers:
                raise ValueError('Идёт перенос ACP-сессии — настройки менять нельзя')
            agent = self.registry.set_cursor_cli_preferences(alias, mode, model)
            lane = self._lanes.get(alias)
            if lane is not None:
                lane.agent = agent

    def set_cursor_acp_budget(self, seconds):
        with self._lock:
            self.registry.set_cursor_acp_budget(seconds)

    def history(self, alias: str | None = None, limit: int = 30):
        if alias:
            try:
                agent = self.registry.get(alias)
            except KeyError:
                return dict(alias=alias, items=[])
            items = self.results.list_recent(alias=alias, limit=limit)
            return dict(alias=alias, project_id=agent.project_id, items=items)
        return dict(alias=None, items=self.results.list_recent(limit=limit))

    def roster_text(self) -> str:
        """Human/GPT paste of registered targets. Not a Cursor send."""
        snap = self.snapshot()
        lines = ['BRIDGE_AGENTS', 'global_stop=' + ('yes' if snap.get('global_stop') else 'no')]
        agents = snap.get('agents') or []
        if not agents:
            lines.append('(нет зарегистрированных агентов)')
            return '\n'.join(lines)
        for agent in agents:
            lines.append(
                f"- {agent.get('alias')}: status={agent.get('status')} "
                f"chat={agent.get('chat_id')} repo={agent.get('repo')} "
                f"queue={agent.get('queue_length')} detail={agent.get('detail') or '-'}"
            )
        return '\n'.join(lines)

    @staticmethod
    def is_agents_status_request(body: str) -> bool:
        text = (body or '').strip()
        return bool(re.fullmatch(r'(?ai)bridge:\s*agents', text))

    def inbox_tasks(self):
        """Snapshot inbox identities before entering a SQLite transaction."""
        identities = set()
        with self._lock:
            for lane in self._lanes.values():
                with lane.lock:
                    for task in (*lane.queue, lane.current):
                        if task is not None and task.inbox_event_id is not None:
                            identities.add((task.inbox_event_id, task.source_id, task.task_id))
        return identities

    def route(self, parsed: ParsedCommand, *, source_id: str, received_at_ms: int = 0,
              manual_permit=None, gpt_binding=None, cursor_mode=None, gpt_pin: str = '',
              visual_path: str = '', visual_sha256: str = '', binding_epoch=None, inbox_event_id=None) -> dict:
        """Enqueue a targeted command. Unknown target refuses without delivery."""
        with self._lock:
            return self._route(parsed, source_id, received_at_ms, manual_permit, gpt_binding,
                               cursor_mode, gpt_pin, visual_path, visual_sha256, binding_epoch, inbox_event_id)

    def _route(self, parsed, source_id, received_at_ms, manual_permit, gpt_binding, cursor_mode=None,
               gpt_pin='', visual_path='', visual_sha256='', binding_epoch=None, inbox_event_id=None):
        if self.global_stop.is_set():
            return dict(ok=False, result='stopped', reason='global_stop')
        if gpt_binding and gpt_binding in self._stopped_bindings:
            return dict(ok=False, result='stopped', reason='channel_stopped')
        if parsed.target is None:
            return dict(ok=False, result='use_default', reason='no_target')
        if inbox_event_id is not None:
            for event_id, origin, task_id in self.inbox_tasks():
                if (event_id, origin) == (inbox_event_id, source_id):
                    return dict(ok=False, result='duplicate', reason='duplicate', task_id=task_id)
        try:
            target = parsed.target
            if parsed.from_bridge:
                aliases = [row['alias'] for row in self.registry.list()
                           if row['alias'].casefold() == target.casefold()]
                if len(aliases) > 1:
                    return dict(ok=False, result='ambiguous_target', reason='ambiguous_target')
                if not aliases:
                    return dict(ok=False, result='unknown_target', reason='unknown_target')
                target = aliases[0]
            agent = self.registry.resolve(target)
        except KeyError:
            return dict(ok=False, result='unknown_target', reason='unknown_target', target=parsed.target)
        assert agent is not None
        if agent.alias in self._transfers:
            # A session transfer is preparing a new session for this alias. The
            # task is refused, not queued: it must not land in either session.
            return dict(ok=False, result='refused', reason='acp_transfer_in_progress',
                        task_id=None)
        cursor_mode = parsed.mode or cursor_mode or (agent.cursor_mode if agent.executor == 'cursor_cli' else 'ask')
        if (parsed.mode is not None or parsed.session is not None or cursor_mode != 'ask') and (
                agent.executor != 'cursor_cli'
                or cursor_mode not in ('ask', 'agent', 'agent_new')
                or (cursor_mode == 'agent_new' and manual_permit is None)
                or (cursor_mode == 'agent' and manual_permit is None and not gpt_binding)
                or (parsed.session is not None and cursor_mode != 'agent')
                or (agent.cursor_acp and agent.acp_session_id and cursor_mode == 'agent_new')):
            return dict(ok=False, result='refused', reason='cursor_cli_mode_or_binding_invalid')
        if parsed.model and agent.executor not in ('codex', 'cursor_cli'):
            return dict(ok=False, result='model_not_supported', reason='model_not_supported')
        if manual_permit is None and agent.executor == 'cursor_cli' and received_at_ms <= agent.bound_at_ms:
            return dict(ok=False, result='executor_retargeted', reason='executor_retargeted')
        model = parsed.model
        if agent.executor == 'cursor_cli' and model is None:
            # The saved model belongs to the saved mode's catalogue. An explicit
            # override to a different catalogue can still use Auto.
            model = agent.cursor_model if cursor_mode == agent.cursor_mode or agent.cursor_acp else 'auto'
        session = parsed.session
        if agent.cursor_acp and session and session != agent.acp_session_id:
            return dict(ok=False, result='refused', reason='cursor_acp_session_not_known_for_binding')
        if cursor_mode == 'agent':
            if agent.cursor_acp:
                session = agent.acp_session_id
            elif not session:
                session = self.results.last_completed_acp_session(project_id=agent.project_id, chat_id=agent.chat_id)
            if not session:
                return dict(ok=False, result='refused', reason='cursor_acp_session_required')
        lane = self._lane(agent)
        if lane.agent.chat_id != agent.chat_id:
            return dict(ok=False, result='chat_mismatch', reason='registry_chat_mismatch')
        # Visual attachments: validate on disk before the task is accepted, so a task that
        # declares an image can never run without it.
        images: tuple[str, ...] = tuple(getattr(parsed, 'images', ()) or ())
        requested_visual = getattr(parsed, 'visual', None)
        if requested_visual:
            # `visual: <id>` — the EXTENSION captured the marked block and passed a local
            # path over Native Messaging. No CDP port, no second Chrome, no extra capture.
            if agent.executor != 'codex':
                return dict(ok=False, result='refused', reason='visual_requires_codex')
            try:
                from bridge.visual.auto_capture import plan_visual
                captured, refusal = plan_visual(requested_visual,
                                                visual_path=visual_path,
                                                visual_sha256=visual_sha256)
            except Exception:
                captured, refusal = (), dict(reason='visual_plan_failed', detail='import')
            if refusal:
                return dict(ok=False, result='refused', reason=refusal.get('reason'),
                            detail=refusal.get('detail') or '', visual=requested_visual)
            images = tuple(captured)
        if images:
            if agent.executor != 'codex':
                return dict(ok=False, result='refused', reason='images_require_codex')
            try:
                from cli_dispatcher.visual_attachment import resolve_for_task
                resolved, refusal = resolve_for_task(images, required=True)
            except Exception:
                resolved, refusal = [], 'image_check_failed'
            if refusal:
                return dict(ok=False, result='refused', reason=refusal)
            images = tuple(item.path for item in resolved)
        task = QueuedTask(
            task_id=str(uuid.uuid4()),
            project_id=agent.project_id,
            chat_id=agent.chat_id,
            alias=agent.alias,
            body=parsed.body,
            digest=sha(agent.alias + '\0' + source_id + '\0' + parsed.body + '\0' + '|'.join(images)),
            source_id=source_id,
            executor=agent.executor,
            repo=agent.repo,
            manual_permit=manual_permit,
            cursor_mode=cursor_mode,
            cursor_acp=agent.cursor_acp,
            acp_session=session,
            gpt_binding=gpt_binding,
            binding_epoch=binding_epoch,
            inbox_event_id=inbox_event_id,
            model=model,
            received_at_ms=received_at_ms,
            budget_s=self.registry.cursor_acp_budget_s if agent.executor == 'cursor_cli' else agent.budget_s,
            images=images,
            visual=requested_visual or '',
        )
        outcome = lane.enqueue(task)
        if outcome == 'duplicate':
            return dict(ok=False, result='duplicate', reason='duplicate', alias=agent.alias, task_id=task.task_id)
        if outcome == 'stopped':
            return dict(ok=False, result='stopped', reason='agent_stopped', alias=agent.alias)
        self._save_queues()
        self.contexts.note_task(agent.project_id, task.task_id, parsed.body[:240])
        return dict(ok=True, result='queued', alias=agent.alias, task_id=task.task_id,
                    project_id=agent.project_id, chat_id=agent.chat_id, executor=agent.executor,
                    images=list(images))

    def drain_completions(self) -> list[dict]:
        """Take finished async lane reports without starting new work."""
        with self._worker_reports_lock:
            reports = list(self._worker_reports)
            self._worker_reports.clear()
        return reports

    def _claim_ready_batch(self, *, max_tasks, manual_only, limit_parallel: bool
                           ) -> list[tuple[AgentLane, QueuedTask]]:
        batch: list[tuple[AgentLane, QueuedTask]] = []
        with self._lock:
            if self.global_stop.is_set():
                return batch
            active = self._active_count()
            for alias in list(self._lanes.keys()):
                if len(batch) >= max_tasks:
                    break
                if limit_parallel and active >= self.max_parallel:
                    break
                lane = self._lanes.get(alias)
                if lane is None or lane.stop.is_set():
                    continue
                peeked = lane.peek(manual_only=manual_only)
                if peeked is None:
                    continue
                if peeked.gpt_binding and peeked.gpt_binding in self._stopped_bindings:
                    dropped = lane.take(manual_only=manual_only)
                    if dropped is not None:
                        lane.finish(False, 'stopped')
                        self._report_stopped_queue([dropped])
                    continue
                # Concurrent workers must not share a worktree; sync ask turns run one-by-one.
                if limit_parallel and not self._may_start(lane, peeked):
                    continue
                self._journal_claim(peeked)
                task = lane.take(manual_only=manual_only)
                if task is None:
                    continue
                batch.append((lane, task))
                active += 1
            if batch:
                self._save_queues()
        return batch

    def _start_ready_workers(self, *, max_tasks=8, manual_only=False) -> list[threading.Thread]:
        workers: list[threading.Thread] = []
        with self._lock:
            for lane, task in self._claim_ready_batch(
                    max_tasks=max_tasks, manual_only=manual_only, limit_parallel=True):
                workers.append(self._spawn_lane_worker(lane, task))
        return workers

    def process_ready(self, *, max_tasks=8, wait: bool = True, join_timeout: float | None = None,
                      manual_only=False) -> list[dict]:
        """Start at most one turn per ready lane within max_parallel and worktree locks.

        wait=True is for offline tests that want a synchronous ask turn. Production
        inbox dispatch must use wait=False so Codex/Cursor never HOL-block acceptance.
        Both paths enforce max_parallel and the shared-worktree mutex.
        """
        finished = [] if manual_only else self.drain_completions()
        if wait:
            workers: list[threading.Thread] = []
            # One claim wave only (at most one task per lane), still under max_parallel.
            for lane, task in self._claim_ready_batch(
                    max_tasks=max_tasks, manual_only=manual_only, limit_parallel=True):
                if task.cursor_mode == 'ask':
                    finished.append(self._run_task(lane, task))
                else:
                    workers.append(self._spawn_lane_worker(lane, task))
            if not workers:
                return finished
        else:
            workers = self._start_ready_workers(max_tasks=max_tasks, manual_only=manual_only)
        if join_timeout is not None and workers:
            deadline = time.monotonic() + max(0.0, float(join_timeout))
            for worker in workers:
                remaining = deadline - time.monotonic()
                worker.join(timeout=max(0.0, remaining))
            finished.extend(self.drain_completions())
        return finished

    def _spawn_lane_worker(self, lane: AgentLane, task: QueuedTask) -> threading.Thread:
        def run():
            try:
                report = self._run_task(lane, task)
            except Exception as exc:  # noqa: BLE001
                lane.finish(False, type(exc).__name__)
                report = dict(ok=False, result='error', error=type(exc).__name__,
                              task=dict(task_id=task.task_id, alias=task.alias))
            with self._worker_reports_lock:
                self._worker_reports.append(report)
            self._emit_completion([report])
            # Fill free parallel slots without draining completion reports.
            try:
                self._start_ready_workers()
            except Exception:
                pass
            finally:
                with self._lock:
                    self._workers.discard(threading.current_thread())

        worker = threading.Thread(
            target=run,
            name=f'bridge-lane-{lane.agent.alias}',
            daemon=True,
        )
        with self._lock:
            self._workers.add(worker)
            worker.start()
        return worker

    def _run_task(self, lane: AgentLane, task: QueuedTask) -> dict:
        report = None
        try:
            report = self._execute_task(lane, task)
            self._finish_claim(task)
            return report
        finally:
            if task.executor in ('codex', 'cursor_cli'):
                outcome = report or {}
                status = (outcome.get('task') or {}).get('status') or outcome.get('result') or 'error'
                if status == 'sent':
                    status = 'completed' if outcome.get('answer') else 'submitted'
                try:
                    self.activity.finish_execution(task.task_id, task.alias, status)
                except OSError:
                    pass  # Activity is optional; the result and delivery have their own stores.

    # ------------------------------------------------------------------
    # Quarantine: preserve refused work instead of dropping it
    # ------------------------------------------------------------------

    def quarantine(self, task: QueuedTask, reason: str) -> dict:
        """Record a task that was refused before any executor call.

        The task leaves the live queue (it must not be executed), but its body,
        identity and reason are kept on disk for owner review. Nothing here
        resumes a quarantined task: recovery is a manual, separate decision.
        """
        with self._lock:
            try:
                data = json.loads(self.quarantine_path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                data = {'items': []}
            items = data['items']
            for item in items:
                if item.get('task_id') == task.task_id:
                    return item
            entry = {key: getattr(task, key) for key in _QUEUE_TASK_FIELDS}
            entry.update(reason=reason, quarantined_at=time.time())
            items.append(entry)
            write_state(self.quarantine_path, json.dumps(
                dict(version=1, items=items), ensure_ascii=False, indent=2))
        return entry

    def quarantined(self) -> list[dict]:
        """Read-only view of quarantined tasks (newest last)."""
        try:
            data = json.loads(self.quarantine_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        return list((data or {}).get('items') or [])

    def _execute_task(self, lane: AgentLane, task: QueuedTask) -> dict:
        reason = self.admission(task) if self.admission is not None else ''
        if reason:
            lane.finish(False, reason)
            # A task refused before any executor call is not executed, but it is
            # also not thrown away: it is quarantined with its reason so the
            # owner can review migrated work. Quarantine is never auto-resumed.
            payload = self._quarantine_result(task, reason)
            return dict(ok=False, result='quarantined', reason=reason, task=payload)
        # Re-check destination before any side effect.
        if (task.chat_id != lane.agent.chat_id or task.alias != lane.agent.alias
                or task.executor != lane.agent.executor or task.repo != lane.agent.repo):
            lane.finish(False, 'chat_mismatch')
            payload = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='refused', detail='chat_mismatch',
                request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'refused')
            return dict(ok=False, result='chat_mismatch', task=payload)
        if (self.global_stop.is_set() or lane.stop.is_set()
                or (task.gpt_binding and task.gpt_binding in self._stopped_bindings)):
            lane.finish(False, 'stopped')
            payload = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='stopped', detail='stopped',
                request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'stopped')
            return dict(ok=False, result='stopped', task=payload)
        rows = []
        if task.executor in LOCAL_EXECUTORS:
            try:
                probe = self.probe_executor(lane.agent) if callable(self.probe_executor) else {}
            except Exception as exc:
                probe = dict(available=False, detail=type(exc).__name__)
            availability = 'available' if probe.get('available') is True else 'unavailable'
            detail = str(probe.get('detail') or (task.executor + '_unavailable'))
        else:
            try:
                rows = list(self.list_chats()) if callable(self.list_chats) else []
            except Exception as exc:
                lane.finish(False, type(exc).__name__)
                payload = self.results.store(
                    project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                    alias=task.alias, status='unavailable', detail=type(exc).__name__,
                    request_text=task.body)
                self.contexts.note_result(task.project_id, task.task_id, 'unavailable')
                return dict(ok=False, result='unavailable', task=payload)
            availability, detail = probe_chat_availability(rows, task.chat_id)
            if availability == 'needs_open' and callable(self.open_chat):
                row = next((item for item in rows if item.get('pin') == task.chat_id
                            and item.get('selectable') is True and item.get('ws_url')), None)
                if row is None:
                    availability, detail = 'unavailable', 'panel_absent_from_dom'
                else:
                    try:
                        self.open_chat(row)
                        rows = list(self.list_chats()) if callable(self.list_chats) else rows
                        availability, detail = probe_chat_availability(rows, task.chat_id)
                    except Exception as exc:
                        availability, detail = 'unavailable', str(exc)[:160] or 'open_failed'
        if availability != 'available':
            lane.finish(False, detail)
            payload = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='unavailable', detail=detail,
                request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'unavailable')
            return dict(ok=False, result='unavailable', reason=detail, task=payload)
        if not callable(self.deliver):
            lane.finish(False, 'deliver_unconfigured')
            payload = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='error', detail='deliver_unconfigured',
                request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'error')
            return dict(ok=False, result='error', task=payload)
        try:
            # Final identity check immediately before send.
            if task.executor == 'cursor':
                availability, detail = probe_chat_availability(
                    list(self.list_chats()) if callable(self.list_chats) else rows, task.chat_id)
                if availability != 'available' or task.chat_id != lane.agent.chat_id:
                    raise RuntimeError(detail or 'chat_mismatch')
            result = self.deliver(task)
            details = result if isinstance(result, dict) else {}
            status = result if isinstance(result, str) else str(details.get('status') or 'uncertain')
            answer = str(details.get('text') or '')
            # Probe readiness (e.g. cursor_cli_ready) must never become the failure
            # reason when deliver omits detail — that hid STOP as "ready" (#432/434).
            result_detail = str(details.get('detail') or ('' if status == 'sent' else status))
        except Exception as exc:
            lane.finish(False, str(exc)[:160])
            payload = self.results.store(
                project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
                alias=task.alias, status='error', detail=str(exc),
                request_text=task.body)
            self.contexts.note_result(task.project_id, task.task_id, 'error')
            return dict(ok=False, result='error', task=payload)
        ok = status == 'sent'
        lane.finish(ok, '' if ok else status)
        intent_ns = None
        deliverable = bool(answer.strip()) and status in ('sent', 'error')
        if (deliverable and task.manual_permit is None and task.inbox_event_id is not None
                and task.gpt_binding and task.binding_epoch is not None):
            # STOP covers tasks already queued when the owner stopped returns.
            intent_ns = int(task.enqueued_at * 1_000_000_000)
        payload = self.results.store(
            project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
            alias=task.alias, status=status, detail=result_detail if not ok else '',
            request_text=task.body, delivery='sent' if ok else status, text=answer,
            model=str(details.get('model') or ''), session_id=details.get('session_id') or '',
            unconfirmed_pid=details.get('unconfirmed_pid'),
            acp_diagnostics=details.get('acp_diagnostics'),
            codex_exit_diagnostics=details.get('codex_exit_diagnostics'),
            images=details.get('images'),
            executor=task.executor,
            compactions=details.get('compactions'),
            gpt_binding=task.gpt_binding, binding_epoch=task.binding_epoch,
            return_intent_ns=intent_ns,
            return_scope='local' if task.manual_permit is not None else 'gpt' if task.gpt_binding else '')
        self.contexts.note_result(task.project_id, task.task_id, status)
        if task.manual_permit is not None:
            payload['manual'] = True
        if task.gpt_binding is not None:
            payload['gpt_binding'] = task.gpt_binding
        return dict(ok=ok, result=status, task=payload, answer=answer)

    def _quarantine_result(self, task, reason):
        entry = self.quarantine(task, reason)
        existing = self.results.get(task.project_id, task.task_id) or {}
        if existing.get('status') in _TERMINAL_TASK:
            return existing
        result = self.results.store(
            project_id=task.project_id, chat_id=task.chat_id, task_id=task.task_id,
            alias=task.alias, status=QUARANTINE_STATUS, detail=entry['reason'],
            request_text=task.body, gpt_binding=task.gpt_binding, binding_epoch=task.binding_epoch)
        self.contexts.note_result(task.project_id, task.task_id, QUARANTINE_STATUS)
        return result
