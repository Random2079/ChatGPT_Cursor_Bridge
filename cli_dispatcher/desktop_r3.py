"""R3: register local projects as disposable sandbox copies (no write to originals).

Uses the EXISTING DesktopService + ProjectLoopRunner. Keeps R2 hello path.
Live Send stays DISARMED unless separately armed. No second runner.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from cli_dispatcher.desktop_r2 import (
    DEFAULT_PIN_HINT,
    assert_in_sandbox,
    ensure_sandbox_root,
    hello_command,
    load_or_create_hello,
    make_r2_service,
)
from cli_dispatcher.project_loop import validate_approved_test_cmd

R3_KIND_HELLO = "hello"
R3_KIND_COPY = "disposable_copy"
_SECRET_NAME = re.compile(
    r"(^|[/\\])(\.env|\.pem|\.key|credentials|secrets?|token|passwd|password)([./\\]|$)",
    re.I,
)
_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".cursor",
    ".codex",
}


def _no_window_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_git(args: list[str], *, cwd: Path | None = None) -> None:
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        creationflags=_no_window_flags(),
    )


def reject_dangerous_source(source: Path) -> Path:
    """Refuse symlink / non-dir / obvious system roots. Never mutate source."""
    source = Path(source)
    if source.is_symlink():
        raise ValueError("Симлинк исходного проекта запрещён")
    resolved = source.resolve()
    if not resolved.is_dir():
        raise ValueError("Нужна существующая локальная папка проекта")
    # Block obvious system / profile roots (still allow under user Dev folders).
    banned = {
        Path(resolved.anchor).resolve() if resolved.anchor else None,
        Path.home().resolve(),
        Path(Path.home().anchor).resolve() if Path.home().anchor else None,
    }
    if resolved in banned or resolved == Path(r"C:\Windows").resolve():
        raise ValueError("Нельзя регистрировать системный корень как проект")
    return resolved


def infer_allowed_paths(project: Path, *, limit: int = 24) -> list[str]:
    """A copied project is the scope; the approved GPT plan narrows concrete files.

    Do not arbitrarily discard code/context after the first 24 alphabetic files.
    Secret/runtime exclusions and existing WIP protection stay in project_context.
    """
    return ['.']


def inspect_project(project: Path, *, source: Path | None = None) -> dict:
    stack=[]
    if any((project/n).exists() for n in ('pyproject.toml','requirements.txt','setup.py')) or any(project.glob('*.py')):
        stack.append('Python')
    if (project/'package.json').exists():
        stack.append('JavaScript / TypeScript')
    context=[n for n in ('AGENTS.md','README.md','MAP.md','docs/TZ.md','pyproject.toml','package.json') if (project/n).is_file()]
    if (project/'.cursor/rules').is_dir():
        context += [f.relative_to(project).as_posix() for f in sorted((project/'.cursor/rules').glob('*.mdc')) if f.is_file()]
    dirty=False
    if source is not None and (source/'.git').exists():
        proc=subprocess.run(['git','status','--porcelain'],cwd=source,capture_output=True,timeout=15,creationflags=_no_window_flags())
        dirty=bool(proc.stdout)
    return dict(stack=stack or ['Локальный проект'],context_files=context,
                source_has_uncommitted=dirty,cursor_session='Новая сессия на задачу; история IDE не переносится')


def ensure_host_check(project: Path) -> str:
    """Return an existing test command or honest Python/JSON static check."""
    for name in ("check_result.py", "check_ok.py", "bridge_host_check_static.py", "bridge_host_check.py"):
        script = project / name
        if script.is_file():
            if name == 'bridge_host_check.py' and script.read_text(encoding='utf-8').strip() == "print('BRIDGE_R3_HOST_CHECK_OK')":
                continue  # Legacy no-op is retained on disk, never counted as a check.
            cmd = f'"{sys.executable}" {name}'
            err = validate_approved_test_cmd(cmd)
            if err:
                raise ValueError(err)
            return cmd
    if (project/'tests').is_dir() and any((project/'tests').rglob('test_*.py')):
        return f'"{sys.executable}" -m pytest -q'
    package=project/'package.json'
    if package.is_file():
        try:
            if json.loads(package.read_text(encoding='utf-8')).get('scripts',{}).get('test'):
                return 'npm test'
        except (OSError,ValueError,AttributeError):
            pass
    stub = project / ("bridge_host_check_static.py" if (project/'bridge_host_check.py').exists() else "bridge_host_check.py")
    stub.write_text(
        "import ast, json, os, tokenize\n"
        "from pathlib import Path\n"
        "count=0\n"
        "for base, dirs, files in os.walk('.'):\n"
        "    dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules','dist','build','venv','data','work','logs')]\n"
        "    for name in files:\n"
        "        p=Path(base)/name\n"
        "        if p.is_symlink() or p.name == Path(__file__).name: continue\n"
        "        if p.suffix=='.py':\n"
        "            with tokenize.open(p) as stream: ast.parse(stream.read(), filename=str(p))\n"
        "            count+=1\n"
        "        elif name == 'package.json': json.loads(p.read_text(encoding='utf-8-sig')); count+=1\n"
        "assert count, 'No automatic checks found; define a real project check'\n"
        "print(f'STATIC_CHECK_OK: {count} Python/JSON files. Functional behaviour NOT tested.')\n",
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" {stub.name}'
    err = validate_approved_test_cmd(cmd)
    if err:
        raise ValueError(err)
    return cmd


def list_dirty_paths(project: Path, *, limit: int = 40) -> list[str]:
    """Return porcelain dirty paths (concrete names for needs_user messages)."""
    project = Path(project)
    if not (project / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=project,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=_no_window_flags(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ["(git status unavailable)"]
    paths: list[str] = []
    for line in (proc.stdout or "").splitlines():
        if not line.strip():
            continue
        # XY PATH or XY ORIG -> PATH
        body = line[3:] if len(line) >= 3 else line.strip()
        if " -> " in body:
            body = body.split(" -> ", 1)[1]
        paths.append(body.strip().replace("\\", "/"))
        if len(paths) >= limit:
            break
    return paths


class NeedsUserWorkingCopy(ValueError):
    """Human decision required: cannot safely prepare a clean working copy."""

    def __init__(self, message: str, *, dirty_paths: list[str] | None = None):
        super().__init__(message)
        self.dirty_paths = list(dirty_paths or [])


def resolve_safe_working_copy(
    project: Path,
    *,
    source_origin: str | None,
    sandbox_root: Path,
) -> tuple[Path, dict]:
    """Ensure a clean disposable tree for the task without overwriting dirty files.

    - Clean project → reuse.
    - Dirty project + known ``source_origin`` → materialize a **new** copy from HEAD;
      leave the dirty tree untouched.
    - Dirty project without source → raise ``NeedsUserWorkingCopy`` with concrete paths.
    Never deletes/mutates uncommitted content.
    """
    project = Path(project).resolve()
    dirty = list_dirty_paths(project)
    from cli_dispatcher.project_context import paths_blocking_reuse
    blocking = paths_blocking_reuse(project, dirty)
    meta = {
        "reused": True,
        "rematerialized": False,
        "previous_project": str(project),
        "dirty_paths": blocking,
        "service_outputs": [p for p in dirty if p not in blocking],
        "source_origin": source_origin or "",
    }
    if not blocking:
        return project, meta

    origin = (source_origin or "").strip()
    if not origin:
        raise NeedsUserWorkingCopy(
            "Рабочая копия содержит незакоммиченные файлы, а оригинал не известен. "
            "Не перезаписываю их. Укажите исходный проект или закоммитьте/разберите WIP. "
            f"Пути: {', '.join(blocking)}",
            dirty_paths=blocking,
        )
    origin_path = reject_dangerous_source(Path(origin))
    # Do not overwrite the dirty tree — spawn a sibling disposable copy.
    fresh = materialize_disposable_copy(origin_path, sandbox_root)
    meta.update(
        reused=False,
        rematerialized=True,
        previous_project=str(project),
        new_project=str(fresh),
        preserved_dirty_paths=dirty,
    )
    return fresh, meta


def materialize_disposable_copy(source: Path, sandbox_root: Path) -> Path:
    """Clone/copy source into sandbox/projects. Never writes into the original tree."""
    source = reject_dangerous_source(source)
    root = ensure_sandbox_root(sandbox_root)
    # Original must not be inside this sandbox (would blur source vs copy).
    try:
        source.relative_to(root)
    except ValueError:
        pass
    else:
        raise ValueError("Исходник уже внутри disposable sandbox — укажите внешний проект")

    digest = hashlib.sha256(str(source).encode("utf-8")).hexdigest()[:8]
    dest = root / "projects" / f"copy_{source.name}_{digest}_{uuid.uuid4().hex[:6]}"
    dest.parent.mkdir(parents=True, exist_ok=True)

    git_dir = source / ".git"
    if git_dir.exists():
        _run_git(["clone", "--local", str(source), str(dest)])
    else:
        def _ignore(directory: str, names: list[str]) -> set[str]:
            skipped = {n for n in names if n in _SKIP_DIRS or n.startswith(".")
                       or (Path(directory)/n).is_symlink() or (Path(directory)/n).is_junction()}
            return skipped

        shutil.copytree(source, dest, ignore=_ignore, dirs_exist_ok=False)
        if not (dest / ".git").exists():
            _run_git(["init"], cwd=dest)
            _run_git(["-c", "user.name=Bridge R3", "-c", "user.email=r3@localhost", "add", "-A"], cwd=dest)
            _run_git(
                [
                    "-c",
                    "user.name=Bridge R3",
                    "-c",
                    "user.email=r3@localhost",
                    "commit",
                    "-m",
                    "R3 disposable baseline",
                ],
                cwd=dest,
            )

    instruction_paths=[source/'AGENTS.md',source/'CLAUDE.md']
    rules=source/'.cursor/rules'
    if rules.is_dir() and not rules.is_symlink() and not rules.is_junction():
        instruction_paths.extend(sorted(rules.glob('*.mdc')))
        instruction_paths.extend(sorted(rules.glob('*.md')))
    for instructions in instruction_paths:
        if not instructions.is_file() or instructions.is_symlink():
            continue
        target=dest/instructions.relative_to(source)
        if not instructions.resolve().is_relative_to(source.resolve()) or not target.resolve().is_relative_to(dest.resolve()):
            raise ValueError('Файл инструкций выходит за папку проекта')
        if target.exists():
            continue
        if instructions.stat().st_size > 200_000:
            raise ValueError('Файл инструкций слишком большой для безопасного контекста')
        from cli_dispatcher.project_context import detect_secrets
        content=instructions.read_text(encoding='utf-8')
        if detect_secrets(content):
            raise ValueError('Инструкции содержат секретоподобные данные; подключение остановлено')
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(content,encoding='utf-8')
    return assert_in_sandbox(dest, root)


def register_hello_binding(service) -> None:
    """Tag the default hello project in catalog metadata (non-destructive)."""
    for path in service.projects.values():
        if path.name.startswith("hello_") and (path / "check_result.py").is_file():
            service.catalog.update_binding(
                str(path),
                test_cmd=hello_command(),
                title=path.name,
                kind=R3_KIND_HELLO,
                allowed_paths=["hello_dispatcher.txt"],
                source_origin="",
            )


def persist_projects_index(sandbox_root: Path, projects) -> None:
    """Write sandbox projects.json (hello first). Never touches originals outside sandbox."""
    root = ensure_sandbox_root(sandbox_root)
    ordered: list[Path] = []
    for path in projects:
        p = assert_in_sandbox(Path(path), root)
        if p not in ordered:
            ordered.append(p)
    ordered.sort(key=lambda p: (0 if p.name.startswith("hello_") else 1, p.name))
    (root / "projects.json").write_text(
        json.dumps([str(p) for p in ordered], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_sandbox_projects(sandbox_root: Path) -> list[Path]:
    """Hello + previously registered disposable copies from projects.json."""
    root = ensure_sandbox_root(sandbox_root)
    # The legacy hidden fixture may have been cleaned from TEMP. Opening the
    # project manager must not repair it, rerun it, or discard its history.
    hello = load_or_create_hello(root, allow_incomplete=True)
    index = root / "projects.json"
    raw = json.loads(index.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("R3 projects.json повреждён")
    paths: list[Path] = []
    for item in raw:
        p = assert_in_sandbox(Path(item), root)
        if p not in paths:
            paths.append(p)
    if hello not in paths:
        paths.insert(0, hello)
    return paths


def attach_sandbox_projects(service) -> None:
    """Ensure DesktopService.projects includes every sandbox index entry."""
    if service.sandbox_root is None:
        return
    for path in load_sandbox_projects(service.sandbox_root):
        pid = service._project_id_for(path)
        if pid not in service.projects:
            service._guard_project_path(path)
            service.projects[pid] = path
            service.catalog.add_extra(str(path))
    persist_projects_index(service.sandbox_root, service.projects.values())


def make_r3_service(sandbox_root: Path, *, pin: str = DEFAULT_PIN_HINT, port: int = 9222, **kwargs):
    """Same R2 service + hello, with catalog tags for R3 UI and persisted copies."""
    # Include persisted copies before DesktopService validates selection, otherwise
    # its one-hello constructor silently resets the selected project on restart.
    projects = load_sandbox_projects(sandbox_root)
    service = make_r2_service(sandbox_root, pin=pin, port=port, extra_projects=projects,
                              allow_incomplete_hello=True, **kwargs)
    attach_sandbox_projects(service)
    register_hello_binding(service)
    persist_projects_index(sandbox_root, service.projects.values())
    service.user_projects_only = True
    selected=service.catalog.binding_for(service.catalog.selected)
    if selected.kind=='hello' or selected.archived:
        service.catalog.set_selected('')
    service.default_goal=''
    return service
