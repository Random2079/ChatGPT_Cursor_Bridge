"""Project isolation: each transfer reads only its own project's sources.

Regression for M9.13.20: a named project id used to fall back to the first
registered repository, so Helpdesk received the Bridge documentation.
"""
import threading
from pathlib import Path

import pytest

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.handoff_recovery import prepare_project_handoff
from cli_dispatcher.multi_agent import MultiAgentHub

MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
SESSION = 'a0000000-0000-4000-8000-000000000077'


def make_project(root: Path, name: str, *, repo: Path | None = None, docs_dir: str = '',
                 readme: str = '', plan: str = '', status: str = '', handoff: str = '',
                 agents: str = '', plan_name: str = 'plan.md', handoff_name: str = 'DEV_HANDOFF.md'):
    project = root / name
    project.mkdir(parents=True, exist_ok=True)
    repo = repo or project
    repo.mkdir(parents=True, exist_ok=True)
    if readme:
        (repo / 'README.md').write_text(readme, encoding='utf-8')
    target = project / docs_dir if docs_dir else project
    target.mkdir(parents=True, exist_ok=True)
    for filename, text in ((plan_name, plan), (handoff_name, handoff), ('MAP.md', status),
                            ('AGENTS.md', agents)):
        if text:
            (target / filename).write_text(text, encoding='utf-8')
    return project


def git_init(path: Path):
    import subprocess
    subprocess.run(['git', 'init', '-q', str(path)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(path), 'config', 'user.email', 'a@b.c'], check=True)
    subprocess.run(['git', '-C', str(path), 'config', 'user.name', 'T'], check=True)
    (path / '.gitkeep').write_text('x', encoding='utf-8')
    subprocess.run(['git', '-C', str(path), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(path), 'commit', '-qm', 'init'], check=True)


@pytest.fixture
def service(tmp_path):
    hub = MultiAgentHub(tmp_path / 'state' / 'multi_agent')
    svc = DesktopService.__new__(DesktopService)
    svc.data_dir = tmp_path / 'state'
    svc.lock = threading.RLock()
    svc.closed = svc.is_fixture = svc.busy = svc.production = False
    svc.sandbox_root = None
    svc.projects = {}
    from cli_dispatcher.project_catalog import ProjectCatalog
    svc.catalog = ProjectCatalog(tmp_path / 'state' / 'project_catalog.json')
    svc._multi_agent_hub = hub
    return svc, hub


def register(hub, alias, repo, project_id=''):
    hub.register(alias=alias, repo=str(repo), title=alias, project_id=project_id or alias,
                 executor='cursor_cli', cursor_acp=True, chat_id=SESSION, bound_at_ms=1)


def bind(hub, alias, session_id=SESSION):
    hub.bind_cursor_acp_session(alias, SESSION, session_id)


def test_project_id_resolves_to_its_own_registered_folder(service, tmp_path):
    svc, hub = service
    alpha = make_project(tmp_path, 'Alpha')
    beta = make_project(tmp_path, 'Beta')
    register(hub, 'AlphaAgent', alpha, 'Alpha')
    register(hub, 'BetaAgent', beta, 'Beta')
    registered, _, _ = svc._context_bindings(hub)
    assert svc._context_resolve_project('Alpha', registered) == alpha.resolve()
    assert svc._context_resolve_project('Beta', registered) == beta.resolve()


def test_registration_order_does_not_change_the_result(service, tmp_path):
    svc, hub = service
    alpha = make_project(tmp_path, 'Alpha')
    beta = make_project(tmp_path, 'Beta')
    register(hub, 'BetaAgent', beta, 'Beta')
    register(hub, 'AlphaAgent', alpha, 'Alpha')
    registered, _, _ = svc._context_bindings(hub)
    assert svc._context_resolve_project('Alpha', registered) == alpha.resolve()
    assert svc._context_resolve_project('Beta', registered) == beta.resolve()


def test_several_agents_of_one_repository_resolve_to_that_repository(service, tmp_path):
    svc, hub = service
    shared = make_project(tmp_path, 'Shared')
    register(hub, 'One', shared, 'Shared')
    register(hub, 'Two', shared, 'Shared')
    registered, _, _ = svc._context_bindings(hub)
    assert svc._context_resolve_project('Shared', registered) == shared.resolve()


def test_unknown_project_is_refused(service, tmp_path):
    svc, hub = service
    register(hub, 'AlphaAgent', make_project(tmp_path, 'Alpha'), 'Alpha')
    registered, _, _ = svc._context_bindings(hub)
    with pytest.raises(ValueError):
        svc._context_resolve_project('NoSuchProject', registered)


def test_conflicting_folders_for_one_id_are_refused(service, tmp_path):
    svc, hub = service
    register(hub, 'First', make_project(tmp_path, 'First'), 'Same')
    register(hub, 'Second', make_project(tmp_path, 'Second'), 'Same')
    registered, _, _ = svc._context_bindings(hub)
    with pytest.raises(ValueError):
        svc._context_resolve_project('Same', registered)


def test_nested_git_and_external_docs_are_read_from_the_project(tmp_path):
    project = make_project(tmp_path, 'HelpdeskLike', repo=tmp_path / 'HelpdeskLike' / 'inner',
                           docs_dir='docs-local', readme='# Product\n\nУслуги поддержки.\n',
                           plan='# PLAN\n\n> Сейчас: **этап C2**\n', status='# MAP\n\nСостояние: стенд не мигрирован.\n',
                           handoff='# HANDOFF\n\n## Текущая работа — C2\n\nЯдро неактивно.\n',
                           plan_name='PLAN.md', handoff_name='HANDOFF_CURRENT.md')
    git_init(project / 'inner')
    result = prepare_project_handoff(project, inputs=dict(
        project_rows=[], lane={}, result_rows=[], inbox={}, returns={}, incomplete=False, accepted_id=None))
    text = result['handoff']
    assert 'Услуги поддержки' in text
    assert 'этап C2' in text and 'Ядро неактивно' in text
    assert 'стенд не мигрирован' in text
    assert 'helpdesklike' in text.casefold() or 'inner' in text


def test_documentation_of_another_project_never_leaks(tmp_path):
    other = make_project(tmp_path, 'Other', readme='# Other\n\nЧужой проект.\n',
                         plan='> Сейчас: **чужой этап**\n', status='# MAP\n\nчужое состояние\n',
                         handoff='# HANDOFF\n\n## Текущая работа — чужое\n\nчужой текст\n',
                         agents='- чужое ограничение\n')
    own = make_project(tmp_path, 'Own', readme='# Own\n\nСвой проект.\n')
    result = prepare_project_handoff(own, inputs=dict(
        project_rows=[], lane={}, result_rows=[], inbox={}, returns={}, incomplete=False, accepted_id=None))
    text = result['handoff']
    assert 'Свой проект' in text
    for foreign in ('Чужой проект', 'чужой этап', 'чужое состояние', 'чужое ограничение', 'чужой текст'):
        assert foreign not in text


def test_ambiguous_repositories_are_not_guessed(tmp_path):
    project = tmp_path / 'Ambiguous'
    (project / 'one').mkdir(parents=True)
    (project / 'two').mkdir(parents=True)
    git_init(project / 'one')
    git_init(project / 'two')
    (project / 'plan.md').write_text('> Сейчас: **этап**\n', encoding='utf-8')
    result = prepare_project_handoff(project, inputs=dict(
        project_rows=[], lane={}, result_rows=[], inbox={}, returns={}, incomplete=False, accepted_id=None))
    assert 'несколько репозиториев' in result['handoff']
    assert result['incomplete'] is True


def test_missing_documents_are_not_replaced_by_a_neighbour(tmp_path):
    make_project(tmp_path, 'Neighbour', readme='# Neighbour\n\nСосед.\n', plan='> Сейчас: **сосед**\n')
    lonely = make_project(tmp_path, 'Lonely', readme='# Lonely\n\nОдин.\n')
    result = prepare_project_handoff(lonely, inputs=dict(
        project_rows=[], lane={}, result_rows=[], inbox={}, returns={}, incomplete=False, accepted_id=None))
    text = result['handoff']
    assert 'Один' in text and 'Сосед' not in text and 'сосед' not in text
    assert result['incomplete'] is True
