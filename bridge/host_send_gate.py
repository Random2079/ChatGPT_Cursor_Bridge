"""One-shot host permit for a real submit.

Adapters call this before any browser, clipboard, or process side effect.
A permit exists only after DesktopService has registered the task grant and
LiveSendGuardProvider has bound that grant to the payload of this call.
Model fields, process ARM, and preview consent do not create a permit.
"""
from __future__ import annotations

import inspect
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path


class HostSendDenied(RuntimeError):
    """The host has not allowed this exact submit."""


_DENIED = "Отправка отклонена: нет разрешения host на эту операцию."
_lock = threading.Lock()
_live_ids: set[int] = set()
_bound: ContextVar[_Binding | None] = ContextVar("bridge_host_submit", default=None)
_opened: ContextVar[str | None] = ContextVar("bridge_host_submit_open", default=None)


class _Binding:
    def __init__(self, authorization, payload: str) -> None:
        self.authorization = authorization
        self.payload = payload
        self.used = False


def _is_live(authorization) -> bool:
    from cli_dispatcher.task_authorization import TaskAuthorization

    if not isinstance(authorization, TaskAuthorization) or authorization.revoked:
        return False
    with _lock:
        return id(authorization) in _live_ids


def register_live_grant(authorization) -> None:
    """Record a grant created by the host. Other callers cannot register one."""
    caller = inspect.stack()[1]
    if caller.function != "request_plan" or Path(caller.filename).name != "desktop_service.py":
        raise HostSendDenied(_DENIED)
    with _lock:
        _live_ids.add(id(authorization))


def forget_live_grant(authorization) -> None:
    with _lock:
        _live_ids.discard(id(authorization))


@contextmanager
def bound_submit(authorization, *, payload: str):
    """Bind one live grant to one payload. The adapter consumes it on submit."""
    if not _is_live(authorization):
        raise HostSendDenied(_DENIED)
    token = _bound.set(_Binding(authorization, str(payload)))
    try:
        yield
    finally:
        _bound.reset(token)


def require_bound_grant() -> None:
    """Fail closed before a side effect when no host bind is active."""
    binding = _bound.get()
    if binding is None or binding.used or not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)


def retarget_granted_submit(payload: str) -> None:
    """Chrome TXT packing may submit the instruction instead of the full prompt.

    Only the Chrome provider may narrow an already bound host permit.
    With no permit, this does not grant anything: the real adapter still refuses.
    """
    caller = inspect.stack()[1]
    if Path(caller.filename).name != "chrome_gpt.py":
        raise HostSendDenied(_DENIED)
    binding = _bound.get()
    if binding is None:
        return
    if binding.used or not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)
    binding.payload = str(payload)


def assert_granted_submit(payload: str) -> None:
    """Consume the bound permit. A second submit or a different payload is refused."""
    binding = _bound.get()
    if binding is None or binding.used or not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)
    if binding.payload != str(payload):
        raise HostSendDenied(_DENIED)
    binding.used = True
    _opened.set(str(payload))


def assert_submit_open(payload: str) -> None:
    """Internal send phases stay behind the same permit. Direct calls do not pass."""
    if _opened.get() != str(payload):
        raise HostSendDenied(_DENIED)
