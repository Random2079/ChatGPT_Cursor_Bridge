"""Validate the proposed human plan; unstructured/expanded scope never executes."""
from pathlib import PurePosixPath
import os
from cli_dispatcher.project_context import _normalize_rel, _path_in_allowlist

# Fields the host knows how to check. Anything else is not assumed safe.
_PLAN_FIELDS = frozenset({
    'summary', 'steps', 'files', 'change_size', 'requires_approval',
    'purpose', 'expected_result', 'risks', 'operations',
})
# A model must not be able to grant, arm, or approve itself through the plan.
_SELF_GRANT_FIELDS = frozenset({
    'approved', 'approval', 'consent', 'grant', 'authorize', 'authorized',
    'self_approved', 'permission', 'host_approved', 'arm', 'live_send',
})
_SAFE_OPERATIONS = frozenset({'edit'})


def scope_key(paths):
    return tuple(sorted(_normalize_rel(str(p)) for p in paths or [] if str(p).strip()))


def host_plan_verdict(raw, *, approved_files, files, change_size):
    """Return None when the existing user grant covers this plan.

    ``requires_approval`` is not evidence. False does not authorize, and the
    model cannot grant permission to itself. Unknown or dangerous actions stop
    for one owner decision instead of being guessed safe.
    """
    if not isinstance(raw, dict):
        return 'GPT не прислал структурированный план. Нужно решение владельца.'
    keys = set(raw)
    if keys & _SELF_GRANT_FIELDS:
        return 'Модель не может выдать разрешение себе. Нужно решение владельца.'
    if keys - _PLAN_FIELDS:
        return 'В плане есть поле, которое host не может проверить. Нужно решение владельца.'
    if 'operations' in raw:
        reason = _operation_verdict(raw.get('operations'), files)
        if reason:
            return reason
    if change_size != 'small':
        return 'Крупное изменение плана. Нужно новое решение владельца.'
    if approved_files and not set(files) <= set(approved_files):
        return 'План расширяет разрешённые действия. Нужно новое решение владельца.'
    return None


def _operation_verdict(operations, files):
    if not isinstance(operations, list):
        return 'План содержит действие, которое host не может проверить. Нужно решение владельца.'
    allowed = set(files)
    for op in operations:
        if not isinstance(op, dict) or set(op) - {'op', 'path'}:
            return 'План содержит действие, которое host не может проверить. Нужно решение владельца.'
        if op.get('op') not in _SAFE_OPERATIONS or op.get('path') not in allowed:
            return 'План содержит опасное действие. Нужно решение владельца.'
    return None


def validate_plan(plan, *, allowed_paths, dirty_paths):
    if not isinstance(plan, dict):
        raise ValueError('GPT не прислал структурированный план. Изменения не запускались.')
    summary, steps, files = plan.get('summary'), plan.get('steps'), plan.get('files')
    if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= 1500:
        raise ValueError('В плане нет краткого описания')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 15 or any(
            not isinstance(s,str) or not 1 <= len(s.strip()) <= 1500 for s in steps):
        raise ValueError('Некорректные шаги плана')
    if not isinstance(files, list) or not 1 <= len(files) <= 100:
        raise ValueError('В плане не указаны файлы')
    clean = []
    for value in files:
        if not isinstance(value,str):
            raise ValueError('Некорректный путь в плане')
        f = value.replace('\\','/').strip()
        p = PurePosixPath(f)
        if not f or f=='.' or p.is_absolute() or '..' in p.parts or ':' in f or p.name.lower().startswith('.env') or '.git' in [v.lower() for v in p.parts]:
            raise ValueError('Недопустимый путь в плане')
        if not _path_in_allowlist(f,allowed_paths):
            raise ValueError('План выходит за разрешённые файлы. Подготовьте новый контекст.')
        folded = os.path.normcase(f).replace('\\','/')
        protected = [os.path.normcase(d).replace('\\','/') for d in dirty_paths]
        if any(folded==d or folded.startswith(d+'/') or d.startswith(folded+'/') for d in protected):
            raise ValueError('План затрагивает защищённые незакоммиченные файлы')
        clean.append(f)
    if plan.get('change_size') not in ('small','large') or not isinstance(plan.get('requires_approval'),bool):
        raise ValueError('GPT не указал необходимость одобрения плана')
    extra={}
    for key in ('purpose','expected_result'):
        value=plan.get(key)
        if value is not None:
            if not isinstance(value,str) or len(value)>2000:raise ValueError('Некорректное пояснение плана')
            extra[key]=value
    risks=plan.get('risks',[])
    if not isinstance(risks,list) or len(risks)>10 or any(not isinstance(v,str) or len(v)>1000 for v in risks):
        raise ValueError('Некорректные риски плана')
    extra['risks']=risks
    return dict(**extra,summary=summary.strip(),steps=[s.strip() for s in steps],files=sorted(set(clean)),
                change_size=plan['change_size'],requires_approval=plan['requires_approval'])
