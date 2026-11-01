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
    """Conservative file list for preview scope — no secret-looking names."""
    found: list[str] = []
    for path in sorted(project.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(project).as_posix()
        if any(part in _SKIP_DIRS for part in Path(rel).parts):
            continue
        if _SECRET_NAME.search(rel):
            continue
        if path.suffix.lower() not in {".py", ".md", ".txt", ".json", ".toml", ".yml", ".yaml"}:
            continue
        if path.stat().st_size > 200_000:
            continue
        found.append(rel)
        if len(found) >= limit:
            break
    if not found:
        # Ensure prepare has at least one path after we may create a check stub.
        found = ["README.md"] if (project / "README.md").is_file() else ["bridge_host_check.py"]
    return found


def ensure_host_check(project: Path) -> str:
    """Return an approved host-check command; create a no-op stub if needed."""
    for name in ("check_result.py", "check_ok.py", "bridge_host_check.py"):
        script = project / name
        if script.is_file():
            cmd = f'"{sys.executable}" {name}'
            err = validate_approved_test_cmd(cmd)
            if err:
                raise ValueError(err)
            return cmd
    stub = project / "bridge_host_check.py"
    stub.write_text(
        "print('BRIDGE_R3_HOST_CHECK_OK')\n",
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" bridge_host_check.py'
    err = validate_approved_test_cmd(cmd)
    if err:
        raise ValueError(err)
    return cmd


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
            skipped = {n for n in names if n in _SKIP_DIRS or n.startswith(".")}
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
    hello = load_or_create_hello(root)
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
    service = make_r2_service(sandbox_root, pin=pin, port=port, extra_projects=projects, **kwargs)
    attach_sandbox_projects(service)
    register_hello_binding(service)
    persist_projects_index(sandbox_root, service.projects.values())
    return service
