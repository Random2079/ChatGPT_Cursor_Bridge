"""M9.13.16: closed historical results of other executors must not block a transfer.

Reproduced on real Production data: five executors share one working folder, and
fourteen historical Codex results have no ``session_id``. Their owners are
therefore ambiguous, so ``read_result_rows`` returned ``complete=False`` and
``multi_agent_handoff`` refused the transfer, even though every one of those
records is closed and its inbox event is already archived.

The fix keeps the protection for everything that is not proven closed:
active work, unconfirmed completion, records of the current project, records
without a verifiable archive link, and unavailable mandatory sources.
"""
import json
import sqlite3
from contextlib import nullcontext
from pathlib import Path
from threading import RLock
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import AgentRegistry, AgentResultStore, MultiAgentHub
from experiments.chrome_handoff.native_store import NativeStore

PIN = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
BINDING = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb01'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
CONTROL_TASK = '22222222-2222-4222-8222-222222222201'
CONTROL_TEXT = ('СЕВЕРНЫЙ_МАЯК_8472\n'
                'интерфейс оформляется в цвете индиго\n'
                'проверка датчика №37')
CHAT_BRIDGE_CURSOR = '33333333-3333-4333-8333-333333333301'
CHAT_TRANSFER = '33333333-3333-4333-8333-333333333302'
SESSION_ACP = '44444444-4444-4444-8444-444444444401'
SESSION_CODEX = '44444444-4444-4444-8444-444444444402'
CREATED = 'a0000000-0000-4000-8000-0000000000d1'

# The fourteen records found in Production: 6 stopped, 6 error, 1 abandoned, 1 uncertain.
HISTORICAL = (
    [('stopped', i) for i in range(6)] + [('error', i) for i in range(6)]
    + [('abandoned', 0), ('uncertain', 0)]
)
# The archived inbox state recorded for each of them.
ARCHIVED_STATE = {'stopped': 'stopped', 'error': 'error', 'abandoned': 'abandoned',
                  'uncertain': 'abandoned'}


def historical_task(status, index):
    return f'9{abs(hash((status, index))) % 10**7:07d}-0000-4000-8000-{index:012d}'[:36]


def make_shared_project(tmp_path):
    """Five executors on one working folder, like Production."""
    shared = tmp_path / 'ChatGPT_Cursor_Bridge'
    shared.mkdir()
    docs = {
        'README.md': '# Bridge\n\nПеренос контекста между ACP-сессиями без потери работы.\n\n'
                     '## Что умеет\n\n| Возможность | Описание |\n|---|---|\n'
                     '| Передача команды | Завершённый ответ GPT становится заданием |\n',
        'plan.md': '> Сейчас: **M9.13.16**\n> Ближайший результат: **передача контекста**\n',
        'MAP.md': '## M9.13.16\n\nСостояние проверки зафиксировано.\n',
        'DEV_HANDOFF.md': '| HEAD local | `bbbbbbb` |\n',
        'ARCHITECTURE.md': 'Bridge — транспорт и диспетчер. handoff_recovery готовит перенос.\n',
        'AGENTS.md': '- Не перезапускай Production.\n- Без commit и push.\n'
                     '- Не отправляй реальные сообщения.\n',
    }
    for name, text in docs.items():
        (shared / name).write_text(text, encoding='utf-8')
    import subprocess
    run = lambda *args: subprocess.run(['git', *args], cwd=shared, check=True,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run('init', '-b', 'main')
    run('config', 'user.email', 'fixture@example.invalid')
    run('config', 'user.name', 'Fixture')
    run('add', '.')
    run('commit', '-m', 'fixture baseline')
    return shared


def make_inbox(ext, tmp_path):
    ext.mkdir(parents=True, exist_ok=True)
    inbox = ext / 'inbox.sqlite3'
    store = NativeStore(inbox, PIN)
    store  # creating the schema is the only side effect, on the fixture copy
    (ext / 'config.json').write_text(json.dumps(
        {'binding_id': BINDING, 'pin': PIN, 'inbox': str(inbox), 'binding_epoch': 3}),
        encoding='utf-8')
    return inbox


def archive_event(inbox, task_id, state, *, project_id='Bridge', target='Codex', chat_id=''):
    """A closed inbox record: exactly what Production stores after archiving."""
    with sqlite3.connect(inbox) as db:
        db.execute('INSERT OR REPLACE INTO events_archive VALUES (?,?,?,?,?,?,?,?)',
                   (None, PIN, f'rid-{task_id}', 'f' * 64, '{}', state,
                    json.dumps({'route_task_id': task_id, 'project_id': project_id,
                                'target': target, 'chat_id': chat_id}), 1))
        db.commit()


@pytest.fixture
def shared_setup(tmp_path):
    """Real registry, real result store, real inbox schema, five executors, one folder."""
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    state = tmp_path / 'state'
    state.mkdir()
    ext = tmp_path / 'ext'
    inbox = make_inbox(ext, tmp_path)
    returns = state / 'gpt_return'
    returns.mkdir()
    (returns / 'queue.json').write_text(json.dumps(
        {'version': 1, 'items': [], 'expects': [], 'sent_digests': []}), encoding='utf-8')
    project = make_shared_project(tmp_path)
    root = state / 'multi_agent'
    root.mkdir()
    registry = AgentRegistry(root / 'agents.json')
    registry.upsert(alias='BridgeCursor', repo=str(project), executor='cursor_cli',
                    chat_id=CHAT_BRIDGE_CURSOR, bound_at_ms=1, cursor_acp=True,
                    project_id='BridgeCursor')
    registry.bind_acp_session('BridgeCursor', CHAT_BRIDGE_CURSOR,
                              '44444444-4444-4444-8444-444444444403')
    registry.upsert(alias='BridgeDocs', repo=str(project), executor='cursor_cli',
                    chat_id='33333333-3333-4333-8333-333333333303', bound_at_ms=1,
                    cursor_acp=True, project_id='BridgeDocs')
    # No chat_id: the Codex owner stays ambiguous, exactly like Production.
    registry.upsert(alias='Codex', repo=str(project), executor='codex', project_id='Bridge')
    results = AgentResultStore(root / 'results')
    service = DesktopService(state, [project], lambda *a, **k: None, 'python -c pass',
                             is_fixture=True, extension_config_dir=ext)
    hub = MultiAgentHub(root)
    service._multi_agent_hub = hub
    service._codex_auto_executor = SimpleNamespace(
        session_view=lambda *_: dict(active=SESSION_CODEX, known=[SESSION_CODEX]))
    # Registered through the service, the same path Production and the UI use.
    service.register_cursor_cli_agent('M9TransferTest', str(project), MODEL, 'ask')
    chat_id = hub.registry.get('M9TransferTest').chat_id
    hub.bind_cursor_acp_session('M9TransferTest', chat_id, SESSION_ACP)
    yield SimpleNamespace(service=service, registry=registry, hub=hub, results=results,
                          project=project, state=state, ext=ext, inbox=inbox, chat_id=chat_id)
    auth.reset_process_state()
    gpt_return_return_reset = getattr(gpt_return_auth, 'reset_process_state', None)
    if gpt_return_return_reset:
        gpt_return_return_reset()
    service.instance.close()


def seed_own_work(env, count=17):
    """The current project's own attributed results."""
    for index in range(count):
        env.results.store(project_id='M9TransferTest', chat_id=env.chat_id,
                          task_id=f'own-{index:03d}', alias='M9TransferTest',
                          status='answered', text=f'own result {index}', session_id=SESSION_ACP)
    env.results.store(project_id='M9TransferTest', chat_id=env.chat_id,
                      task_id=CONTROL_TASK, alias='M9TransferTest', status='answered',
                      text=CONTROL_TEXT, session_id=SESSION_ACP)


def seed_historical(env, *, archive=True, statuses=HISTORICAL, project_id='Bridge'):
    """Closed results of another executor that have no session_id at all."""
    for status, index in statuses:
        task_id = historical_task(status, index)
        env.results.store(project_id=project_id, chat_id='', task_id=task_id,
                          alias='Codex', status=status, text=f'foreign {status} {index}')
        if archive:
            archive_event(env.inbox, task_id, ARCHIVED_STATE[status], project_id=project_id)


def handoff(env, project_id='M9TransferTest'):
    return env.service.multi_agent_handoff(project_id)


def test_closed_historical_results_of_another_executor_do_not_block_the_transfer(shared_setup):
    """The Production failure: 14 closed Codex records without session_id blocked everything."""
    env = shared_setup
    seed_own_work(env)
    seed_historical(env)

    summary = handoff(env)

    assert summary['incomplete'] is False, summary.get('diagnostics')
    assert summary['diagnostics']['incomplete_reasons'] == []
    warning = summary['diagnostics']['warnings']
    assert warning and sum(item['count'] for item in warning) == len(HISTORICAL)
    assert all(item['code'] == 'closed_historical_unattributed' for item in warning
               if not item.get('risk'))
    assert CONTROL_TASK in summary['unfinished_ids'] or summary['handoff']


def test_control_result_reaches_the_context_without_manual_injection(shared_setup):
    env = shared_setup
    seed_own_work(env)
    seed_historical(env)

    summary = handoff(env)

    assert summary['incomplete'] is False
    # The generator reads the real record; nothing is injected by hand.
    assert CONTROL_TASK in summary['unfinished_ids'] or 'результат сохранён' in summary['handoff']
    assert 'СЕВЕРНЫЙ_МАЯК' not in json.dumps(summary), 'raw result text must not enter the summary'


def test_unproven_historical_result_still_blocks(shared_setup):
    """No archive link means no proof: the protection must stay on."""
    env = shared_setup
    seed_own_work(env)
    seed_historical(env, archive=False)

    summary = handoff(env)

    assert summary['incomplete'] is True
    codes = {item['code'] for item in summary['diagnostics']['incomplete_reasons']}
    assert 'unproven_ambiguous_results' in codes
    reason = next(item for item in summary['diagnostics']['incomplete_reasons']
                  if item['code'] == 'unproven_ambiguous_results')
    assert reason['count'] == len(HISTORICAL)


def test_archive_link_must_agree_on_the_owner(shared_setup):
    """A record archived for another project or alias is not proof for this one."""
    env = shared_setup
    seed_own_work(env)
    for status, index in HISTORICAL:
        task_id = historical_task(status, index)
        env.results.store(project_id='Bridge', chat_id='', task_id=task_id, alias='Codex',
                          status=status, text='foreign')
        archive_event(env.inbox, task_id, ARCHIVED_STATE[status], project_id='Elsewhere')

    summary = handoff(env)

    assert summary['incomplete'] is True
    codes = {item['code'] for item in summary['diagnostics']['incomplete_reasons']}
    assert 'unproven_ambiguous_results' in codes


def test_uncertain_and_abandoned_closures_are_reported_as_risk(shared_setup):
    """Manual closure without replay never proves the absence of side effects."""
    env = shared_setup
    seed_own_work(env)
    seed_historical(env, statuses=[('uncertain', 0), ('abandoned', 1)])

    summary = handoff(env)

    assert summary['incomplete'] is False, 'a proven closure must not block'
    risk = [item for item in summary['diagnostics']['warnings'] if item.get('risk')]
    assert risk, summary['diagnostics']['warnings']
    assert all(item['code'] == 'closed_historical_risk' for item in risk)
    assert sum(item['count'] for item in risk) == 2
    # The risk is stated, never replayed.
    assert 'повтор' in json.dumps(risk, ensure_ascii=False).lower()


def test_current_project_records_are_never_dismissed(tmp_path):
    """Work of the project being transferred stays blocking, even when archived."""
    from cli_dispatcher.context_lifecycle import read_archive_closures, read_result_rows

    root = tmp_path / 'results' / 'Bridge'
    root.mkdir(parents=True)
    inbox = make_inbox(tmp_path / 'ext', tmp_path)
    (root / 'own-task.json').write_text(json.dumps(
        dict(project_id='Bridge', chat_id='', task_id='own-task', alias='Codex', status='error')),
        encoding='utf-8')
    archive_event(inbox, 'own-task', 'error')

    closures, _ = read_archive_closures(inbox)
    report = {}
    # Transferring the very project that owns the ambiguous executor: nothing is dismissed.
    _, complete = read_result_rows(tmp_path / 'results', set(), set(), {'Bridge'},
                                   {('Bridge', 'Codex', '')}, closures=closures,
                                   current_project='Bridge', current_aliases={'Codex'}, report=report)

    assert complete is False
    assert report['unproven_ambiguous'] == ['own-task']
    assert report['closed_historical'] == []


def test_running_and_unconfirmed_records_are_never_dismissed(tmp_path):
    """Active work and unconfirmed completion are blockers even with a closed archive record."""
    from cli_dispatcher.context_lifecycle import read_archive_closures, read_result_rows

    root = tmp_path / 'results' / 'Bridge'
    root.mkdir(parents=True)
    inbox = make_inbox(tmp_path / 'ext', tmp_path)
    rows = {
        'running-task': dict(status='running'),
        'unconfirmed-task': dict(status='stopped', unconfirmed_pid=4242),
        'closed-task': dict(status='stopped'),
    }
    for task_id, extra in rows.items():
        payload = dict(project_id='Bridge', chat_id='', task_id=task_id, alias='Codex', text='foreign')
        payload.update(extra)
        (root / f'{task_id}.json').write_text(json.dumps(payload), encoding='utf-8')
        archive_event(inbox, task_id, 'stopped')

    closures, archive_ok = read_archive_closures(inbox)
    assert archive_ok is True and len(closures) == 3
    report = {}
    found, complete = read_result_rows(tmp_path / 'results', set(), set(), {'Bridge'},
                                      {('Bridge', 'Codex', '')}, closures=closures,
                                      current_project='M9TransferTest',
                                      current_aliases={'M9TransferTest'}, report=report)

    assert complete is False
    assert sorted(report['unproven_ambiguous']) == ['running-task', 'unconfirmed-task']
    assert [row['task_id'] for row in report['closed_historical']] == ['closed-task']
    assert found == []


def test_archive_closure_must_match_project_alias_and_chat(tmp_path):
    """A closure recorded for a different owner is not proof for this record."""
    from cli_dispatcher.context_lifecycle import read_archive_closures, read_result_rows

    root = tmp_path / 'results' / 'Bridge'
    root.mkdir(parents=True)
    inbox = make_inbox(tmp_path / 'ext', tmp_path)
    (root / 'task.json').write_text(json.dumps(
        dict(project_id='Bridge', chat_id='', task_id='task', alias='Codex', status='stopped')),
        encoding='utf-8')
    archive_event(inbox, 'task', 'stopped', project_id='Another')

    closures, _ = read_archive_closures(inbox)
    report = {}
    _, complete = read_result_rows(tmp_path / 'results', set(), set(), {'Bridge'},
                                   {('Bridge', 'Codex', '')}, closures=closures,
                                   current_project='M9TransferTest', report=report)

    assert complete is False
    assert report['unproven_ambiguous'] == ['task']
    assert report['closed_historical'] == []


def test_foreign_result_content_never_enters_the_context(shared_setup):
    env = shared_setup
    seed_own_work(env)
    for status, index in HISTORICAL:
        task_id = historical_task(status, index)
        env.results.store(project_id='Bridge', chat_id='', task_id=task_id, alias='Codex',
                          status=status, text=f'FOREIGN-SECRET-{index}')
        archive_event(env.inbox, task_id, ARCHIVED_STATE[status])

    summary = handoff(env)

    assert summary['incomplete'] is False
    assert 'FOREIGN-SECRET' not in json.dumps(summary, ensure_ascii=False)


def test_archive_reader_is_read_only_and_reports_unavailable_source(tmp_path):
    from cli_dispatcher.context_lifecycle import read_archive_closures

    inbox = make_inbox(tmp_path / 'ext', tmp_path)
    archive_event(inbox, 'task-a', 'stopped')
    before = inbox.read_bytes()
    closures, complete = read_archive_closures(inbox)
    assert complete is True
    assert ('task-a', 'Bridge', 'Codex', '') in closures
    assert before == inbox.read_bytes()

    missing, missing_complete = read_archive_closures(tmp_path / 'nope.sqlite3')
    assert missing == set() and missing_complete is False


def test_inbox_without_an_archive_table_is_not_unavailable(tmp_path):
    """An inbox that never archived anything is a verified fact, not a missing source."""
    from cli_dispatcher.context_lifecycle import read_archive_closures

    db = tmp_path / 'inbox.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE events (state TEXT, result TEXT)')
        conn.commit()
    closures, complete = read_archive_closures(db)
    assert closures == set() and complete is True

    broken = tmp_path / 'broken.sqlite3'
    broken.write_bytes(b'not a database')
    closures, complete = read_archive_closures(broken)
    assert closures == set() and complete is False


def test_transfer_succeeds_end_to_end_on_the_shared_folder(shared_setup, monkeypatch):
    """Isolated end-to-end check with a fake ACP process, same data shape as Production."""
    env = shared_setup
    seed_own_work(env)
    seed_historical(env)
    service = env.service
    hub = env.hub
    calls = []

    class Client:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}]},
                         'models': {'currentModelId': 'default[]'}}

        def __init__(self, *a, **k):
            calls.append('init')

        def resolve_model(self, model, catalog):
            return MODEL

        def start(self, **k):
            calls.append('start')

        def new_session(self):
            self.session_id = CREATED
            calls.append('new')
            return CREATED

        def enter_mode(self, session, mode):
            calls.append(('mode', mode))

        def assign_model(self, session, model):
            calls.append(('assign', model))
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            calls.append(('prompt', text))
            token = text.rsplit('без пояснений: ', 1)[-1].strip()
            return dict(text=token, stopReason='end_turn')

        def close(self):
            calls.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(env.state / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    service._note_gpt_return_expects = lambda reports, **kw: None

    outcome = service.transfer_cursor_cli_acp_session('M9TransferTest', SESSION_ACP)

    assert outcome['status'] == 'activated', outcome
    assert outcome['confirmed'] is True
    prompt = next(item[1] for item in calls if item[0] == 'prompt')
    assert CONTROL_TEXT.splitlines()[0] in prompt
    assert CONTROL_TEXT.splitlines()[1].split()[-1] in prompt
    assert CONTROL_TEXT.splitlines()[2] in prompt
    assert 'FOREIGN' not in prompt
    assert 'справочно' in prompt.lower()
    assert 'не продолжай' in prompt.lower()
    assert hub.registry.get('M9TransferTest').acp_session_id == CREATED
