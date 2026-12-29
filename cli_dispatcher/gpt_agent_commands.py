"""Local management commands received from the confirmed GPT extension binding."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from cli_dispatcher.cursor_cli_sessions import SESSION_RE


_ACTIONS = (
    'catalog', 'sessions', 'models', 'create', 'select',
    'list_agents', 'list_projects', 'list_models', 'list_sessions',
    'create_agent', 'update_agent', 'select_agent', 'transfer_agent', 'rollback_agent',
)
_CONTROL = re.compile(r'(?ai)^bridge:\s*(' + '|'.join(_ACTIONS) + r')(?=\s|$)')
_PROJECT = re.compile(r'[A-Za-z0-9_.-]{1,128}\Z')
_ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z')
_KV = re.compile(r'(?ai)^(model|mode|session|project)=(\S+)\Z')
_LEGACY_COUNTS = {'catalog': 0, 'models': 1, 'sessions': 2, 'create': 2, 'select': 3}
CONTROL_HELP = (
    'bridge: list_agents',
    'bridge: list_projects',
    'bridge: list_models <Codex|CursorCLI|ACP>',
    'bridge: list_sessions <Codex|CursorCLI> <project-id> [page]',
    'bridge: create_agent <CursorCLI|Codex> <alias> <project-id-or-path> [model=auto] [mode=agent|ask] [session=new|<id>]',
    'bridge: update_agent <alias> [model=...] [mode=ask|agent] [session=<id>]',
    'bridge: select_agent <alias>',
    'bridge: transfer_agent <alias>',
    'bridge: rollback_agent <alias>',
    'bridge: catalog',
    'bridge: sessions <Codex|CursorCLI> <project-id> [page]',
    'bridge: models <Codex|CursorCLI>',
    'bridge: models ACP',
    'bridge: create <Codex|CursorCLI> <project-id>',
    'bridge: select <Codex|CursorCLI> <project-id> <session-id>',
)


@dataclass(frozen=True)
class AgentCommand:
    action: str
    provider: str = ''
    project: str = ''
    session: str = ''
    page: int = 1
    alias: str = ''
    model: str = ''
    mode: str = ''


def is_control(body):
    return bool(_CONTROL.match((body or '').strip().splitlines()[0] if (body or '').strip() else ''))


def parse_control(parsed):
    if not parsed or not (parsed.from_block or parsed.from_bridge):
        return None
    body = parsed.body.strip()
    match = _CONTROL.match(body)
    if not match:
        return None
    action = match[1].lower()
    args = body[match.end():].split()
    page = 1
    model = mode = session = alias = provider = project = ''
    if action in _LEGACY_COUNTS:
        if action == 'sessions' and len(args) == 3 and re.fullmatch(r'[1-9][0-9]{0,3}', args[-1]):
            page = int(args.pop())
        if parsed.target is not None or parsed.model is not None or parsed.mode is not None or parsed.session is not None:
            raise ValueError('Некорректный формат команды управления Bridge')
        if len(args) != _LEGACY_COUNTS[action] or '\n' in body:
            raise ValueError('Некорректный формат команды управления Bridge')
        provider, project, session = (args + [''] * 3)[:3]
        if provider and provider not in ('Codex', 'CursorCLI') and (action, provider) != ('models', 'ACP'):
            raise ValueError('Укажите Codex или CursorCLI. Для каталога ACP используйте bridge: models ACP')
        if project and not _PROJECT.fullmatch(project):
            raise ValueError('Неверный ID проекта Bridge')
        if session and not SESSION_RE.fullmatch(session):
            raise ValueError('Неверный ID CLI-сессии')
        return AgentCommand(action, provider, project, session.lower(), page)

    if parsed.target is not None or parsed.model is not None or parsed.mode is not None or parsed.session is not None:
        raise ValueError('Некорректный формат команды управления Bridge')
    if '\n' in body:
        raise ValueError('Некорректный формат команды управления Bridge')

    if action == 'list_agents' or action == 'list_projects':
        if args:
            raise ValueError('Некорректный формат команды управления Bridge')
        return AgentCommand(action)

    if action == 'list_models':
        if len(args) != 1:
            raise ValueError('Укажите Codex, CursorCLI или ACP')
        provider = args[0]
        if provider not in ('Codex', 'CursorCLI', 'ACP'):
            raise ValueError('Укажите Codex, CursorCLI или ACP')
        return AgentCommand(action, provider=provider)

    if action == 'list_sessions':
        if len(args) not in (2, 3):
            raise ValueError('Формат: bridge: list_sessions <Codex|CursorCLI> <project-id> [page]')
        if len(args) == 3:
            if not re.fullmatch(r'[1-9][0-9]{0,3}', args[2]):
                raise ValueError('Неверный номер страницы')
            page = int(args[2])
            args = args[:2]
        provider, project = args
        if provider not in ('Codex', 'CursorCLI'):
            raise ValueError('Укажите Codex или CursorCLI')
        if not _PROJECT.fullmatch(project):
            raise ValueError('Неверный ID проекта Bridge')
        return AgentCommand(action, provider, project, page=page)

    if action == 'select_agent':
        if len(args) != 1 or not _ALIAS.fullmatch(args[0]):
            raise ValueError('Формат: bridge: select_agent <alias>')
        return AgentCommand(action, alias=args[0])

    if action in ('transfer_agent', 'rollback_agent'):
        if len(args) != 1 or not _ALIAS.fullmatch(args[0]):
            raise ValueError(f'Формат: bridge: {action} <alias>')
        return AgentCommand(action, alias=args[0])

    if action == 'update_agent':
        if not args or not _ALIAS.fullmatch(args[0]):
            raise ValueError('Формат: bridge: update_agent <alias> [model=...] [mode=...] [session=...]')
        alias = args[0]
        model, mode, session, project = _parse_kv(args[1:])
        if not (model or mode or session or project):
            raise ValueError('Укажите хотя бы один параметр model=, mode= или session=')
        return AgentCommand(action, project=project, session=session, alias=alias, model=model, mode=mode)

    if action == 'create_agent':
        if len(args) < 3:
            raise ValueError(
                'Формат: bridge: create_agent <CursorCLI|Codex> <alias> <project> [model=] [mode=] [session=]')
        provider, alias, project = args[0], args[1], args[2]
        if provider not in ('CursorCLI', 'Codex'):
            raise ValueError('create_agent поддерживает CursorCLI и Codex. Cursor IDE недоступен без Desktop CDP')
        if not _ALIAS.fullmatch(alias):
            raise ValueError('Неверный alias исполнителя')
        model, mode, session, extra_project = _parse_kv(args[3:])
        if extra_project:
            raise ValueError('project= не используется в create_agent — укажите проект третьим аргументом')
        if mode and mode not in ('ask', 'agent'):
            raise ValueError('mode= принимает ask или agent')
        if not mode:
            mode = 'agent' if provider == 'CursorCLI' else ''
        if not model:
            model = 'auto' if provider == 'CursorCLI' else ''
        if session and session != 'new' and not SESSION_RE.fullmatch(session):
            raise ValueError('Неверный ID сессии')
        return AgentCommand(action, provider, project, session=session or ('new' if provider == 'CursorCLI' and mode == 'agent' else ''),
                            alias=alias, model=model, mode=mode)

    raise ValueError('Неизвестная команда управления Bridge')


def _parse_kv(args):
    model = mode = session = project = ''
    for item in args:
        match = _KV.fullmatch(item)
        if not match:
            raise ValueError(f'Неизвестный параметр {item}')
        key, value = match[1].lower(), match[2]
        if key == 'model':
            if model:
                raise ValueError('model= указан дважды')
            model = value
        elif key == 'mode':
            if mode:
                raise ValueError('mode= указан дважды')
            mode = value.lower()
        elif key == 'session':
            if session:
                raise ValueError('session= указан дважды')
            session = value
        else:
            if project:
                raise ValueError('project= указан дважды')
            project = value
    if mode and mode not in ('ask', 'agent'):
        raise ValueError('mode= принимает ask или agent')
    if session and session != 'new' and not SESSION_RE.fullmatch(session):
        raise ValueError('Неверный ID сессии')
    if project and not (_PROJECT.fullmatch(project) or Path(project).is_absolute()):
        raise ValueError('Неверный project=')
    return model, mode, session, project


def projects(service):
    """Expose configured Bridge workspaces and existing CLI bindings."""
    from cli_dispatcher.codex_catalog import path_key

    rows = {'Codex': {}, 'CursorCLI': {}}
    hub = service._multi_agent()
    agents = hub.registry.list()
    aliases = {agent['alias'] for agent in agents}
    registered = set()
    for agent in agents:
        if agent['executor'] != 'codex' or not Path(agent['repo']).is_dir():
            continue
        repo = Path(agent['repo']).resolve()
        registered.add(path_key(repo))
        alias = agent['alias']
        rows['Codex'][alias] = dict(title=repo.name, cwd=str(repo), target=alias, registered=True,
            selected=service._codex_auto_executor.session_view(alias, str(repo))['active'])
    cursor_store = service._cursor_cli_store()
    for key, repo in service._cursor_cli_projects().items():
        repo = repo.resolve()
        repo_key = path_key(repo)
        rows['CursorCLI'][key] = dict(title=repo.name, cwd=str(repo), target='CursorCLI',
            selected=cursor_store.session_id if cursor_store.cwd and path_key(cursor_store.cwd) == repo_key else '')
        if repo_key not in registered:
            alias = 'Codex-' + hashlib.sha256(repo_key.encode()).hexdigest()[:16]
            if alias not in aliases:
                rows['Codex'][alias] = dict(title=repo.name, cwd=str(repo), target=alias, registered=False, selected='')
                registered.add(repo_key)
    for agent in agents:
        if agent.get('cursor_acp') is True and Path(agent['repo']).is_dir():
            alias = agent['alias']
            rows['CursorCLI'][alias] = dict(title=agent['title'], cwd=agent['repo'], target=alias,
                selected=agent['acp_session_id'], cursor_acp=True)
    return rows


def _resolve_project_path(service, provider, project):
    known = projects(service).get(provider, {})
    if project in known:
        return Path(known[project]['cwd']).resolve()
    path = Path(project)
    if path.is_absolute() and path.is_dir():
        return path.resolve()
    raise ValueError('Проект недоступен. Запросите bridge: list_projects')


def _agent_rows(service):
    hub = service._multi_agent()
    activity = {row['alias']: row for row in hub.activity_snapshot()['agents']}
    snapshot = {row['alias']: row for row in hub.snapshot().get('agents', [])}
    default = hub.registry.default_alias
    rows = []
    for agent in hub.registry.list():
        alias = agent['alias']
        live = dict(snapshot.get(alias) or {}, **(activity.get(alias) or {}))
        transfer_state = hub.transfer_state(alias)
        previous = agent.get('previous_acp_session_id') or ''
        cursor_acp = bool(agent.get('cursor_acp'))
        rows.append(dict(
            id=alias,
            alias=alias,
            title=agent.get('title') or alias,
            executor=agent.get('executor'),
            project=agent.get('repo'),
            project_id=agent.get('project_id') or '',
            model=agent.get('cursor_model') or live.get('model') or '',
            mode=agent.get('cursor_mode') or '',
            session_id=agent.get('acp_session_id') or live.get('session_id') or '',
            availability=live.get('availability') or live.get('status') or 'unknown',
            busy=bool(live.get('busy')),
            selected=alias == default,
            cursor_acp=cursor_acp,
            transfer_available=bool(cursor_acp and transfer_state == 'idle'),
            transfer_state=transfer_state,
            previous_session_id=previous,
            rollback_available=bool(cursor_acp and previous and transfer_state == 'idle'),
        ))
    return rows


def _require_idle(service, alias):
    hub = service._multi_agent()
    lane = hub._lanes.get(alias)
    if service.busy if hasattr(service, 'busy') and service.busy else False:
        raise ValueError('Дождитесь завершения текущей задачи Bridge')
    if lane and (lane.busy or lane.queue):
        raise ValueError(f'Исполнитель {alias} занят — параметры менять нельзя')


def execute(service, command, guard):
    from cli_dispatcher import codex_catalog
    from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
    from cli_dispatcher.model_prefs import cursor_model_catalog

    guard()
    action = command.action
    if action in ('catalog', 'list_projects'):
        rows = projects(service)
        return {'projects': {name: [dict(id=key, **row) for key, row in entries.items()]
                             for name, entries in rows.items()},
                'commands': CONTROL_HELP}
    if action == 'list_agents':
        return {'agents': _agent_rows(service), 'default_alias': service._multi_agent().registry.default_alias,
                'commands': CONTROL_HELP}
    if action in ('models', 'list_models'):
        if command.provider == 'ACP':
            return dict(provider='ACP', **service.cursor_acp_model_catalog())
        models = codex_catalog.list_models() if command.provider == 'Codex' else cursor_model_catalog(
            service.data_dir / 'cursor_models_cache.txt', refresh=True)
        return dict(provider=command.provider, models=models)
    if action == 'select_agent':
        _require_idle_all(service)
        service.select_default_agent(command.alias)
        return dict(alias=command.alias, selected=True)
    if action == 'update_agent':
        return _update_agent(service, command, guard)
    if action in ('transfer_agent', 'rollback_agent'):
        return _transfer_agent(service, command)
    if action == 'create_agent':
        return _create_agent(service, command, guard)
    if action in ('sessions', 'list_sessions', 'create', 'select'):
        return _legacy_session_command(service, command, guard)
    raise ValueError('Неизвестная команда управления Bridge')


def _require_idle_all(service):
    hub = service._multi_agent()
    if getattr(service, 'busy', False) or any(lane.busy or lane.queue for lane in hub._lanes.values()):
        raise ValueError('Дождитесь завершения текущей задачи')


def _update_agent(service, command, guard):
    hub = service._multi_agent()
    try:
        agent = hub.registry.get(command.alias)
    except KeyError as exc:
        raise ValueError('Исполнитель не найден') from exc
    _require_idle(service, command.alias)
    guard()
    if agent.executor == 'cursor_cli':
        mode = command.mode or agent.cursor_mode or 'agent'
        model = command.model or agent.cursor_model or 'auto'
        service.set_cursor_cli_preferences(command.alias, mode, model)
        if command.session:
            if command.session == 'new':
                session_id = service.create_cursor_cli_acp_session(
                    command.alias, _guard=guard, replace=True)
            else:
                hub.bind_cursor_acp_session(command.alias, agent.chat_id, command.session)
                session_id = command.session
        else:
            session_id = hub.registry.get(command.alias).acp_session_id
        updated = hub.registry.get(command.alias)
        return dict(alias=command.alias, executor='cursor_cli', mode=updated.cursor_mode,
                    model=updated.cursor_model, session_id=session_id, project=updated.repo)
    if agent.executor == 'codex':
        if command.mode or command.model:
            raise ValueError('Для Codex меняйте сессию через bridge: list_sessions / select')
        if command.session == 'new':
            selected = service.create_codex_session(command.alias)
            session_id = selected.get('session', {}).get('active') if isinstance(selected, dict) else selected
        elif command.session:
            service.select_codex_session(command.alias, command.session)
            session_id = command.session
        else:
            raise ValueError('Для Codex укажите session=')
        return dict(alias=command.alias, executor='codex', session_id=session_id, project=agent.repo)
    raise ValueError('update_agent поддерживает CursorCLI и Codex')


def _create_agent(service, command, guard):
    path = _resolve_project_path(service, command.provider, command.project)
    hub = service._multi_agent()
    if any(row['alias'].casefold() == command.alias.casefold() for row in hub.registry.list()):
        raise ValueError('Исполнитель с таким именем уже есть')
    guard()
    if command.provider == 'CursorCLI':
        view = service.register_cursor_cli_agent(command.alias, str(path), command.model or 'auto',
                                                 command.mode or 'agent')
        session_id = ''
        if command.session == 'new' or (command.mode or 'agent') == 'agent':
            if command.session and command.session != 'new':
                agent = hub.registry.get(command.alias)
                hub.bind_cursor_acp_session(command.alias, agent.chat_id, command.session)
                session_id = command.session
            else:
                session_id = service.create_cursor_cli_acp_session(command.alias, _guard=guard)
        registered = (view or {}).get('registered') or hub.registry.get(command.alias).public()
        return dict(alias=command.alias, id=command.alias, executor='cursor_cli',
                    project=str(path), model=command.model or 'auto', mode=command.mode or 'agent',
                    session_id=session_id, registered=registered)
    view = service.register_codex_agent(command.alias, str(path), command.alias, command.alias)
    session_id = ''
    if command.session == 'new':
        selected = service.create_codex_session(command.alias)
        session_id = selected.get('session', {}).get('active') if isinstance(selected, dict) else selected
    elif command.session:
        service.select_codex_session(command.alias, command.session)
        session_id = command.session
    return dict(alias=command.alias, id=command.alias, executor='codex', project=str(path),
                session_id=session_id or '', registered=(view or {}).get('registered'))


def _transfer_agent(service, command):
    """Transfer or roll back an ACP session. Reuses the M9.09 backend."""
    hub = service._multi_agent()
    alias = command.alias
    try:
        agent = hub.registry.get(alias)
    except (KeyError, ValueError):
        return dict(action=command.action, ok=False, operation_id='', alias=alias, project_id='',
                    previous_session_id='', active_session_id='', model='', mode='',
                    confirmed=False, reason='Исполнитель не найден')
    base = dict(action=command.action, alias=alias, project_id=agent.project_id or '',
                model=agent.cursor_model or '', mode=agent.cursor_mode or '',
                active_session_id=agent.acp_session_id or '')
    if agent.executor != 'cursor_cli' or not agent.cursor_acp:
        return dict(base, ok=False, operation_id='', previous_session_id=agent.previous_acp_session_id or '',
                    confirmed=False, reason='ACP-сессия доступна только для CursorCLI')
    if command.action == 'rollback_agent':
        outcome = service.rollback_cursor_acp_session(alias)
        status = outcome.get('status')
        updated = hub.registry.get(alias)
        return dict(action=command.action, ok=status in ('rolled_back', 'already'),
                    operation_id='', alias=alias, project_id=updated.project_id or '',
                    previous_session_id=updated.previous_acp_session_id or '',
                    active_session_id=updated.acp_session_id or '',
                    model=updated.cursor_model or '', mode=updated.cursor_mode or '',
                    confirmed=status == 'rolled_back', reason=outcome.get('reason') or '')
    outcome = service.transfer_cursor_cli_acp_session(alias)
    updated = hub.registry.get(alias)
    confirmed = outcome.get('status') == 'activated' and bool(outcome.get('confirmed'))
    return dict(action=command.action, ok=confirmed, operation_id=outcome.get('operation_id') or '',
                alias=alias, project_id=outcome.get('project_id') or updated.project_id or '',
                previous_session_id=outcome.get('previous_session_id') or '',
                active_session_id=updated.acp_session_id or outcome.get('new_session_id') or '',
                model=outcome.get('model') or updated.cursor_model or '',
                mode=outcome.get('mode') or updated.cursor_mode or '',
                confirmed=confirmed, reason=outcome.get('reason') or '')


def _legacy_session_command(service, command, guard):
    project = projects(service)[command.provider].get(command.project)
    if project is None:
        raise ValueError('Проект недоступен. Запросите bridge: list_projects')
    repo = project['cwd']
    if project.get('cursor_acp') is True:
        if command.action not in ('sessions', 'list_sessions'):
            raise ValueError('ACP-сессию этого агента Bridge создаёт при первой задаче или create_agent session=new')
        session_id = project['selected']
        sessions = ([dict(id=session_id, title=project['title'], selectable=False)]
                    if session_id and command.page == 1 else [])
        return dict(provider=command.provider, project=command.project, selected=session_id,
                    sessions=sessions, next_page=None)
    if command.action in ('sessions', 'list_sessions'):
        if command.provider == 'Codex':
            known = service._codex_auto_executor.session_view(project['target'], repo)['known']
            rows = [dict(id=row['id'], title=row['title'], updated=row['updated_at'],
                         writer=row['writer'], selectable=row['writer'] == 'free')
                    for row in __import__('cli_dispatcher.codex_catalog', fromlist=['list_sessions']).list_sessions(
                        repo, known=known) if row['project_matches']]
        else:
            from cli_dispatcher.codex_catalog import path_key
            from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
            store = service._cursor_cli_store()
            rows = [dict(id=row['session_id'], title=row['title'], updated=row.get('updated_at_ms'),
                         selectable=row['selectable']) for row in store.catalog(
                             list_cli_sessions(cwd_filter=repo, limit=command.page * 25 + 1))
                    if row['cwd'] and path_key(row['cwd']) == path_key(repo)]
        rows.sort(key=lambda row: (-(row['updated'] or 0), row['id']))
        begin = (command.page - 1) * 25
        return dict(provider=command.provider, project=command.project, selected=project['selected'],
                    sessions=rows[begin:begin + 25], next_page=command.page + 1 if len(rows) > begin + 25 else None)
    selected = service._apply_gpt_session_command(command, project, guard)
    return dict(provider=command.provider, project=command.project, target=project['target'], selected=selected)


def format_result(body):
    return 'BRIDGE_AGENT_CONTROL\n' + json.dumps(body, ensure_ascii=False, indent=2)
