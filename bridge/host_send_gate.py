"""One-shot host permit for a real submit.

Adapters call this before any browser, clipboard, or process side effect.
A permit exists only after DesktopService has registered the task grant and
LiveSendGuardProvider has bound that grant to the payload of this call.
Model fields, process ARM, and preview consent do not create a permit.
"""
from __future__ import annotations

import inspect
import threading
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path


class HostSendDenied(RuntimeError):
    """The host has not allowed this exact submit."""


_DENIED = "Отправка отклонена: нет разрешения host на эту операцию."
_lock = threading.Lock()
_live_ids: set[int] = set()
_bound: ContextVar[_Binding | None] = ContextVar("bridge_host_submit", default=None)
_opened: ContextVar[str | None] = ContextVar("bridge_host_submit_open", default=None)
_automatic_cli: ContextVar[tuple | None] = ContextVar("bridge_automatic_cursor_cli", default=None)


@contextmanager
def bound_automatic_cursor_cli(payload, workspace, session_id, *, manual_permit=None):
    """Bind the routed task to the one CLI invocation that can use auto-send."""
    token = _automatic_cli.set((payload, Path(workspace).resolve(), session_id, manual_permit))
    try:
        yield
    finally:
        _automatic_cli.reset(token)


def is_automatic_cursor_cli(payload, workspace, session_id):
    binding = _automatic_cli.get()
    if binding is None:
        return False
    if not session_id or binding[:3] != (payload, Path(workspace).resolve(), session_id):
        raise HostSendDenied(_DENIED)
    return True


class _Binding:
    def __init__(self, authorization, payload: str) -> None:
        self.authorization = authorization
        self.payload = payload
        self.used = False


def _is_live(authorization) -> bool:
    from cli_dispatcher.task_authorization import TaskAuthorization
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization, AcpPairAuthorization

    if not isinstance(authorization, (TaskAuthorization, AnalysisAuthorization, AutoTransferAuthorization, AcpPairAuthorization)) or authorization.revoked:
        return False
    if isinstance(authorization, (AutoTransferAuthorization, AcpPairAuthorization)):
        try:
            authorization.require_active()
        except (RuntimeError, ValueError):
            return False
    if isinstance(authorization, AnalysisAuthorization):
        try:
            authorization.require('status', project=authorization.project, pin=authorization.pin)
        except RuntimeError:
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


def register_analysis_grant(authorization) -> None:
    """Separate host entry; not callable by providers, models or the React facade."""
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    caller = inspect.stack()[1]
    if (type(authorization) is not AnalysisAuthorization or caller.function != 'request_analysis'
            or Path(caller.filename).name != 'desktop_service.py'):
        raise HostSendDenied(_DENIED)
    with _lock:
        _live_ids.add(id(authorization))


def register_auto_transfer_grant(authorization) -> None:
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization
    caller = inspect.stack()[1]
    if (type(authorization) is not AutoTransferAuthorization or caller.function != 'start_auto_transfer_live'
            or Path(caller.filename).name != 'desktop_service.py'):
        raise HostSendDenied(_DENIED)
    authorization.require_active()
    with _lock:
        _live_ids.add(id(authorization))


def register_acp_pair_grant(authorization) -> None:
    """Exact GPT→ACP→GPT grant. Not a global/CDP/CLI permission."""
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    caller = inspect.stack()[1]
    ordinary = caller.function == 'start_acp_pair_live' and Path(caller.filename).name == 'desktop_service.py'
    preauthorized = (caller.function == 'bind_next_cursor_task' and Path(caller.filename).name == 'acp_pair.py'
                      and bool(getattr(authorization, '_bound_command', None)))
    if type(authorization) is not AcpPairAuthorization or not (ordinary or preauthorized):
        raise HostSendDenied(_DENIED)
    authorization.require_active()
    with _lock:
        _live_ids.add(id(authorization))


@contextmanager
def bound_submit(authorization, *, payload: str):
    """Bind one live grant to one payload. The adapter consumes it on submit."""
    if not _is_live(authorization):
        raise HostSendDenied(_DENIED)
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    if isinstance(authorization, AnalysisAuthorization):
        authorization.require_payload(str(payload))
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization, AcpPairAuthorization
    if isinstance(authorization, (AutoTransferAuthorization, AcpPairAuthorization)):
        authorization.require_payload(str(payload))
    token = _bound.set(_Binding(authorization, str(payload)))
    try:
        yield
    finally:
        _bound.reset(token)
        if isinstance(authorization, (AutoTransferAuthorization, AcpPairAuthorization)):
            _opened.set(None)


def require_bound_grant() -> None:
    """Fail closed before a side effect when no host bind is active."""
    binding = _bound.get()
    if binding is None or binding.used or not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization, AcpPairAuthorization
    if isinstance(binding.authorization, (AutoTransferAuthorization, AcpPairAuthorization)):
        raise HostSendDenied('Автопередача не разрешает CLI или Project Loop')
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    if isinstance(binding.authorization, AnalysisAuthorization) and binding.authorization.transport != 'chrome':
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
    # Offline analysis consent can exercise host plumbing but NEVER a real adapter.
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    if isinstance(binding.authorization, AnalysisAuthorization) and binding.authorization.transport != 'chrome':
        raise HostSendDenied(_DENIED)
    if binding.payload != str(payload):
        raise HostSendDenied(_DENIED)
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization, AcpPairAuthorization
    if isinstance(binding.authorization, (AutoTransferAuthorization, AcpPairAuthorization)):
        binding.authorization.consume(str(payload), Path(inspect.stack()[1].filename).name)
    binding.used = True
    _opened.set(str(payload))


def mark_acp_pair_submit_open(payload: str) -> None:
    """After AcpPairAuthorization.consume, let Cursor CLI continue without a second consume.

    agent -p calls assert_granted_submit; the ACP pair already consumed with adapter
    acp_pair.py. Replay protection stays: different payload / second open still denied.
    """
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    binding = _bound.get()
    if binding is None or not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)
    if not isinstance(binding.authorization, AcpPairAuthorization):
        raise HostSendDenied(_DENIED)
    if binding.payload != str(payload):
        raise HostSendDenied(_DENIED)
    if 'cursor' not in binding.authorization.consumed:
        raise HostSendDenied(_DENIED)
    binding.used = True
    _opened.set(str(payload))


def submit_already_open(payload: str) -> bool:
    return _opened.get() == str(payload)


def assert_submit_open(payload: str) -> None:
    """Internal send phases stay behind the same permit. Direct calls do not pass."""
    if _opened.get() != str(payload):
        raise HostSendDenied(_DENIED)
    binding = _bound.get()
    from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization, AcpPairAuthorization
    if binding and isinstance(binding.authorization, (AutoTransferAuthorization, AcpPairAuthorization)) and not _is_live(binding.authorization):
        raise HostSendDenied(_DENIED)
    from cli_dispatcher.analysis_authorization import AnalysisAuthorization
    if binding and isinstance(binding.authorization, AnalysisAuthorization):
        if binding.authorization.transport != 'chrome' or not _is_live(binding.authorization):
            raise HostSendDenied(_DENIED)


@contextmanager
def cursor_process_launch(payload, workspace, session_id=None):
    """Serialize the final ACP claim with Stop/state changes through Popen only.

    Normal project providers retain their existing submit gate. ACP additionally
    gets one actual CLI invocation, not an indefinitely reusable 'open' marker.
    """
    if is_automatic_cursor_cli(payload, workspace, session_id):
        from cli_dispatcher.automatic_send_auth import cursor_cli_launch
        manual_permit = _automatic_cli.get()[3]
        # A bound task cannot consume a second authorization, even in mode on.
        _automatic_cli.set(None)
        with cursor_cli_launch(manual_permit) as allowed:
            if not allowed:
                raise HostSendDenied(_DENIED)
            yield
        return
    binding = _bound.get()
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    if not binding or not isinstance(binding.authorization, AcpPairAuthorization):
        yield
        return
    auth = binding.authorization
    # Real engines own an RLock. A small per-auth lock supports legacy adapters
    # without engine.lock and prevents two threads from claiming the same grant.
    if not hasattr(auth, '_launch_lock'):
        with _lock:
            if not hasattr(auth, '_launch_lock'):
                auth._launch_lock = threading.RLock()
    with auth._launch_lock, getattr(auth.engine, 'lock', nullcontext()):
        assert_submit_open(payload)
        auth.claim_cli_launch(payload, workspace)
        yield
