"""Validate the proposed human plan; unstructured/expanded scope never executes."""
from pathlib import PurePosixPath
import os
from cli_dispatcher.project_context import _path_in_allowlist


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
