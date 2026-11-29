"""Local management commands received from the confirmed GPT extension binding."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from cli_dispatcher.cursor_cli_sessions import SESSION_RE


_CONTROL = re.compile(r'(?ai)^bridge:\s*(catalog|sessions|models|create|select)(?=\s|$)')
_PROJECT = re.compile(r'[A-Za-z0-9_.-]{1,128}\Z')
_COUNTS = {'catalog': 0, 'models': 1, 'sessions': 2, 'create': 2, 'select': 3}
CONTROL_HELP = (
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


def is_control(body):
    return bool(_CONTROL.match(body.strip()))


def parse_control(parsed):
    if not parsed.from_block:
        return None
    body = parsed.body.strip()
    match = _CONTROL.match(body)
    if not match:
        return None
    action = match[1].lower()
    args = body[match.end():].split()
    page = 1
    if action == 'sessions' and len(args) == 3 and re.fullmatch(r'[1-9][0-9]{0,3}', args[-1]):
        page = int(args.pop())
    if parsed.target is not None or parsed.model is not None or len(args) != _COUNTS[action] or '\n' in body:
        raise ValueError('Некорректный формат команды управления Bridge')
    provider, project, session = (args + [''] * 3)[:3]
    if provider and provider not in ('Codex', 'CursorCLI') and (action, provider) != ('models', 'ACP'):
        raise ValueError('Укажите Codex или CursorCLI. Для каталога ACP используйте bridge: models ACP')
    if project and not _PROJECT.fullmatch(project):
        raise ValueError('Неверный ID проекта Bridge')
    if session and not SESSION_RE.fullmatch(session):
        raise ValueError('Неверный ID CLI-сессии')
    return AgentCommand(action, provider, project, session.lower(), page)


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
    return rows


def execute(service, command, guard):
    from cli_dispatcher import codex_catalog
    from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
    from cli_dispatcher.model_prefs import cursor_model_catalog

    guard()
    if command.action == 'catalog':
        rows = projects(service)
        return {'projects': {name: [dict(id=key, **row) for key, row in entries.items()]
                             for name, entries in rows.items()},
                'commands': CONTROL_HELP}
    if command.action == 'models':
        if command.provider == 'ACP':
            return dict(provider='ACP', **service.cursor_acp_model_catalog())
        models = codex_catalog.list_models() if command.provider == 'Codex' else cursor_model_catalog(
            service.data_dir / 'cursor_models_cache.txt', refresh=True)
        return dict(provider=command.provider, models=models)
    project = projects(service)[command.provider].get(command.project)
    if project is None:
        raise ValueError('Проект недоступен. Запросите bridge: catalog')
    repo = project['cwd']
    if command.action == 'sessions':
        if command.provider == 'Codex':
            known = service._codex_auto_executor.session_view(project['target'], repo)['known']
            rows = [dict(id=row['id'], title=row['title'], updated=row['updated_at'],
                         writer=row['writer'], selectable=row['writer']=='free')
                    for row in codex_catalog.list_sessions(repo, known=known) if row['project_matches']]
        else:
            from cli_dispatcher.codex_catalog import path_key
            store = service._cursor_cli_store()
            rows = [dict(id=row['session_id'], title=row['title'], updated=row.get('updated_at_ms'),
                         selectable=row['selectable']) for row in store.catalog(
                             list_cli_sessions(cwd_filter=repo, limit=command.page*25+1))
                    if row['cwd'] and path_key(row['cwd']) == path_key(repo)]
        rows.sort(key=lambda row: (-(row['updated'] or 0), row['id']))
        begin = (command.page-1)*25
        return dict(provider=command.provider, project=command.project, selected=project['selected'],
                    sessions=rows[begin:begin+25], next_page=command.page+1 if len(rows)>begin+25 else None)
    selected = service._apply_gpt_session_command(command, project, guard)
    return dict(provider=command.provider, project=command.project, target=project['target'], selected=selected)


def format_result(body):
    return 'BRIDGE_AGENT_CONTROL\n' + json.dumps(body, ensure_ascii=False, indent=2)
