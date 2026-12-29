"""Process-local permission for automatic Cursor sends.

Default is DISARMED. Nothing here is written to disk, so a new process starts
disarmed. One-shot permission is consumed before CDP insert. Permanent mode
stays only until Stop. Neither mode arms Live Send.
"""
from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager

_LOCK = threading.RLock()
_mode = 'disarmed'  # disarmed | once | on
_ticket: str | None = None
_stopped = False
_stop_epoch = 0
_disarm_epoch = 0


class ManualPermit:
    """One manual submission, held only by the queued task."""
    def __init__(self, epoch: int):
        self.epoch = epoch
        self.used = False


def authorize_manual() -> ManualPermit:
    global _stopped
    with _LOCK:
        _stopped = False
        return ManualPermit(_stop_epoch)


def authorize_internal() -> ManualPermit:
    """A permit for a Bridge-internal action that is already authorized.

    Unlike an explicit owner permit this must NOT clear STOP: the owner may have
    pressed Stop while the action was still being prepared.
    """
    with _LOCK:
        return ManualPermit(_stop_epoch)

_DETAILS = {
    'disarmed': 'Автоотправка выключена',
    'once': 'Разрешена одна попытка — после неё снова выключено',
    'on': 'Автоотправка включена',
}


def status() -> dict:
    with _LOCK:
        mode = _mode
    return {
        'mode': mode,
        'armed': mode != 'disarmed',
        'detail': _DETAILS.get(mode, 'Автоотправка выключена'),
    }


def reset_process_state() -> None:
    """Launcher default. A restart cannot inherit a permit from the previous process."""
    global _mode, _ticket, _stopped, _stop_epoch
    with _LOCK:
        _mode = 'disarmed'
        _ticket = None
        _stopped = False
        _stop_epoch += 1


def disarm() -> None:
    """Turn sends off without latching Stop. The next explicit arm is enough."""
    global _mode, _ticket, _disarm_epoch
    with _LOCK:
        _mode = 'disarmed'
        _ticket = None
        _disarm_epoch += 1


def stop() -> None:
    """Forbid this attempt and every later one until the user arms again."""
    global _mode, _ticket, _stopped, _stop_epoch
    with _LOCK:
        _mode = 'disarmed'
        _ticket = None
        _stopped = True
        _stop_epoch += 1


def stopped() -> bool:
    with _LOCK:
        return _stopped


def clear_stop_latch() -> None:
    """Drop the global STOP latch without changing the single-channel mode."""
    global _stopped
    with _LOCK:
        _stopped = False


def automatic_revision() -> tuple[int, int]:
    with _LOCK:
        return _stop_epoch, _disarm_epoch


def arm_once() -> None:
    """Explicit one attempt. Replaces any previous permit. Does not arm Live Send."""
    global _mode, _ticket, _stopped
    with _LOCK:
        _stopped = False
        _ticket = None
        _mode = 'once'


def arm_on() -> None:
    """Turn the auto-send switch on until Stop. Nothing is written to disk."""
    global _mode, _ticket, _stopped
    with _LOCK:
        _stopped = False
        _ticket = None
        _mode = 'on'


def claim() -> str | None:
    """Take one send right. One-shot becomes DISARMED before the ticket is returned."""
    global _mode, _ticket
    with _LOCK:
        if _stopped or _mode == 'disarmed':
            return None
        _ticket = uuid.uuid4().hex
        if _mode == 'once':
            _mode = 'disarmed'
        return _ticket


def redeem(ticket) -> bool:
    """Accept the ticket once. Stop or a second redeem refuses it."""
    global _ticket
    with _LOCK:
        if _stopped:
            _ticket = None
            return False
        if isinstance(ticket, ManualPermit):
            if ticket.used or ticket.epoch != _stop_epoch:
                return False
            ticket.used = True
            return True
        if not isinstance(ticket, str) or not ticket or ticket != _ticket:
            return False
        _ticket = None
        return True


@contextmanager
def cursor_cli_launch(manual_permit=None):
    """Serialize a single process launch with STOP and disarm."""
    with _LOCK:
        ticket = manual_permit if manual_permit is not None else claim()
        yield ticket is not None and redeem(ticket)


@contextmanager
def cursor_cli_action(revision):
    """Order an already-authorized ACP prompt or tool decision against STOP."""
    with _LOCK:
        yield not _stopped and revision == (_stop_epoch, _disarm_epoch)
