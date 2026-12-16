"""Offline: completed Cursor answers copy once; startup history is never copied."""
from cli_dispatcher.cursor_answer_copy import CursorAnswerCopy, _digest


class FakeCursor:
    def __init__(self, pin='pin-a', text='OLD', streaming=False, send_ready=False):
        self.pin = pin
        self.target_id = 'target-a'
        self.available = True
        self.reason = 'same_chat'
        self._busy = False
        self.rows = [dict(pin=pin, target_id='target-a', available=True, ws_url='ws://x')]
        self._snaps = []
        self.text = text
        self.streaming = streaming
        self.send_ready = send_ready

    def open_client(self, row):
        cursor = self

        class Client:
            def evaluate(self, script, **kwargs):
                if cursor._snaps:
                    return cursor._snaps.pop(0)
                return dict(ok=True, streaming=cursor.streaming, sendReady=cursor.send_ready,
                            last=cursor.text, lastLen=len(cursor.text))

            def close(self):
                return None

        return Client()


def background(client):
    class Ctx:
        def __enter__(self):
            return client

        def __exit__(self, *args):
            return False

    return Ctx()


def make(tmp_path, cursor=None, copies=None, **kwargs):
    copies = copies if copies is not None else []
    watcher = CursorAnswerCopy(
        tmp_path / 'answer_auto_copy.json',
        copy_text=lambda text: copies.append(text),
        background=background,
        **kwargs,
    )
    return watcher, copies, cursor or FakeCursor()


def test_default_enabled_and_persists_toggle(tmp_path):
    watcher, _, _ = make(tmp_path)
    assert watcher.enabled is True
    watcher.set_enabled(False)
    other = CursorAnswerCopy(tmp_path / 'answer_auto_copy.json', copy_text=lambda t: None)
    assert other.enabled is False
    assert other.view()['answer_auto_copy']['enabled'] is False


def test_rebind_drops_the_previous_chat_and_does_not_copy_the_new_history(tmp_path):
    watcher, copies, cursor = make(tmp_path, FakeCursor(text='OLD'))
    watcher.poll(cursor)
    watcher._pending_text = 'half'
    watcher.rebind()
    cursor.pin = 'pin-b'
    cursor.rows[0]['pin'] = 'pin-b'
    cursor.text = 'already there'
    assert watcher.poll(cursor) and copies == []
    assert watcher.poll(cursor) and copies == []
    cursor.streaming = True
    cursor.text = 'fresh'
    watcher.poll(cursor)
    cursor.streaming = False
    watcher.poll(cursor)
    assert watcher.poll(cursor) and copies == ['fresh']


def test_startup_seeds_history_without_clipboard(tmp_path):
    watcher, copies, cursor = make(tmp_path)
    view = watcher.poll(cursor)
    assert copies == []
    assert view['answer_auto_copy']['enabled'] is True
    assert 'return_text' not in view
    # Same completed answer on later polls still must not copy.
    assert watcher.poll(cursor) and copies == []
    assert watcher.poll(cursor) and copies == []


def test_streaming_then_stable_new_answer_copies_once(tmp_path):
    watcher, copies, cursor = make(tmp_path, FakeCursor(text='OLD'))
    watcher.poll(cursor)  # seed OLD
    cursor.streaming = True
    cursor.text = 'NEW partial'
    assert watcher.poll(cursor) and copies == []
    cursor.streaming = False
    cursor.text = 'NEW complete'
    assert watcher.poll(cursor) and copies == []  # first stable sight
    assert watcher.poll(cursor) and copies == ['NEW complete']  # second identical → copy
    assert watcher.poll(cursor) and copies == ['NEW complete']  # no repeat
    assert watcher.view()['return_text'] == 'NEW complete'
    assert watcher.view()['answer_auto_copy']['clipboard_status'] == 'copied'


def test_stuck_stop_with_send_ready_copies_once(tmp_path):
    watcher, copies, cursor = make(tmp_path, FakeCursor(text='OLD'))
    watcher.poll(cursor)
    cursor.streaming = True
    cursor.send_ready = False
    cursor.text = 'partial'
    assert watcher.poll(cursor) and copies == []
    cursor.send_ready = True
    cursor.text = 'DONE'
    assert watcher.poll(cursor) and copies == []
    assert watcher.poll(cursor) and copies == ['DONE']
    assert watcher.poll(cursor) and copies == ['DONE']


def test_disabled_toggle_never_reads_or_copies(tmp_path):
    reads = []

    class Quiet(FakeCursor):
        def open_client(self, row):
            reads.append('open')
            return super().open_client(row)

    watcher, copies, cursor = make(tmp_path, Quiet())
    watcher.set_enabled(False)
    assert watcher.poll(cursor) and copies == [] and reads == []


def test_busy_cursor_skipped(tmp_path):
    watcher, copies, cursor = make(tmp_path)
    cursor._busy = True
    assert watcher.poll(cursor) and copies == []


def test_clipboard_error_does_not_retry_same_answer(tmp_path):
    def boom(text):
        raise OSError('clipboard busy')

    watcher = CursorAnswerCopy(
        tmp_path / 'answer_auto_copy.json', copy_text=boom, background=background)
    cursor = FakeCursor(text='OLD')
    watcher.poll(cursor)
    cursor.text = 'NEW'
    watcher.poll(cursor)
    view = watcher.poll(cursor)
    assert view['answer_auto_copy']['clipboard_status'] == 'error'
    # Later polls must not call copy again for the same digest.
    calls = []
    watcher.copy_text = lambda text: calls.append(text)
    assert watcher.poll(cursor) and calls == []


def test_pin_change_reseeds_without_copy(tmp_path):
    watcher, copies, cursor = make(tmp_path, FakeCursor(pin='pin-a', text='A'))
    watcher.poll(cursor)
    cursor.pin = 'pin-b'
    cursor.rows = [dict(pin='pin-b', target_id='target-a', available=True, ws_url='ws://x')]
    cursor.text = 'B already finished'
    assert watcher.poll(cursor) and copies == []
    assert watcher.poll(cursor) and copies == []


def test_digest_helper_stable():
    assert _digest('x') == _digest('x') and _digest('x') != _digest('y')


def test_desktop_live_state_merges_answer_copy(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService
    from cli_dispatcher.cursor_answer_copy import CursorAnswerCopy

    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path
    service.lock = __import__('threading').RLock()
    service.busy = False
    # RELEASE.2: live_state now also reports the GPT return queue, which builds a
    # GptReturnService. A partial object needs the fixture flag and notifications.
    service.is_fixture = True
    service.closed = False
    service._notifications = None
    service._automatic_cursor = FakeCursor(text='seed')
    service._answer_auto_copy = CursorAnswerCopy(
        tmp_path / 'answer_auto_copy.json',
        copy_text=lambda t: None,
        background=background,
    )
    monkeypatch.setattr(service, '_extension_poll', lambda: dict(transfer_source='extension', extension={}))
    monkeypatch.setattr(service, '_dispatch_extension_inbox', lambda: 'disarmed')
    state = DesktopService.get_auto_transfer_live_state(service)
    assert state['answer_auto_copy']['enabled'] is True
    assert state['dispatch'] == 'disarmed'
