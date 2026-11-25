"""Keep a CDP page responsive without activating any native window or tab.

Focus emulation is renderer-local, not SetForegroundWindow/bringToFront. Nested
calls share one lease so an inner read cannot release an active send's emulation.
"""
from contextlib import contextmanager
import logging
import sys
import threading

_log = logging.getLogger(__name__)
_init_lock = threading.Lock()


@contextmanager
def background_page(cdp, *, timeout=None):
    call_options = {} if timeout is None else {'timeout': timeout}
    with _init_lock:
        lock = getattr(cdp, '_bridge_background_lock', None)
        if lock is None:
            lock = cdp._bridge_background_lock = threading.RLock()
    with lock:
        depth = getattr(cdp, '_bridge_background_depth', 0)
        if depth == 0:
            try:
                cdp.call('Emulation.setFocusEmulationEnabled', {'enabled': True}, **call_options)
            except Exception:
                # A lost CDP response must not cause a retry of the operation.
                try:
                    cdp.call('Emulation.setFocusEmulationEnabled', {'enabled': False}, **call_options)
                except Exception:
                    pass
                raise
        cdp._bridge_background_depth = depth + 1
        try:
            yield
        finally:
            cdp._bridge_background_depth -= 1
            if cdp._bridge_background_depth == 0:
                pending_error = sys.exc_info()[0] is not None
                try:
                    cdp.call('Emulation.setFocusEmulationEnabled', {'enabled': False}, **call_options)
                except Exception:
                    if not pending_error:
                        raise
                    _log.warning('Could not release background emulation after a failed operation')
