"""Stages require evidence of completed operations, never an ordinal position."""
STAGE_DEFS = [
    {'id': 'gpt_plan', 'title': 'GPT изучает и планирует'},
    {'id': 'cursor_exec', 'title': 'Cursor выполняет изменения'},
    {'id': 'host_check', 'title': 'Host проверяет результат'},
    {'id': 'gpt_review', 'title': 'GPT принимает решение'},
    {'id': 'done', 'title': 'Завершено или нужно действие'},
]
_PHASE_TO_STAGE = {'coordinator': 'gpt_plan', 'executor': 'cursor_exec',
                   'host_tests': 'host_check', 'review': 'gpt_review', 'awaiting_plan':'gpt_plan'}


def stage_id_for_phase(phase):
    return _PHASE_TO_STAGE.get(phase, 'unknown')


def build_stage_rows(*, phase=None, state=None, history=None, reason=None, error=None,
                     executor_count=0, last_checks_passed=None):
    terminal = state in ('complete', 'done', 'needs_user', 'stopped', 'failed', 'error')
    results, operations = {}, {}
    reviewed = False
    for h in history or []:
        if h.get('event') == 'pending':
            ph = h.get('phase')
            sid = 'gpt_review' if ph == 'coordinator' and reviewed else stage_id_for_phase(ph)
            operations[h.get('operation_id')] = sid
            results[sid] = 'blocked' if terminal else 'active'
            if ph == 'host_tests':
                reviewed = True
        elif h.get('event') == 'finish_pending':
            sid = operations.get(h.get('operation_id'))
            if sid:
                results[sid] = 'done' if h.get('outcome') == 'ok' else 'blocked'
    if not terminal and phase in _PHASE_TO_STAGE:
        sid = 'gpt_review' if phase == 'coordinator' and reviewed else stage_id_for_phase(phase)
        results[sid] = 'active'
    if 'host_check' not in results and last_checks_passed is not None:
        results['host_check'] = 'done' if last_checks_passed else 'blocked'
    results['done'] = 'done' if state in ('complete', 'done') else ('blocked' if terminal else 'pending')
    return [dict(s, status=results.get(s['id'], 'pending'),
                 details=(reason or error or '') if s['id']=='done' else '') for s in STAGE_DEFS]


STATUS_LABEL = {'pending': 'ожидает', 'active': 'сейчас', 'done': 'готово', 'blocked': 'нужно действие'}
