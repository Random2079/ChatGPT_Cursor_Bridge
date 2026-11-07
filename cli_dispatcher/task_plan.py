"""Validate the proposed human plan; unstructured/expanded scope never executes."""
from pathlib import Path, PurePosixPath
import os
import subprocess
from cli_dispatcher.project_context import (
    _is_ephemeral_rel,
    _normalize_rel,
    _path_in_allowlist,
    bridge_service_outputs,
    git_status_paths,
)

# The model's change_size is not a grant. Automatic continuation stays inside
# these host limits; anything larger, binary, or unmeasurable needs the owner.
AUTO_MAX_FILES = 5
AUTO_MAX_DIFF_LINES = 200
AUTO_MAX_DIFF_BYTES = 20_000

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


def _explicit_plan_file(path: str) -> bool:
    rel = _normalize_rel(path)
    if not rel or rel in {'.', '*', '**'} or rel.endswith('/') or '*' in rel:
        return False
    parts = PurePosixPath(rel).parts
    return bool(parts) and '..' not in parts and not PurePosixPath(rel).is_absolute()


def host_plan_verdict(raw, *, approved_files, files, change_size, allowed_paths=None,
                      dirty_paths=(), work_copy=None, source_origin=None, grant_project=None):
    """Return None when the existing user grant covers this plan.

    ``requires_approval`` and ``change_size=small`` are not evidence. False does
    not authorize, and the model cannot grant permission to itself. The host
    allows automatic continuation only for an explicit file list inside the
    grant, the disposable copy, and AUTO_MAX_FILES. Unknown size or risk stops
    for one owner decision. The real diff is measured again after Cursor runs.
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
    if allowed_paths is None:
        return 'Host не проверил границы плана. Слова модели не разрешают запуск.'
    if not isinstance(files, (list, tuple)) or len(files) > AUTO_MAX_FILES:
        return 'План шире консервативного предела host. Нужно решение владельца.'
    allow = list(allowed_paths)
    protected = {_normalize_rel(p) for p in dirty_paths or () if str(p).strip()}
    for rel in files:
        norm = _normalize_rel(str(rel))
        if not _explicit_plan_file(norm) or not _path_in_allowlist(norm, allow):
            return 'План выходит за границы, которые host может проверить. Нужно решение владельца.'
        if norm in protected or any(norm.startswith(d + '/') or d.startswith(norm + '/') for d in protected):
            return 'План затрагивает защищённые незакоммиченные файлы. Нужно решение владельца.'
    if approved_files and not set(files) <= set(approved_files):
        return 'План расширяет разрешённые действия. Нужно новое решение владельца.'
    if work_copy and grant_project:
        if str(Path(work_copy).resolve()) != str(Path(grant_project).resolve()):
            return 'План относится к другой рабочей копии. Нужно решение владельца.'
    if work_copy and source_origin:
        if str(Path(work_copy).resolve()) == str(Path(source_origin).resolve()):
            return 'Оригинальный проект менять нельзя. Нужно решение владельца.'
    return None


def _unmeasured(reason='Размер изменения нельзя проверить. Нужно решение владельца.'):
    return reason


def host_actual_change_verdict(root, *, allowed_paths, baseline) -> str | None:
    """Measure the work copy after Cursor. Do not accept an unknown or oversized diff."""
    root = Path(root)
    try:
        dirty = [_normalize_rel(p) for p in git_status_paths(root)]
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return _unmeasured()
    protected = {_normalize_rel(p) for p in (baseline or {}).get('dirty') or ()}
    ignored = bridge_service_outputs(root)
    changed = [rel for rel in dirty if rel not in protected and rel not in ignored and not _is_ephemeral_rel(rel)]
    outside = [rel for rel in changed if not _path_in_allowlist(rel, allowed_paths)]
    if outside:
        return 'Cursor изменил файл вне разрешённой области. Результат не принят: ' + ', '.join(outside[:8])
    if len(changed) > AUTO_MAX_FILES:
        return 'Фактическое изменение больше консервативного предела host. Нужно решение владельца.'
    try:
        proc = subprocess.run(
            ['git', 'diff', '--numstat', 'HEAD'],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        diff_proc = subprocess.run(
            ['git', 'diff', 'HEAD'],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return _unmeasured()
    if proc.returncode != 0 or diff_proc.returncode != 0:
        return _unmeasured()
    total_lines = 0
    seen = set()
    for line in (proc.stdout or '').splitlines():
        parts = line.split('\t')
        if len(parts) < 3 or '=>' in parts[2]:
            return _unmeasured()
        rel = _normalize_rel(parts[2].strip().strip('"'))
        if rel in protected or rel in ignored or _is_ephemeral_rel(rel):
            continue
        if parts[0] == '-' or parts[1] == '-':
            return _unmeasured()
        try:
            total_lines += int(parts[0]) + int(parts[1])
        except ValueError:
            return _unmeasured()
        seen.add(rel)
    total_bytes = len((diff_proc.stdout or '').encode('utf-8', 'replace'))
    for rel in changed:
        if rel in seen:
            continue
        path = root / rel
        if not path.is_file() or path.is_symlink():
            return _unmeasured()
        try:
            data = path.read_bytes()
        except OSError:
            return _unmeasured()
        if b'\x00' in data:
            return _unmeasured()
        total_bytes += len(data)
        total_lines += data.count(b'\n') + (0 if not data or data.endswith(b'\n') else 1)
    if total_lines > AUTO_MAX_DIFF_LINES or total_bytes > AUTO_MAX_DIFF_BYTES:
        return 'Фактическое изменение больше консервативного предела host. Нужно решение владельца.'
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
