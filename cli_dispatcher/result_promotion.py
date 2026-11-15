"""Owner-confirmed file promotion. No model calls, git writes or automatic retry."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import time
import uuid
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.project_versions import git, workspace_manifest, manifest_digest, _PRIVATE
from cli_dispatcher.project_context import _path_in_allowlist, _is_ephemeral_rel


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_path(root, name):
    rel=PurePosixPath(name)
    devices={'CON','PRN','AUX','NUL'}|{f'{prefix}{i}' for prefix in ('COM','LPT') for i in range(1,10)}
    if not name or rel.is_absolute() or any(p in ('','..','.') or ':' in p or '\\' in p or '\0' in p or p.endswith((' ','.')) or p.split('.')[0].upper() in devices for p in rel.parts):
        raise ValueError('Небезопасный путь переноса: '+name)
    if any(_PRIVATE.fullmatch(p) for p in rel.parts) or _is_ephemeral_rel(name):
        raise ValueError('Секреты и runtime не переносятся: '+name)
    root=Path(root)
    for part in (root,*root.parents):
        if part.is_symlink() or part.is_junction():raise ValueError('Ссылка в пути проекта: '+str(part))
    target=root/Path(*rel.parts)
    for part in (target,*target.parents):
        if part==root:break
        if part.is_symlink() or part.is_junction():raise ValueError('Ссылка вместо файла/папки: '+name)
    if not target.resolve().is_relative_to(root.resolve()):raise ValueError('Выход за проект')
    if target.exists() and (not target.is_file() or target.stat().st_nlink>1):
        raise ValueError('Неподдерживаемый файл или hardlink: '+name)
    return target


def read(root,name):
    p=file_path(root,name)
    if not p.exists():return None
    if p.stat().st_size>20_000_000:raise ValueError('Слишком большой файл: '+name)
    return p.read_bytes()


def checksum(data):
    return None if data is None else sha(data)


def staged_guard(original,changes):
    if not (Path(original)/'.git').exists():return
    paths={os.fsdecode(n) for n in git(original,'diff','--cached','--name-only','-z').split(b'\0') if n}
    if paths.intersection(e['path'] for e in changes):raise ValueError('В затрагиваемых файлах появились staged-правки оригинала')


def replace(root,name,data,mode=None):
    p=file_path(root,name)
    if data is None:
        if p.exists():p.unlink()
        return
    p.parent.mkdir(parents=True,exist_ok=True)
    # Recheck parent links immediately before writing.
    p=file_path(root,name)
    with tempfile.NamedTemporaryFile(dir=p.parent,prefix='.bridge-',delete=False) as f:
        f.write(data);f.flush();os.fsync(f.fileno());temp=Path(f.name)
    if mode is not None:os.chmod(temp,mode)
    os.replace(temp,p)


class ResultPromotion:
    def __init__(self,data_dir):
        self.root=Path(data_dir)/'result_promotions'
        self.preview=None

    def _records(self):
        if not self.root.exists():return []
        file_path(self.root,'BRIDGE_PATH_PROBE')
        rows=[]
        for f in self.root.glob('*/record.json'):
            uuid.UUID(f.parent.name)
            if f.is_symlink() or f.parent.is_symlink() or f.parent.is_junction():raise ValueError('Небезопасная резервная копия')
            row=json.loads(f.read_text('utf-8'))
            if row.get('id')!=f.parent.name or row.get('backup')!=str(f.parent) or not isinstance(row.get('changes'),list):
                raise ValueError('Повреждена запись переноса. Автоматический сброс запрещён.')
            row['_path']=str(f);rows.append(row)
        return sorted(rows,key=lambda r:r['created_at'])

    def status(self,task_id):
        rows=[r for r in self._records() if r['task_id']==task_id]
        if not rows:return None
        r=rows[-1]
        return {k:r.get(k) for k in ('id','state','message','original','created_at','checks','backup')}

    def _save(self,r):
        write_state(self.root/r['id']/'record.json',json.dumps(r,ensure_ascii=False,indent=2))

    def _pending(self,original):
        if any(r['original']==str(original) and r['state'] in ('preparing','applying','checking','interrupted','rolling_back') for r in self._records()):
            raise ValueError('Прежний перенос не завершён. Сначала проверьте его и выполните откат.')

    def prepare(self,task_id,project,original,artifact,allowed,test_cmd):
        self.preview=None;project=Path(project).resolve();original=Path(original)
        if not original.is_absolute() or not original.is_dir() or original.resolve()==project or project.is_relative_to(original.resolve()) or original.resolve().is_relative_to(project):
            raise ValueError('Не подтверждена отдельная исходная папка проекта')
        original=original.absolute();file_path(original,'BRIDGE_PATH_PROBE')
        self._pending(original)
        current=workspace_manifest(project)
        if artifact.get('result_manifest') and artifact['result_manifest']!=manifest_digest(current):
            raise ValueError('Копия изменена после проверки задачи. Перенос запрещён.')
        baseline=artifact.get('baseline')
        if not isinstance(baseline,dict) or not isinstance(baseline.get('dirty'),list):
            raise ValueError('У задачи нет исходной карты защищённых файлов; перенос недоказуем')
        revision=baseline.get('head_revision') or git(project,'rev-parse','HEAD').decode().strip()
        if not baseline.get('head_revision'):
            # Older records: prove the frozen copy HEAD exists in the original repo.
            try:git(original,'cat-file','-e',revision+'^{commit}')
            except Exception:raise ValueError('Старая задача без проверяемой исходной версии. Нужна новая задача с baseline.')
        entries={}
        for entry in git(project,'ls-tree','-r','-z',revision).split(b'\0'):
            if not entry:continue
            meta,name=entry.split(b'\t',1);mode,kind,blob=meta.decode().split();name=os.fsdecode(name)
            if kind!='blob' or mode not in ('100644','100755'):raise ValueError('Ссылки/submodule в baseline не поддерживаются')
            entries[name]=(blob,mode)
        # A later task can be based on an internally accepted snapshot, which
        # the original has never received. Do not cherry-pick its dependent
        # last edit while silently omitting earlier accepted files.
        shared_revision=False
        if (original/'.git').exists():
            try:git(original,'cat-file','-e',revision+'^{commit}');shared_revision=True
            except Exception:pass
        if not shared_revision:
            for name,(blob,_) in entries.items():
                if name in baseline['dirty']:continue
                base=git(project,'cat-file','blob',blob);actual=read(original,name)
                if actual!=base and (actual is None or b'\0' in actual or b'\0' in base or actual.replace(b'\r\n',b'\n')!=base.replace(b'\r\n',b'\n')):
                    raise ValueError('Основа принятой копии ещё не применена к оригиналу: '+name+'. Сначала перенесите предыдущий результат.')
        changes=[]
        protected=set(baseline['dirty'])
        staged=set()
        if (original/'.git').exists():
            staged={os.fsdecode(n) for n in git(original,'diff','--cached','--name-only','-z').split(b'\0') if n}
        for name in sorted(set(entries)|set(current)):
            if name in protected:continue
            before=git(project,'cat-file','blob',entries[name][0]) if name in entries else None
            if checksum(before)==current.get(name):continue
            after=read(project,name) if name in current else None
            if before==after:continue
            file_path(original,name)
            if not _path_in_allowlist(name,allowed):raise ValueError('Изменение вне разрешённых файлов: '+name)
            if name in staged:raise ValueError('В оригинале есть staged-правки этого файла: '+name)
            actual=read(original,name)
            if actual==after:continue  # Already present; no backup/overwrite needed.
            if actual!=before:
                # Git blobs use LF even when the original editor wrote CRLF.
                # Accept only this reversible representation difference, never
                # trim/collapse whitespace or resolve a code conflict.
                if actual is None or before is None or b'\0' in actual or b'\0' in before or actual.replace(b'\r\n',b'\n')!=before.replace(b'\r\n',b'\n'):
                    raise ValueError('Конфликт: оригинал изменён после создания копии — '+name)
                before=actual
            changes.append(dict(path=name,before=checksum(before),after=checksum(after),
                action='добавить' if before is None else 'удалить' if after is None else 'изменить',
                mode=stat.S_IMODE((original/name).stat().st_mode) if actual is not None else (0o755 if entries.get(name,('',''))[1]=='100755' else 0o644)))
        if not changes:raise ValueError('Нет изменений задачи для переноса: они уже применены или отсутствуют')
        if len(changes)>500:raise ValueError('Перенос более 500 файлов требует отдельного разбора')
        names=[c['path'].casefold() for c in changes]
        if len(set(names))!=len(names):raise ValueError('Коллизия имён файлов')
        public=dict(preview_id=uuid.uuid4().hex,task_id=task_id,original=str(original),project=str(project),
            changes=changes,test_cmd=test_cmd,kind='apply')
        self.preview=dict(public=public,manifest=manifest_digest(current),expires=time.monotonic()+300)
        return public

    def _take(self,preview_id,consent,task_id,original):
        p=self.preview
        if consent is not True or not p or p['public']['preview_id']!=preview_id or p['public']['task_id']!=task_id or p['public']['original']!=str(original) or time.monotonic()>p['expires']:
            raise ValueError('Нужно новое подтверждение точного предварительного просмотра')
        self.preview=None
        return p

    def apply(self,preview_id,consent,task_id,original,check,stopped):
        p=self._take(preview_id,consent,task_id,original);plan=p['public']
        if plan['kind']!='apply':raise ValueError('Не тот вид подтверждения')
        original=Path(original);project=Path(plan['project'])
        file_path(self.root,'BRIDGE_PATH_PROBE')
        self.root.mkdir(parents=True,exist_ok=True)
        with InstanceLock(self.root/'locks'/sha(str(original).casefold().encode())):
            self._pending(original)
            staged_guard(original,plan['changes'])
            if manifest_digest(workspace_manifest(project))!=p['manifest']:raise ValueError('Результат изменился после preview')
            for e in plan['changes']:
                if checksum(read(original,e['path']))!=e['before']:raise ValueError('Оригинал изменился после preview: '+e['path'])
            rid=str(uuid.uuid4());folder=self.root/rid;folder.mkdir()
            r=dict(id=rid,task_id=task_id,created_at=time.time(),original=str(original),project=str(project),
                changes=plan['changes'],state='preparing',message='Сохранение резервной копии',backup=str(folder),test_cmd=plan['test_cmd'])
            # Persist every preimage/postimage before the first original write.
            for i,e in enumerate(r['changes']):
                for which,root in (('before',original),('after',project)):
                    data=read(root,e['path'])
                    if checksum(data)!=e[which]:raise ValueError('Файл изменился при сохранении: '+e['path'])
                    if data is not None:
                        with (folder/f'{i}.{which}').open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            self._save(r)
            try:
                if stopped():raise ValueError('Остановлено до переноса')
                baseline=check(original)
                if stopped() or baseline.stopped or baseline.skipped:raise ValueError('Исходная проверка прервана или недоступна; файлы не перенесены')
                staged_guard(original,r['changes'])
                for e in r['changes']:
                    if checksum(read(original,e['path']))!=e['before']:raise ValueError('Файл изменился во время проверки: '+e['path'])
                r.update(state='applying',message='Перенос файлов');self._save(r)
                for i,e in enumerate(r['changes']):
                    if stopped():raise ValueError('Остановлено; нужен проверенный откат')
                    if checksum(read(original,e['path']))!=e['before']:raise ValueError('Конфликт во время переноса: '+e['path'])
                    data=(folder/f'{i}.after').read_bytes() if e['after'] is not None else None
                    if checksum(data)!=e['after']:raise ValueError('Повреждён снимок результата')
                    replace(original,e['path'],data,e['mode'])
                r.update(state='checking',message='Проверка основного проекта');self._save(r)
                result=check(original)
                from cli_dispatcher.check_baseline import classify_failures,build_failure_set
                before=build_failure_set(baseline.stdout,baseline.stderr,baseline.exit_code)
                after=build_failure_set(result.stdout,result.stderr,result.exit_code)
                verdict=classify_failures(before.keys,after)
                intact=all(checksum(read(original,e['path']))==e['after'] for e in r['changes'])
                passed=not stopped() and not result.stopped and not result.skipped and not baseline.stopped and not baseline.skipped and verdict.task_related_passed and intact
                r.update(state='applied' if passed else 'check_failed',
                    message='Применено. Новых ошибок проверки нет.' if passed else 'Файлы перенесены, но проверка не пройдена. Доступен откат.',
                    checks=dict(exit_code=result.exit_code,new=sorted(verdict.new),baseline=sorted(before.keys),
                        stdout=result.stdout[-12000:],stderr=result.stderr[-4000:]))
                self._save(r)
            except Exception as exc:
                r.update(state='interrupted',message='Перенос прерван: '+str(exc)+'. Проверьте файлы и выполните откат.');self._save(r)
            return self.status(task_id)

    def prepare_rollback(self,task_id,original):
        self.preview=None
        rows=[r for r in self._records() if r['task_id']==task_id and r['original']==str(original)]
        if not rows:raise ValueError('Нет сохранённого переноса')
        r=rows[-1]
        if r['state']=='rolled_back':raise ValueError('Этот перенос уже отменён')
        if any(other['original']==str(original) and other['created_at']>r['created_at'] and other['state']!='rolled_back' for other in self._records()):
            raise ValueError('Сначала отмените более поздние переносы этого проекта')
        for e in r['changes']:
            if checksum(read(original,e['path'])) not in (e['before'],e['after']):raise ValueError('После переноса появились новые правки. Автооткат запрещён: '+e['path'])
        public=dict(preview_id=uuid.uuid4().hex,task_id=task_id,original=str(original),changes=r['changes'],kind='rollback')
        self.preview=dict(public=public,record=r,expires=time.monotonic()+300)
        return public

    def rollback(self,preview_id,consent,task_id,original,stopped):
        p=self._take(preview_id,consent,task_id,original)
        if p['public']['kind']!='rollback':raise ValueError('Не тот вид подтверждения')
        r=p['record'];folder=Path(r['backup'])
        if folder!=self.root/r['id']:raise ValueError('Неверная папка backup')
        with InstanceLock(self.root/'locks'/sha(str(original).casefold().encode())):
            latest=next((row for row in self._records() if row['id']==r['id']),None)
            if latest!=r:raise ValueError('Состояние переноса изменилось после preview отката')
            if any(other['original']==str(original) and other['created_at']>r['created_at'] and other['state']!='rolled_back' for other in self._records()):
                raise ValueError('Появился более поздний перенос. Обновите проверку.')
            for i,e in enumerate(r['changes']):
                data=(folder/f'{i}.before').read_bytes() if e['before'] is not None else None
                if checksum(data)!=e['before']:raise ValueError('Повреждена резервная копия')
                if checksum(read(original,e['path'])) not in (e['before'],e['after']):raise ValueError('Файл изменился после preview отката: '+e['path'])
            r.update(state='rolling_back',message='Откат файлов');self._save(r)
            try:
                for i,e in reversed(list(enumerate(r['changes']))):
                    if stopped():raise ValueError('Stop во время отката')
                    current=checksum(read(original,e['path']))
                    if current==e['before']:continue
                    if current!=e['after']:raise ValueError('Новая правка: '+e['path'])
                    replace(original,e['path'],(folder/f'{i}.before').read_bytes() if e['before'] is not None else None,e['mode'])
                r.update(state='rolled_back',message='Перенос отменён. Исходные файлы восстановлены.')
            except Exception as exc:r.update(state='interrupted',message='Откат прерван: '+str(exc))
            self._save(r)
        return self.status(task_id)
