import json
import threading
import subprocess
from pathlib import Path

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher.automatic_cursor import AutomaticCursor, cursor_chat_rows
from cli_dispatcher.automatic_send_auth import arm_once, arm_on, reset_process_state, status
from cli_dispatcher.desktop_service import DesktopApi, DesktopService
@pytest.fixture(autouse=True)
def _automatic_send_starts_disarmed():
    reset_process_state()
    yield
    reset_process_state()


def chat(target='wb', pin='cur-a', ws='ws://cursor', title='First'):
    return dict(
        key='cursor-chat:' + target + ':' + pin, pin=pin, target_id=target, title=title,
        available=True, status='Открыт', ws_url=ws,
    )


def test_prompt_owner_in_cursor_panel():
    from bridge.adapters.cdp_cursor import _INSERT_JS_TMPL, _CLICK_SEND_JS
    from cli_dispatcher.auto_transfer_chats import CURSOR_LIST_JS

    scoped = lambda js: js.replace('const cursorPromptPin = null;', 'const cursorPromptPin = "wanted";')
    scripts = dict(roster=CURSOR_LIST_JS, insert=scoped(_INSERT_JS_TMPL.format(text='"fixture"')),
                   click=scoped(_CLICK_SEND_JS).replace('const expected = null;', 'const expected = "fixture";'))
    harness = r"""
    const {JSDOM}=require('jsdom'), assert=require('node:assert/strict');
    const js=JSON.parse(require('fs').readFileSync(0,'utf8'));
    for (const [ids,draft,reason] of [
      [['wanted'],'','ok'], [['other'],'','panel_not_found'],
      [['empty-state-draft'],'','panel_not_found'], [['wanted','wanted'],'','panel_ambiguous'],
      [['other','wanted'],'','ok'], [['wanted'],'private draft','composer_draft']
    ]) {
      const dom=new JSDOM('<div data-sidebar-file-drop-agent-id="wanted">Bridge test</div>'+
        ids.map(id=>'<div class="agent-panel"><div aria-label="Prompt" contenteditable="true" data-sidebar-file-drop-editor-agent-id="'+id+'">'+draft+'</div></div>').join(''),
        {runScripts:'outside-only'});
      const w=dom.window, proto=w.HTMLElement.prototype;
      proto.getClientRects=()=>[{}];
      Object.defineProperty(proto,'offsetWidth',{get:()=>10});
      Object.defineProperty(proto,'isContentEditable',{get(){return this.getAttribute('contenteditable')==='true'}});
      w.document.execCommand=()=>false;
      const roster=w.eval(js.roster);
      assert.equal(roster.active.filter(id=>id==='wanted').length,ids.filter(id=>id==='wanted').length);
      const editors=[...w.document.querySelectorAll('[aria-label="Prompt"]')];
      const result=w.eval(js.insert);
      assert.equal(result.ok?'ok':result.reason,reason);
      for (const e of editors) assert.equal(e.textContent,
        reason==='ok' && e.getAttribute('data-sidebar-file-drop-editor-agent-id')==='wanted'?'fixture':draft);
      if(reason==='ok'){
        editors.forEach(e=>e.setAttribute('data-sidebar-file-drop-editor-agent-id','other'));
        assert.equal(w.eval(js.click).clicked,false);
      }
      dom.window.close();
    }
    """
    subprocess.run(['node', '-e', harness], input=json.dumps(scripts), text=True, check=True,
                   cwd=Path(__file__).resolve().parents[1] / 'desktop_ui', timeout=20)


class Page:
    def __init__(self, steps):
        self.steps = steps
        self.js = []
        self.methods = []
        self.closed = False

    def call(self, method, params=None, timeout=None):
        self.methods.append(method)
        if method != 'Emulation.setFocusEmulationEnabled':
            raise AssertionError(method)

    def evaluate(self, expression, await_promise=False, timeout=None):
        self.js.append(expression)
        action = self.steps['insert' if 'const text =' in expression else 'click']
        if isinstance(action, BaseException):
            raise action
        return action(expression) if callable(action) else action

    def close(self):
        self.closed = True


def cursor(path, rows, steps=None, cancel=None):
    page = Page(steps or {'insert': {'ok': True, 'phase': 'insert'}, 'click': {'ok': True, 'clicked': True, 'method': 'send-button'}})
    opened = []

    def open_client(row):
        opened.append(row['ws_url'])
        return page

    chosen = AutomaticCursor(path, list_chats=lambda: list(rows), open_client=open_client, settle=0)
    if cancel is not None:
        chosen.bind(cancel)
    return chosen, page, opened


def test_selection_survives_restart_only_for_the_same_chat(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    saved, _page, _opened = cursor(path, [chat(), chat('wb', 'cur-b', title='Second')])
    saved.select(chat()['key'])
    raw = json.loads(path.read_text(encoding='utf-8'))
    assert raw == {'version': 1, 'pin': 'cur-a', 'target_id': 'wb', 'title': 'First'}
    assert 'ws_url' not in saved.view()['automatic_cursor_chats'][0]

    restarted, _page, _opened = cursor(path, [chat()])
    assert restarted.available is False and restarted.reason == 'not_checked'
    assert restarted.verify() is True
    assert restarted.view()['automatic_cursor']['verified'] is True

    # Same chat identity (pin) under a new window target: safe rebind, not a refusal.
    moved, page, _opened = cursor(path, [chat('other', ws='ws://other')])
    assert moved.verify() is True and moved.reason == 'same_chat' and moved.target_id == 'other'

    # A genuinely different chat (different pin) is still refused.
    foreign, page, _opened = cursor(path, [chat('wb', 'cur-z', ws='ws://z', title='Different')])
    assert foreign.verify() is False and foreign.reason == 'not_in_window'
    assert 'текущем окне' in foreign.view()['automatic_cursor']['detail']
    foreign.deliver_auto('нельзя')
    assert page.js == [] and foreign.last_result == 'no_destination'

    ambiguous, page, _opened = cursor(path, [chat(), chat()])
    assert ambiguous.verify() is False and ambiguous.reason == 'ambiguous'
    ambiguous.deliver_auto('нельзя')
    assert page.js == [] and ambiguous.inserts == 0


def test_missing_choice_is_not_saved(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat(), chat('wb-2', pin='cur-b', ws='ws://two')])
    chosen.select(chat()['key'])
    before = path.read_bytes()
    with pytest.raises(ValueError, match='неоднозначен'):
        chosen.select('cursor-chat:missing:nope')
    assert path.read_bytes() == before


def test_duplicate_select_refuses_without_replacing_the_saved_chat(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    before = path.read_bytes()
    duplicate, _page, _opened = cursor(path, [chat(), chat()])
    with pytest.raises(ValueError, match='неоднозначен'):
        duplicate.select(chat()['key'])
    assert path.read_bytes() == before
    assert json.loads(path.read_text(encoding='utf-8'))['target_id'] == 'wb'


def test_sender_inserts_and_clicks_once_without_focus_or_grant(tmp_path, monkeypatch):
    from cli_dispatcher.live_send_auth import is_live_send_armed
    monkeypatch.setattr('bridge.host_send_gate.assert_granted_submit', lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError('grant')))
    chosen, page, opened = cursor(tmp_path / 'automatic_cursor.json', [chat(), chat('wb-2', pin='cur-b', ws='ws://two', title='Other')])
    chosen.select('cursor-chat:wb:cur-a')
    live_before = is_live_send_armed()
    arm_once()
    chosen.deliver_auto('Проверь сеть')
    assert chosen.last_result == 'sent' and chosen.inserts == 1 and chosen.sends == 1
    assert status()['mode'] == 'disarmed' and is_live_send_armed() is live_before
    assert opened == ['ws://cursor']
    assert page.closed is True
    assert set(page.methods) == {'Emulation.setFocusEmulationEnabled'}
    encoded = json.dumps('Проверь сеть')
    assert any('const text = ' + encoded in item for item in page.js)
    assert any('const expected = ' + encoded in item for item in page.js)
    # Delivery is scoped to the selected chat id, never the whole document.
    pin_literal = json.dumps('cur-a')
    assert all('const cursorPromptPin = ' + pin_literal + ';' in item for item in page.js)
    assert all('const cursorPromptPin = null;' not in item for item in page.js)
    source = Path('cli_dispatcher/automatic_cursor.py').read_text(encoding='utf-8')
    for forbidden in ('assert_granted_submit', 'paste_and_send', 'SendJournal', 'SetForegroundWindow', 'agent -p', 'state.json'):
        assert forbidden not in source


@pytest.mark.parametrize('broken_sink',[False,True])
def test_delivery_timing_is_correlated_redacted_and_never_controls_send(tmp_path,broken_sink):
    chosen,page,_=cursor(tmp_path/'choice.json',[chat()])
    chosen.select(chat()['key']);events=[]
    def sink(stage,**fields):
        if broken_sink:raise OSError('diagnostic disk error')
        events.append(dict(stage=stage,**fields))
    chosen.timing_sink=sink
    arm_once()
    chosen.deliver_auto('private task content',trace_id='native-message-id')
    assert chosen.last_result=='sent' and chosen.inserts==chosen.sends==1
    assert status()['mode']=='disarmed'
    if not broken_sink:
        assert [e['stage'] for e in events]==['cursor_verified','cursor_connected','cursor_inserted',
            'cursor_settled','cursor_send_ack','cursor_delivery_end']
        assert all(e['message_id']=='native-message-id' for e in events)
        assert all(e.get('seconds',0)>=0 for e in events)
        assert 'private task content' not in json.dumps(events)


def test_unknown_click_and_stop_do_not_send_again(tmp_path):
    cancel = threading.Event()
    chosen, page, _opened = cursor(
        tmp_path / 'automatic_cursor.json', [chat()],
        {'insert': {'ok': True}, 'click': RuntimeError('cdp lost')}, cancel,
    )
    chosen.select(chat()['key'])
    arm_once()
    chosen.deliver_auto('текст')
    assert chosen.last_result == 'uncertain' and chosen.sends == 1 and chosen.inserts == 1
    refused, refused_page, _opened = cursor(
        tmp_path / 'other.json', [chat()],
        {'insert': {'ok': False, 'reason': 'composer_draft'}, 'click': AssertionError('click')},
    )
    refused.select(chat()['key'])
    arm_once()
    refused.deliver_auto('текст')
    assert refused.last_result == 'refused' and refused.sends == 0 and refused_page.closed is True
    assert refused.refusal_reason == 'draft_exists'

    def stop_after_insert(_expression):
        cancel.set()
        return {'ok': True}

    stopped, stopped_page, _opened = cursor(
        tmp_path / 'stop.json', [chat()],
        {'insert': stop_after_insert, 'click': AssertionError('click after stop')}, cancel,
    )
    cancel.clear()
    stopped.select(chat()['key'])
    stopped.bind(cancel)
    arm_once()
    stopped.deliver_auto('текст')
    assert stopped.last_result == 'stopped' and stopped.sends == 0
    assert all('const expected' not in item for item in stopped_page.js)


def test_list_reads_cursor_rows_without_activating_a_target(monkeypatch):
    class Target:
        target_id = 'wb'
        ws_url = 'ws://cursor'

    class Client:
        def __init__(self, ws, enable_runtime=True):
            assert ws == 'ws://cursor' and enable_runtime is False
            self.closed = False

        def evaluate(self, expression, await_promise=False, timeout=4):
            return {'rows': [{'pin': 'cur-a', 'title': 'First'}, {'pin': 'bc-cloud', 'title': 'Cloud'},
                             {'pin': 'cur-b', 'title': 'Sidebar only'}], 'active': ['cur-a'], 'cached': []}

        def call(self, method, params=None, timeout=None):
            assert method == 'Emulation.setFocusEmulationEnabled'

        def close(self):
            self.closed = True

    monkeypatch.setattr('bridge.cdp.discover.list_cursor_workbenches', lambda port=9226: [Target()])
    monkeypatch.setattr('bridge.cdp.client.SyncCdp', Client)
    rows = cursor_chat_rows()
    assert [row['pin'] for row in rows] == ['cur-a', 'bc-cloud', 'cur-b']
    assert rows[2]['available'] is False
    assert rows[0]['available'] is True and rows[1]['available'] is False
    assert rows[0]['key'] == 'cursor-chat:wb:cur-a'


def test_a_dead_window_does_not_hide_the_live_repository(monkeypatch):
    class Target:
        def __init__(self, target_id, ws):
            self.target_id = target_id
            self.ws_url = ws

    class Client:
        def __init__(self, ws, enable_runtime=True):
            self.ws = ws

        def evaluate(self, expression, await_promise=False, timeout=4):
            if self.ws == 'ws://old':
                raise RuntimeError('window closed')
            return {'rows': [{'pin': 'cur-b', 'title': 'New repo'}], 'active': ['cur-b'], 'cached': []}

        def call(self, method, params=None, timeout=None):
            assert method == 'Emulation.setFocusEmulationEnabled'

        def close(self):
            return None

    monkeypatch.setattr(
        'bridge.cdp.discover.list_cursor_workbenches',
        lambda port=9226: [Target('old', 'ws://old'), Target('new', 'ws://new')],
    )
    monkeypatch.setattr('bridge.cdp.client.SyncCdp', Client)
    rows = cursor_chat_rows()
    assert [row['pin'] for row in rows] == ['cur-b']
    assert rows[0]['target_id'] == 'new' and rows[0]['available'] is True


def test_service_saves_the_choice_without_gpt_pin_baseline_or_journal(tmp_path):
    journal = tmp_path / 'journal.sqlite3'
    set_journal_path(journal)
    try:
        service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
        chats = service.data_dir / 'auto_transfer_chats.json'
        state = service.data_dir / 'auto_transfer_cdp' / 'state.json'
        state.parent.mkdir(parents=True)
        chats.write_text(json.dumps({'selection': {'gpt_pin': 'gpt-pin', 'gpt_target_id': 'gpt-target'}}), encoding='utf-8')
        state.write_text(json.dumps({'state': 'complete', 'gpt_pin': 'gpt-pin'}), encoding='utf-8')
        chosen, _page, _opened = cursor(service.data_dir / 'automatic_cursor.json', [chat()])
        service._automatic_cursor = chosen
        holder = {}
        service.acp_pair = type('Pair', (), {'cancel': threading.Event(), 'select_automatic_cursor': lambda self, item: holder.__setitem__('chat', item)})()
        before = (chats.read_bytes(), state.read_bytes(), journal.exists())
        view = service.select_automatic_cursor_chat(chat()['key'])
        assert view['automatic_cursor']['verified'] is True
        assert holder['chat'] is chosen and holder['chat'].available is True
        assert (chats.read_bytes(), state.read_bytes(), journal.exists()) == before
        reloaded = AutomaticCursor(service.data_dir / 'automatic_cursor.json', list_chats=lambda: [chat()], open_client=lambda _row: Page({}), settle=0)
        assert reloaded.verify() is True and reloaded.target_id == 'wb' and reloaded.pin == 'cur-a'
        watcher = service._answer_copy()
        watcher._seeded_pin = 'cur-a'
        watcher._pending_text = 'old answer'
        service._automatic_cursor = AutomaticCursor(
            service.data_dir / 'automatic_cursor.json',
            list_chats=lambda: [chat(), chat('wb', 'cur-b', title='Second')],
            open_client=lambda _row: Page({}), settle=0,
        )
        switched = service.select_automatic_cursor_chat(chat('wb', 'cur-b', title='Second')['key'])
        assert switched['automatic_cursor']['pin'] == 'cur-b'
        assert watcher._seeded_pin == '' and watcher._pending_text == ''
        assert 'ждёт подтверждения' in switched['answer_auto_copy']['detail']
    finally:
        set_journal_path(None)


def test_unmounted_choice_is_saved_and_does_not_send_or_disarm(tmp_path, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    ticks = {'n': 0}

    def monotonic():
        ticks['n'] += 1
        return 0 if ticks['n'] == 1 else 100

    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.monotonic', monotonic)

    class QuietPage:
        def __init__(self):
            self.scripts = []
            self.closed = False

        def evaluate(self, expression, await_promise=False, timeout=None):
            self.scripts.append(expression)
            return {'ok': False, 'reason': 'panel_not_found'}

        def call(self, method, params=None, timeout=None):
            assert method == 'Emulation.setFocusEmulationEnabled'

        def close(self):
            self.closed = True

    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    wanted = dict(chat('wb', 'cur-b', title='Second'), available=False, selectable=True, status='Доступен в Cursor')
    page = QuietPage()
    chosen = AutomaticCursor(
        service.data_dir / 'automatic_cursor.json',
        list_chats=lambda: [wanted],
        open_client=lambda _row: page,
        settle=0,
    )
    chosen.pin = 'missing'
    chosen.target_id = 'old-window'
    chosen.title = 'Bridge_test_1'
    chosen.available = False
    chosen.reason = 'not_in_window'
    service._automatic_cursor = chosen
    watcher = service._answer_copy()
    watcher._seeded_pin = 'missing'
    watcher._pending_text = 'old answer'
    arm_on()
    switched = service.select_automatic_cursor_chat(wanted['key'])
    assert switched['automatic_cursor']['pin'] == 'cur-b'
    assert switched['automatic_cursor']['available'] is False
    assert watcher._seeded_pin == '' and watcher._pending_text == ''
    assert 'ждёт подтверждения' in switched['answer_auto_copy']['detail']
    assert status()['mode'] == 'on'
    chosen.deliver_auto('старая команда не уходит')
    assert chosen.sends == 0 and chosen.inserts == 0 and status()['mode'] == 'on'
    assert chosen.bound_at_ms > 0


def test_saved_choice_is_attached_when_the_pair_starts(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    service._automatic_cursor = AutomaticCursor(path, list_chats=lambda: [chat()], open_client=lambda _row: Page({}), settle=0)
    pair = type('Pair', (), {'cancel': threading.Event()})()
    seen = {}
    pair.select_automatic_cursor = lambda item: seen.__setitem__('chat', item)
    service._attach_automatic_cursor(pair)
    assert seen['chat'].pin == 'cur-a' and seen['chat'].available is True and seen['chat'].cancel is pair.cancel


def test_disarmed_blocks_delivery_without_touching_cdp(tmp_path):
    chosen, page, opened = cursor(tmp_path / 'automatic_cursor.json', [chat()])
    chosen.select(chat()['key'])
    saved = (tmp_path / 'automatic_cursor.json').read_bytes()
    chosen.deliver_auto('нельзя')
    assert chosen.last_result == 'disarmed' and chosen.inserts == 0 and chosen.sends == 0
    assert page.js == [] and opened == []
    assert saved == (tmp_path / 'automatic_cursor.json').read_bytes()
    assert status()['mode'] == 'disarmed'


def test_one_permit_is_consumed_before_a_second_attempt(tmp_path):
    from cli_dispatcher.live_send_auth import is_live_send_armed
    chosen, page, _opened = cursor(tmp_path / 'automatic_cursor.json', [chat()])
    chosen.select(chat()['key'])
    live_before = is_live_send_armed()
    arm_once()
    assert status()['mode'] == 'once'
    chosen.deliver_auto('первый')
    assert chosen.last_result == 'sent' and chosen.sends == 1
    assert status()['mode'] == 'disarmed' and is_live_send_armed() is live_before
    chosen.deliver_auto('второй')
    assert chosen.inserts == 1 and chosen.sends == 1 and chosen.last_result == 'disarmed'
    assert len(page.js) == 2



def test_stop_blocks_a_later_send_until_the_user_arms_again(tmp_path):
    cancel = threading.Event()
    chosen, page, _opened = cursor(tmp_path / 'automatic_cursor.json', [chat()], cancel=cancel)
    chosen.select(chat()['key'])
    arm_on()
    cancel.set()
    chosen.deliver_auto('нельзя')
    assert page.js == [] and chosen.last_result == 'stopped' and status()['mode'] == 'disarmed'
    cancel.clear()
    chosen.deliver_auto('после stop')
    assert page.js == [] and chosen.last_result == 'stopped'
    arm_once()
    chosen.deliver_auto('явно')
    assert chosen.sends == 1 and chosen.last_result == 'sent'


def test_cdp_error_does_not_start_another_attempt(tmp_path):
    chosen, page, _opened = cursor(
        tmp_path / 'automatic_cursor.json', [chat()],
        {'insert': RuntimeError('cdp lost'), 'click': AssertionError('click')},
    )
    chosen.select(chat()['key'])
    arm_once()
    chosen.deliver_auto('текст')
    assert chosen.last_result == 'uncertain' and chosen.inserts == 0 and chosen.sends == 0
    assert status()['mode'] == 'disarmed' and len(page.js) == 1
    chosen.deliver_auto('ещё')
    assert len(page.js) == 1 and chosen.sends == 0 and chosen.last_result == 'disarmed'


def test_restart_clears_the_permit_and_does_not_store_it(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    saved = path.read_bytes()
    arm_on()
    reset_process_state()
    assert status()['mode'] == 'disarmed'
    chosen.deliver_auto('после перезапуска')
    assert page.js == [] and chosen.last_result == 'disarmed'
    assert path.read_bytes() == saved
    assert list(tmp_path.iterdir()) == [path]


def test_permanent_mode_sends_until_stop_and_is_the_ui_switch(tmp_path):
    chosen, _page, _opened = cursor(tmp_path / 'automatic_cursor.json', [chat()])
    chosen.select(chat()['key'])
    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    chats = service.data_dir / 'auto_transfer_chats.json'
    state = service.data_dir / 'auto_transfer_cdp' / 'state.json'
    state.parent.mkdir(parents=True)
    chats.write_text('{"selection":{"gpt_pin":"gpt-pin"}}', encoding='utf-8')
    state.write_text('{"state":"complete"}', encoding='utf-8')
    journal = tmp_path / 'journal.sqlite3'
    set_journal_path(journal)
    try:
        before = (chats.read_bytes(), state.read_bytes(), journal.exists())
        armed = DesktopApi(service).arm_automatic_send()
        assert armed['ok'] is True and armed['data']['automatic_send']['mode'] == 'on'
        assert status()['mode'] == 'on'
        chosen.deliver_auto('раз')
        chosen.deliver_auto('два')
        assert chosen.sends == 2
        assert (chats.read_bytes(), state.read_bytes(), journal.exists()) == before
        service.stop_automatic_send()
        assert status()['mode'] == 'disarmed'
        chosen.deliver_auto('три')
        assert chosen.sends == 2 and chosen.last_result == 'stopped'
    finally:
        set_journal_path(None)


def test_changed_window_target_rebinds_the_same_chat_and_delivers(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    # Cursor reopened: same chat pin, new window target and socket.
    moved, page, opened = cursor(path, [chat('new-wb', ws='ws://new')])
    assert moved.verify() is True and moved.reason == 'same_chat' and moved.target_id == 'new-wb'
    arm_once()
    moved.deliver_auto('Проверь сеть')
    assert moved.last_result == 'sent' and moved.sends == 1
    assert opened == ['ws://new']
    pin_literal = json.dumps('cur-a')
    assert all('const cursorPromptPin = ' + pin_literal + ';' in item for item in page.js)


def test_same_pin_in_two_windows_is_ambiguous_and_never_sends(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    # The selected chat id appears in two live windows: which one is unclear — refuse.
    doubled, page, opened = cursor(path, [chat(), chat('other-wb', ws='ws://other')])
    assert doubled.verify() is False and doubled.reason == 'ambiguous'
    arm_once()
    doubled.deliver_auto('нельзя')
    assert doubled.last_result == 'no_destination' and doubled.sends == 0
    assert page.js == [] and opened == [] and status()['mode'] == 'once'


def test_view_reverifies_until_the_chat_recovers(tmp_path):
    path = tmp_path / 'automatic_cursor.json'
    chosen, _page, _opened = cursor(path, [chat()])
    chosen.select(chat()['key'])
    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    listing = {'rows': []}
    service._automatic_cursor = AutomaticCursor(
        path, list_chats=lambda: list(listing['rows']), open_client=lambda _row: Page({}), settle=0)
    first = service.automatic_cursor_view()
    assert first['automatic_cursor']['reason'] == 'not_in_window'
    # The window target comes back under a new id: the next view recovers without a restart.
    listing['rows'] = [chat('new-wb', ws='ws://new')]
    recovered = service.automatic_cursor_view()
    assert recovered['automatic_cursor']['verified'] is True
    assert service._automatic_cursor.target_id == 'new-wb'
    listing['rows'] = []
    lost = service.automatic_cursor_view()['automatic_cursor']
    assert lost['reason'] == 'not_in_window' and not lost['verified']


def test_fast_status_refresh_does_not_repeat_slow_cursor_or_agent_probes(tmp_path, monkeypatch):
    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    calls = []
    monkeypatch.setattr('bridge.cdp.launch.diagnose_cursor', lambda _port: calls.append('diagnose') or {'state':'not_running'})
    hub = service._multi_agent()
    original = hub.snapshot
    def snapshot():
        calls.append('agents')
        return original()
    monkeypatch.setattr(hub, 'snapshot', snapshot)
    service.automatic_cursor_view(refresh=True)
    assert calls == ['diagnose', 'agents']
    service.automatic_cursor_view(refresh=False)
    assert calls == ['diagnose', 'agents']


def test_one_shot_service_arm_does_not_touch_protected_files(tmp_path):
    service = DesktopService(tmp_path / 'state', [], lambda *_args: pytest.fail('provider'), '', is_fixture=True)
    chats = service.data_dir / 'auto_transfer_chats.json'
    state = service.data_dir / 'auto_transfer_cdp' / 'state.json'
    state.parent.mkdir(parents=True)
    chats.write_text('{"selection":{"gpt_pin":"gpt-pin"}}', encoding='utf-8')
    state.write_text('{"state":"complete"}', encoding='utf-8')
    journal = tmp_path / 'journal.sqlite3'
    set_journal_path(journal)
    try:
        before = (chats.read_bytes(), state.read_bytes(), journal.exists())
        view = service.arm_automatic_send_once()
        assert view['automatic_send']['mode'] == 'once'
        assert (chats.read_bytes(), state.read_bytes(), journal.exists()) == before
        stopped = service.stop_automatic_send()
        assert stopped['automatic_send']['mode'] == 'disarmed'
        assert (chats.read_bytes(), state.read_bytes(), journal.exists()) == before
    finally:
        set_journal_path(None)
