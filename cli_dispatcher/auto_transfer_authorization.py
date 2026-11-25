"""Exact one-pair CDP / ACP grants. Never a project or CLI permission."""
import time
import json
import uuid
from pathlib import Path, PureWindowsPath


class AutoTransferAuthorization:
    def __init__(self, engine, selected):
        self.engine = engine
        self.selected = dict(selected)
        self.operation_id = engine.grant['operation_id']
        self.payload = engine.grant['payload']
        self.revoked = False
        self.leg = 'cursor'
        self.return_payload = None
        self.consumed = set()

    def require_active(self):
        if self.revoked:
            raise RuntimeError('Разрешение автопередачи отозвано')
        grant = self.engine._require()
        if grant['operation_id'] != self.operation_id or time.monotonic() >= grant['deadline']:
            raise RuntimeError('Неверная или истёкшая операция')
        if (grant['gpt_pin'], grant['cursor_pin']) != (self.selected['gpt_pin'], self.selected['cursor_pin']):
            raise RuntimeError('Изменился выбранный чат')
        if (self.engine.gpt.target.target_id, self.engine.cursor.target.target_id) != (
                self.selected['gpt_target'], self.selected['cursor_target']):
            raise RuntimeError('Изменился CDP target')

    def require_payload(self, payload):
        self.require_active()
        expected = self.payload if self.leg == 'cursor' else self.return_payload
        if not isinstance(expected, str) or payload != expected or self.leg in self.consumed:
            raise RuntimeError('Не разрешён этот текст/повтор автопередачи')

    def consume(self, payload, adapter_file):
        self.require_payload(payload)
        expected = 'cdp_cursor.py' if self.leg == 'cursor' else 'cdp_chatgpt.py'
        if adapter_file != expected:
            raise RuntimeError('Разрешение относится к другому CDP-адаптеру')
        self.consumed.add(self.leg)

    def revoke(self):
        self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)


class AcpPairAuthorization:
    """One bounded GPT→ACP→GPT grant. Not a native Cursor chat and not a CDP pair grant."""

    def __init__(self, engine, selected):
        self.engine = engine
        self.selected = dict(selected)
        self.operation_id = engine.grant['operation_id']
        self.payload = engine.grant['payload']
        self.revoked = False
        self.leg = 'cursor'
        self.return_payload = None
        self.consumed = set()

    def require_active(self):
        if getattr(self, '_scope_json', None) is not None and not getattr(self, '_bound_command', None):
            raise RuntimeError('Предварительный допуск ещё не привязан к команде; отправка запрещена')
        if self.revoked:
            raise RuntimeError('Разрешение ACP-пары отозвано')
        grant = self.engine._require()
        if grant['operation_id'] != self.operation_id or time.monotonic() >= grant['deadline']:
            raise RuntimeError('Неверная или истёкшая операция')
        if (grant['gpt_pin'], grant['cursor_pin']) != (self.selected['gpt_pin'], self.selected['cursor_pin']):
            raise RuntimeError('Изменился выбранный чат/назначение')
        if self.engine.gpt.target.target_id != self.selected['gpt_target']:
            raise RuntimeError('Изменился GPT CDP target')
        if self.selected.get('cursor_target') != 'acp-hidden':
            raise RuntimeError('ACP destination повреждён')
        if getattr(self, '_bound_command', None):
            scope = self.reserved_scope
            if (time.monotonic() >= self.deadline or self._owner.cancel.is_set()
                    or self._owner._resolved_project() != scope['project']
                    or grant.get('scope') != scope or grant.get('text') != self._bound_command['text']
                    or grant.get('source_message_id') != self._bound_command['id']):
                raise RuntimeError('Stop или закреплённая область изменилась')
            for path in scope['files']:
                _scope_file(Path(scope['project']), path)

    def require_payload(self, payload):
        self.require_active()
        if getattr(self, '_bound_command', None) and self.leg != 'cursor':
            raise RuntimeError('Предварительный допуск не разрешает отправку отчёта GPT')
        if self.engine.grant.get('diagnostic_expected') and self.leg != 'cursor':
            raise RuntimeError('Диагностический ответ сохраняется только локально')
        expected = self.payload if self.leg == 'cursor' else self.return_payload
        if not isinstance(expected, str) or payload != expected or self.leg in self.consumed:
            raise RuntimeError('Не разрешён этот текст/повтор ACP-пары')

    def consume(self, payload, adapter_file):
        self.require_payload(payload)
        expected = 'acp_pair.py' if self.leg == 'cursor' else 'cdp_chatgpt.py'
        if adapter_file != expected:
            raise RuntimeError('Разрешение относится к другому адаптеру ACP-пары')
        self.consumed.add(self.leg)

    def revoke(self):
        self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)

    def claim_cli_launch(self, payload, workspace):
        """Last host gate, called while holding the engine lock, before Popen.

        A scope declaration is not a runtime capability. The current agent -p
        adapter has no enforceable per-file/action policy; fail closed, not cwd-only.
        """
        self.require_active()
        if payload != self.payload or 'cursor' not in self.consumed:
            raise RuntimeError('CLI payload не закреплён или не израсходован')
        if getattr(self, '_cli_claimed', False):
            raise RuntimeError('Этот допуск уже использован для запуска CLI')
        if self.selected.get('project') and str(Path(workspace).resolve()) != self.selected['project']:
            raise RuntimeError('Рабочая копия CLI изменилась')
        if getattr(self, '_bound_command', None):
            raise RuntimeError('scope_enforcement_unavailable: Cursor CLI не обеспечивает разрешённые файлы/действия')
        # Also closes repeated execute() in the existing exact-preview path.
        self._cli_claimed = True

    @classmethod
    def reserve_next(cls, engine, *, gpt_pin, gpt_target, project, files, actions,
                     seconds=600, consent=False, existing_ids=(), existing_payloads=()):
        """K2.3a only: reserve scope, NEVER create engine.grant or register a submit.

        Uses the same authorization type, engine lock/store and journal guards.
        Exact-message binding/consumption belongs to K2.3b, not this contract.
        """
        if consent is not True:
            raise ValueError('Нужно явное согласие на предварительный допуск')
        if not isinstance(gpt_pin, str) or not gpt_pin or not isinstance(gpt_target, str) or not gpt_target:
            raise ValueError('Нужны точные GPT pin и target')
        if type(seconds) is not int or not 1 <= seconds <= 600:
            raise ValueError('Срок допуска: от 1 до 600 секунд')
        root = Path(project)
        if not root.is_absolute() or not root.is_dir() or root.is_symlink() or root.is_junction():
            raise ValueError('Нужна существующая точная рабочая копия')
        root = root.resolve(strict=True)
        if not isinstance(files, (list, tuple)) or not files:
            raise ValueError('Укажите конкретные разрешённые файлы')
        allowed = tuple(sorted({_scope_file(root, f) for f in files}))
        if not isinstance(actions, (list, tuple)) or not actions or any(
                not isinstance(a, str) or a not in {'read', 'create', 'edit', 'delete'} for a in actions):
            raise ValueError('Поддержаны только read/create/edit/delete; shell и произвольные действия запрещены')
        scope = dict(gpt_pin=gpt_pin, gpt_target=gpt_target, executor='cursor-cli-auto',
                     project=str(root), files=list(allowed), actions=sorted(set(actions)), max_tasks=1,
                     seconds=seconds, excluded_ids=sorted(set(existing_ids)),
                     excluded_payloads=sorted(set(existing_payloads)))
        with engine.lock:
            if engine.grant or engine.preview or engine.data.get('state') not in ('idle', 'complete', 'stopped'):
                raise ValueError('Сначала завершите текущую подготовку/операцию')
            if engine.journal.find_blocking_operation():
                raise ValueError('Journal pending/uncertain блокирует допуск')
            obj = cls.__new__(cls)
            obj.engine, obj.operation_id = engine, uuid.uuid4().hex
            obj.revoked, obj.consumed, obj.payload = False, set(), None
            obj.leg, obj.return_payload = 'cursor', None
            obj._scope_json = json.dumps(scope, sort_keys=True, ensure_ascii=False)
            obj.deadline = time.monotonic() + seconds
            obj.selected = dict(gpt_pin=gpt_pin, gpt_target=gpt_target, project=str(root),
                                cursor_pin='acp:bridge', cursor_target='acp-hidden')
            record = dict(event='preauthorization_issued', operation_id=obj.operation_id,
                          scope=scope, at=time.time(), expires_at=time.time()+seconds)
            if any(e.get('operation_id') == obj.operation_id for e in engine.data.get('history', [])):
                raise ValueError('Повтор идентификатора допуска запрещён')
            old = engine.data
            engine.data = dict(old, history=list(old.get('history', [])) + [record])
            try:
                engine._save()
            except Exception:
                engine.data = old
                raise
            return obj

    @property
    def reserved_scope(self):
        return json.loads(self._scope_json)

    def require_reserved_scope(self, *, gpt_pin, gpt_target, project, executor='cursor-cli-auto',
                               files=None, actions=None):
        """Non-consuming validation; never expands the owner's immutable scope."""
        with self.engine.lock:
            if self.revoked or time.monotonic() >= self.deadline:
                self.revoke()
                raise ValueError('Предварительный допуск отозван или истёк')
            scope = self.reserved_scope
            if (gpt_pin != scope['gpt_pin'] or gpt_target != scope['gpt_target']
                    or str(Path(project).resolve()) != scope['project'] or executor != scope['executor']):
                self.revoke()
                raise ValueError('Чат, исполнитель или рабочая копия изменились; допуск отозван')
            root = Path(scope['project'])
            if not root.is_dir() or root.is_symlink() or root.is_junction():
                self.revoke()
                raise ValueError('Рабочая копия недоступна или перенаправлена')
            try:
                actual_files = sorted(_scope_file(root, f) for f in files) if files is not None else scope['files']
                actual_actions = sorted(set(actions)) if actions is not None else scope['actions']
                for f in scope['files']:
                    _scope_file(root, f)
            except (ValueError,TypeError,OSError):
                self.revoke()
                raise ValueError('Область допуска стала недоступна/неоднозначна; допуск отозван') from None
            if actual_files != scope['files'] or actual_actions != scope['actions']:
                self.revoke()
                raise ValueError('Область допуска изменилась; нужен новый допуск')
            events = [e for e in self.engine.data.get('history', []) if e.get('operation_id') == self.operation_id]
            if len(events) != 1 or events[0].get('event') != 'preauthorization_issued' or events[0].get('scope') != scope:
                self.revoke()
                raise ValueError('Допуск уже использован, отменён или его запись изменилась')
            if self.engine.grant or self.engine.data.get('state') not in ('idle', 'complete', 'stopped'):
                raise ValueError('Текущая операция блокирует предварительный допуск')
            if self.engine.journal.find_blocking_operation():
                raise ValueError('Journal pending/uncertain блокирует допуск')
            return scope

    def match_scoped_command(self, message, *, gpt_pin, gpt_target, project,
                             executor='cursor-cli-auto', files=None, actions=None):
        """Validate a CLOSED declarative file request, not arbitrary model prose.

        A match is scope evidence only, NOT a live/execution grant. CLI enforcement
        and binding to exactly one new native turn remain unimplemented K2.3b.
        """
        from cli_dispatcher.auto_transfer import addressed_command, sha
        scope = self.require_reserved_scope(gpt_pin=gpt_pin, gpt_target=gpt_target,
            project=project, executor=executor, files=files, actions=actions)
        if (not isinstance(message, dict) or not isinstance(message.get('id'), str) or not message['id']
                or message.get('pin') != scope['gpt_pin'] or message.get('role') != 'assistant'
                or message.get('complete') is not True or message.get('non_text')):
            raise ValueError('Нужно завершённое текстовое сообщение GPT с точным pin и native ID')
        if message['id'] in self.engine.data.get('seen', []) + scope['excluded_ids']:
            raise ValueError('Старое/уже прочитанное сообщение не является будущей задачей')
        body = addressed_command(message.get('text', ''))
        if body is None:
            raise ValueError('Нет явного задания @Cursor')
        if sha(body) in self.engine.data.get('used_payloads', []) + self.engine.data.get('baseline_ignored_payloads', []) + scope['excluded_payloads']:
            raise ValueError('Старый или использованный payload запрещён')
        try:
            command = json.loads(body, object_pairs_hook=_unique_scope_keys)
        except (ValueError, TypeError):
            raise ValueError('Свободный текст/неоднозначный JSON нельзя надёжно сверить с областью допуска') from None
        if (not isinstance(command, dict) or set(command) != {'version', 'operations'}
                or type(command['version']) is not int or command['version'] != 1
                or not isinstance(command['operations'], list) or not command['operations']):
            raise ValueError('Нужен закрытый контракт version=1 и operations; расширение моделью запрещено')
        paths = set()
        for op in command['operations']:
            if not isinstance(op, dict) or op.get('action') not in scope['actions']:
                raise ValueError('Действие не разрешено владельцем')
            keys = {'action', 'path', 'content'} if op['action'] in ('create', 'edit') else {'action', 'path'}
            if set(op) != keys or ('content' in op and not isinstance(op['content'], str)):
                raise ValueError('Неизвестные инструкции или неполная операция; выполнение запрещено')
            path = _scope_file(Path(scope['project']), op['path'])
            if path not in scope['files'] or path in paths:
                raise ValueError('Файл вне допуска или неоднозначные повторные операции')
            paths.add(path)
            exists = (Path(scope['project']) / path).is_file()
            if (op['action'] == 'create' and exists) or (op['action'] != 'create' and not exists):
                raise ValueError('Состояние файла не соответствует заявленному действию')
        return dict(scope_matches=True, can_execute=False, operation_id=self.operation_id,
                    source_message_id=message['id'], payload_sha256=sha(body), max_tasks=1,
                    reason='К2.3а: соответствие декларативной области проверено; привязка/расход и запуск — К2.3б')


def _unique_scope_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('Повтор JSON key')
        out[key] = value
    return out


def _scope_file(root, value):
    """Explicit relative files only; no directory wildcard or Windows aliases."""
    if not isinstance(value, str) or not value or PureWindowsPath(value).drive:
        raise ValueError('Нужен явный относительный путь файла')
    rel = value.replace('\\', '/')
    parts = rel.split('/')
    if any(p in ('', '.', '..') or p.endswith((' ', '.')) or any(c in p for c in '<>:"|?*')
           or any(ord(c) < 32 for c in p) for p in parts):
        raise ValueError('Расширенный/неоднозначный путь файла запрещён')
    for part in parts:
        if PureWindowsPath(part).is_reserved():
            raise ValueError('Служебное имя Windows запрещено')
    node = root
    for part in parts:
        node = node / part
        if node.is_symlink() or node.is_junction():
            raise ValueError('Ссылки и junction вне разрешённой области запрещены')
    if not node.resolve().is_relative_to(root.resolve()) or node.is_dir():
        raise ValueError('Область должна указывать на файл внутри копии')
    return rel
