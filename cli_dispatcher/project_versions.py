"""Versioned internal project state. Only fresh sandbox directories are written."""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from cli_dispatcher.desktop_r2 import assert_in_sandbox
from cli_dispatcher.project_context import detect_secrets, _EXCLUDE_DIR_NAMES

_PRIVATE = re.compile(r"^(?:\.env(?:\..*)?|.*\.(?:pem|key|p12|pfx)|credentials(?:\..*)?|id_rsa|id_ed25519)$",re.I)


def git(project, *args):
    return subprocess.run(["git","--no-optional-locks","-c","core.fsmonitor=false",*args],
        cwd=project, check=True, capture_output=True, timeout=60, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout


def workspace_manifest(project: Path) -> dict[str,str]:
    project=Path(project).resolve()
    if git(project,"ls-files","--unmerged","-z"):
        raise ValueError("В копии есть незавершённый конфликт. Принятую версию не меняю.")
    tracked=set(os.fsdecode(x) for x in git(project,"ls-files","--cached","-z").split(b"\0") if x)
    other=set(os.fsdecode(x) for x in git(project,"ls-files","--others","--exclude-standard","-z").split(b"\0") if x)
    manifest={}
    for name in sorted(tracked | other):
        rel=Path(name)
        if rel.is_absolute() or ".." in rel.parts or ".git" in rel.parts:
            raise ValueError("Небезопасный путь в рабочей копии")
        if any(_PRIVATE.fullmatch(part) and part.lower() not in (".env.example", ".env.sample", ".env.template") for part in rel.parts):
            raise ValueError("В копии есть приватный файл; версию не сохраняю: "+name)
        if name not in tracked and (any(p in _EXCLUDE_DIR_NAMES for p in rel.parts) or name.endswith((".pyc",".pyo"))):
            continue
        path=project/rel
        for part in (path,*path.parents):
            if part==project: break
            if part.is_symlink() or part.is_junction():
                raise ValueError("Ссылки в сохраняемой версии не разрешены: "+name)
        if not path.exists(): continue # deleted tracked file must stay deleted
        if not path.is_file():
            raise ValueError("Неподдерживаемый файл версии: "+name)
        data=path.read_bytes()
        if b"\0" not in data[:8192]:
            try: text=data.decode("utf8")
            except UnicodeDecodeError: text=""
            if detect_secrets(text):
                raise ValueError("В файле обнаружены секретоподобные данные: "+name)
        manifest[name]=hashlib.sha256(data).hexdigest()
    return manifest


def manifest_digest(manifest):
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,ensure_ascii=True).encode()).hexdigest()


def snapshot_workspace(project: Path, sandbox_root: Path, *, accepted=False):
    root=Path(sandbox_root).resolve()
    project=assert_in_sandbox(Path(project),root)
    if project==root or not project.is_relative_to(root/"projects"):
        raise ValueError("Снимок разрешён только из рабочей копии Bridge")
    manifest=workspace_manifest(project)
    folder=root/("versions" if accepted else "projects")
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or folder.is_junction() or folder.resolve().parent!=root:
        raise ValueError("Каталог версий выходит за sandbox")
    dest=folder/(("version_" if accepted else "task_")+uuid.uuid4().hex)
    dest.mkdir() # never overwrite an existing copy
    for name,digest in manifest.items():
        target=dest/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(project/name,target)
        if hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
            raise ValueError("Файлы менялись во время сохранения. Прежняя версия сохранена.")
    if workspace_manifest(project)!=manifest:
        raise ValueError("Рабочая копия изменилась во время сохранения")
    git(dest,"init")
    git(dest,"add","--all")
    git(dest,"-c","core.hooksPath="+str(root/"no-hooks"),"-c","user.name=Bridge snapshot",
        "-c","user.email=bridge@localhost","commit","--allow-empty","-m","Internal project snapshot")
    revision=git(dest,"rev-parse","HEAD").decode().strip()
    return dest,dict(path=str(dest),revision=revision,manifest_digest=manifest_digest(manifest))


def fork_accepted(version: dict, sandbox_root: Path):
    root=Path(sandbox_root).resolve()
    base=assert_in_sandbox(Path(version["path"]),root)
    if not base.is_relative_to(root/"versions"):
        raise ValueError("Принятая версия находится вне каталога версий Bridge")
    revision=git(base,"rev-parse","HEAD").decode().strip()
    if revision!=version["revision"] or git(base,"status","--porcelain","--untracked-files=all","--ignored"):
        raise ValueError("Принятая версия была изменена. Возврат к оригиналу автоматически запрещён.")
    if manifest_digest(workspace_manifest(base))!=version["manifest_digest"]:
        raise ValueError("Содержимое принятой версии не совпадает с сохранённым")
    # clone only a verified clean accepted snapshot, never a task's mutable WIP
    dest=root/"projects"/("task_"+uuid.uuid4().hex)
    git(root,"clone","--no-hardlinks","--",str(base),str(dest))
    git(dest,"remote","remove","origin")
    if manifest_digest(workspace_manifest(dest))!=version["manifest_digest"]:
        raise ValueError("Копия принятой версии не прошла проверку")
    return dest
