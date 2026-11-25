"""In-memory, monotonic connection diagnostics. Never grants or persisted state."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import time
import uuid
import json
from datetime import datetime, timezone

_current=ContextVar('bridge_connection_trace',default=None)


@contextmanager
def stage(name):
    trace=_current.get();start=time.monotonic()
    outer=trace is not None and name not in trace.setdefault('_active',set())
    if outer:trace['_active'].add(name)
    if outer:
        trace.setdefault('counts', {})[name]=trace.setdefault('counts', {}).get(name,0)+1
    try:
        yield
    except Exception as exc:
        if trace is not None:
            trace.setdefault('failure_stage',name)
            trace.setdefault('exception_type',type(exc).__name__)
        raise
    finally:
        if outer:
            trace['_active'].discard(name)
            trace['stages'][name]=trace['stages'].get(name,0)+time.monotonic()-start


@contextmanager
def measured_lock(lock):
    with stage('lock_wait'):
        lock.acquire()
    try:yield
    finally:lock.release()


def connection_trace(fn):
    @wraps(fn)
    def run(self,*args,**kwargs):
        trace=dict(id=uuid.uuid4().hex,started=time.monotonic(),stages={},outcome='error')
        token=_current.set(trace)
        try:
            result=fn(self,*args,**kwargs)
            if isinstance(result, dict) and hasattr(self, '_annotate_cursor'):
                result=self._annotate_cursor(result)
            connected=bool(result.get('confirmed_gpt_pin') and not result.get('error'))
            ready=connected and not result.get('baseline_required') and result.get('observer_ready',result.get('source_ready') or result.get('observing'))
            trace['outcome']='ready' if ready else 'connected' if connected else 'blocked'
            note=result.get('observation_note')
            note=note if isinstance(note,dict) else {}
            trace['reason_code']=note.get('code') or result.get('ordering_status') or result.get('connection_error_domain') or 'unavailable'
            trace['checks']={
                'pin_confirmed':bool(result.get('confirmed_gpt_pin')),
                'boundary_proven':result.get('gpt_boundary_found', result.get('ordering_status') in ('idle','ready')),
                'observer_ready':result.get('observer_ready') is True,
                'cursor_cli_found':result.get('cursor_cli_found'),
            }
            trace.update(gpt_pin=result.get('confirmed_gpt_pin'),gpt_target_id=result.get('opened_gpt_target_id'))
            return dict(result,connection_timing=public_trace(trace))
        finally:
            trace['backend_seconds']=time.monotonic()-trace['started']
            trace['recorded_at']=datetime.now(timezone.utc).isoformat()
            self._connection_trace=trace
            directory=getattr(self,'data_dir',None)
            if directory is not None:
                try:
                    from pathlib import Path
                    path=Path(directory)/'connection_diagnostic.json'
                    # Only structured diagnostics; never exception text or page content.
                    path.write_text(json.dumps(public_trace(trace),ensure_ascii=False,indent=2),encoding='utf8')
                except OSError:
                    trace['diagnostic_write_failed']=True
            _current.reset(token)
    return run


def public_trace(trace):
    if not trace:return None
    return dict(recorded_at=trace.get('recorded_at'),reason_code=trace.get('reason_code'),
        failure_stage=trace.get('failure_stage'),exception_type=trace.get('exception_type'),
        counts=dict(trace.get('counts',{})),checks=dict(trace.get('checks',{})),id=trace['id'],stages=dict(trace['stages']),outcome=trace['outcome'],
        gpt_pin=trace.get('gpt_pin'),gpt_target_id=trace.get('gpt_target_id'),
        backend_seconds=trace.get('backend_seconds',time.monotonic()-trace['started']),
        ui_ready_seconds=trace.get('ui_ready_seconds'))


def measured(name):
    def decorate(fn):
        @wraps(fn)
        def run(*args,**kwargs):
            with stage(name):return fn(*args,**kwargs)
        return run
    return decorate


def elapsed(name,started):
    trace=_current.get()
    if trace is not None:trace['stages'][name]=time.monotonic()-started
