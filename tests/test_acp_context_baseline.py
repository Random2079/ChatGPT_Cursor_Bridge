"""Baseline measurement must use the same session the prompt runs in.

Regression for the audited defect: in Ask mode without an explicit session the
baseline was taken for an empty id while the prompt ran in the saved session,
so every such task reported ``compactions_during_task: unknown``.
"""
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub

SAVED = 'a0000000-0000-4000-8000-0000000000aa'
CREATED = 'a0000000-0000-4000-8000-0000000000bb'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'


class Store:
    """Synthetic ACP store: a session either has summaries or it does not."""

    def __init__(self, counts=None):
        self.counts = dict(counts or {})
        self.reads = []
        self.fail_from = None

    def read(self, session_id, *, include_summary=False):
        self.reads.append(session_id)
        if self.fail_from is not None and len(self.reads) >= self.fail_from:
            return dict(available=False, count=None, reliability='unavailable', reason='store_unavailable',
                        session_id=session_id, last_at=None, archive_segments=None, store_rows=None)
        if not session_id:
            return dict(available=False, count=None, reliability='unavailable', reason='invalid_session_id',
                        session_id='', last_at=None, archive_segments=None, store_rows=None)
        count = self.counts.get(session_id, 0)
        return dict(available=True, count=count, store_summaries=count, store_rows=10,
                    reliability='observed', last_at=None, archive_segments=None,
                    reason='archive_missing' if count else 'format_unverified', session_id=session_id)

    def compact(self, session_id):
        self.counts[session_id] = self.counts.get(session_id, 0) + 1


@pytest.fixture
def rig(tmp_path, monkeypatch):
    auth.reset_process_state()
    hub = MultiAgentHub(tmp_path / 'state' / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path / 'state'
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service.sandbox_root = None
    service._multi_agent = lambda: hub
    service.events = SimpleNamespace(append=lambda *args, **kwargs: None)
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': MODEL}]}
    store = Store({SAVED: 3})
    service._context_compacted_record = store.read
    folder = tmp_path / 'proj'
    folder.mkdir()
    service.projects = {}
    service.automatic_cursor_view = lambda **_: {}
    service.register_cursor_cli_agent('Agent', str(folder), MODEL, 'agent')
    hub.bind_cursor_acp_session('Agent', hub.registry.get('Agent').chat_id, SAVED)
    control = dict(prompt_mode='compact', sessions=[])

    class Client:
        session_id = None
        prompt_trace = {'update_count': 0, 'permission_count': 0}
        process_exit = {'pid': 0, 'exit_confirmed': True}
        session_setup = {'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}]},
                         'models': {'currentModelId': 'default[]'}}

        def __init__(self, *args, **kwargs):
            pass

        def resolve_model(self, model, catalog):
            return MODEL

        def start(self, **kwargs):
            pass

        def new_session(self):
            self.session_id = CREATED
            control['sessions'].append(CREATED)
            return CREATED

        def load_session(self, session_id, development=False):
            self.session_id = session_id
            control['sessions'].append(session_id)
            return self.session_setup

        def enter_mode(self, session, mode):
            pass

        def enter_agent_mode(self, session):
            pass

        def model_catalog(self, session):
            return MODEL, [], [{'id': MODEL}]

        def assign_model(self, session, model):
            return dict(requested=model, chosen=model, confirmed=model, method='session/set_config_option')

        def select_model(self, session, model):
            return model

        def prompt(self, text, **kwargs):
            if control['prompt_mode'] == 'compact':
                store.compact(self.session_id)
            elif control['prompt_mode'] == 'switch':
                self.session_id = CREATED
            elif control['prompt_mode'] == 'raise':
                raise acp_cursor.AcpError('stream broke')
            return dict(text='ok', stopReason='end_turn', bound=True, session_id=self.session_id,
                        expected_session_id=self.session_id, prompt_request_id=1,
                        completed_request_id=1)

        def partial_text(self):
            return ''

        def close(self):
            pass

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.find_agent_cmd', lambda: 'cursor-agent')
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    yield SimpleNamespace(service=service, hub=hub, store=store, control=control, folder=folder)
    auth.reset_process_state()


def task(rig, *, mode, session=None):
    hub = rig.hub
    agent = hub.registry.get('Agent')
    from cli_dispatcher.automatic_send_auth import ManualPermit
    # `agent` runs in the bound session, so the queued task carries that id.
    # `agent_new` starts a fresh session, which only the non-ACP path allows
    # for an agent that already has one.
    bound = SAVED if mode == 'agent' and session is None else session
    return SimpleNamespace(
        alias='Agent', project_id=agent.project_id, chat_id=agent.chat_id, repo=str(rig.folder),
        body='do work', cursor_acp=mode != 'agent_new', acp_session=bound, cursor_mode=mode,
        manual_permit=ManualPermit(0), gpt_binding=None, model=MODEL, budget_s=30, task_id='t1')


def test_ask_without_session_measures_the_saved_session(rig):
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask'))
    assert result['status'] == 'sent'
    assert rig.store.reads[0] == SAVED          # baseline for the real session
    assert result['compactions']['total'] == 4
    assert result['compactions']['during_task'] == 1
    assert result['compactions']['during_state'] == 'known'
    assert result['compactions']['reason'] == ''


def test_agent_with_saved_session_measures_the_same_session(rig):
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='agent'))
    assert rig.store.reads[0] == SAVED
    assert result['compactions']['during_task'] == 1


def test_explicit_session_is_used_for_the_baseline(rig):
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask', session=SAVED))
    assert rig.store.reads[0] == SAVED
    assert result['compactions']['during_task'] == 1


def test_new_session_has_no_baseline_and_never_zero(rig):
    # A brand-new session cannot be measured before it exists: the resolver says
    # so, and the metrics must report a missing baseline instead of a zero.
    service = rig.service
    from cli_dispatcher.automatic_send_auth import ManualPermit
    hub = rig.hub
    agent = hub.registry.get('Agent')
    new_task = SimpleNamespace(alias='Agent', project_id=agent.project_id, chat_id=agent.chat_id,
                               repo=str(rig.folder), body='do work', cursor_acp=True, acp_session=None,
                               cursor_mode='agent_new', manual_permit=ManualPermit(0), gpt_binding=None,
                               model=MODEL, budget_s=30, task_id='t2')
    target = service._acp_session_target(new_task)
    assert target == dict(session_id='', new_session=True, read_only=False)
    base = service._compaction_snapshot('', new_session=True)
    assert base['record'] is None and base['reason'] == 'baseline_missing'
    metrics = service._task_compactions(base, CREATED, new_session=True)
    assert metrics['total'] == 0
    assert metrics['during_task'] is None and metrics['during_state'] == 'unknown'
    assert metrics['reason'] == 'baseline_missing'


def test_transfer_rollback_session_change_is_not_subtracted(rig):
    service = rig.service
    base = service._compaction_snapshot(SAVED)
    metrics = service._task_compactions(base, CREATED)
    assert metrics['during_task'] is None
    assert metrics['reason'] == 'session_changed'


def test_no_compactions_during_task_is_a_known_zero(rig):
    rig.control['prompt_mode'] = 'none'
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask'))
    assert result['compactions']['during_task'] == 0
    assert result['compactions']['during_state'] == 'known'


def test_session_switch_during_task_is_reported_not_subtracted(rig):
    rig.control['prompt_mode'] = 'switch'
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask'))
    assert result['compactions']['during_task'] is None
    assert result['compactions']['reason'] == 'session_changed'


def test_interrupted_run_keeps_metrics_but_reports_unknown_delta(rig):
    rig.control['prompt_mode'] = 'raise'
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask'))
    assert result['status'] in ('uncertain', 'unavailable')
    assert result['compactions']['during_task'] is None


def test_usage_telemetry_records_presence_not_content(rig):
    result = rig.service._deliver_cursor_cli_task(task(rig, mode='ask'))
    usage = result['acp_diagnostics']['usage']
    assert usage['updates'] == 0 and usage['numeric'] == 0
    assert usage['baseline_session'] == SAVED
    assert usage['baseline_available'] is True
    assert 'prompt' in result['acp_diagnostics']
