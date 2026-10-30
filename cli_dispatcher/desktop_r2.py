"""R2: real Chrome/Cursor providers ONLY for a disposable hello sandbox.

Uses the EXISTING ProjectLoopRunner via DesktopService. Does not create a
second runner, does not touch real working projects, and never auto-sends.
Live Send remains a separate explicit owner confirmation.
"""
from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider, find_agent_cmd

SANDBOX_MARKER = "BRIDGE_R2_SANDBOX"
HELLO_ALLOWED_PATHS = ["hello_dispatcher.txt"]
DEFAULT_PIN_HINT = "6ad9065a-8d94-83ed-82dd-f713b472d8df"
DEFAULT_GOAL = (
    "Disposable hello only. First reply MUST be exactly one JSON object "
    "(fenced ```json or bare) with action=execute and instruction: create only "
    "hello_dispatcher.txt with exact UTF-8 bytes GPT_CURSOR_BRIDGE_OK and no "
    "trailing newline; do not touch README.md or check_result.py; host will run "
    "python check_result.py. Do not answer need_user on the first turn. After "
    "successful host check, confirm complete. At most 2 executor rounds."
)


def hello_command() -> str:
    return f'"{sys.executable}" check_result.py'


def ensure_sandbox_root(root: Path) -> Path:
    """Create/validate an isolated R2 data root. Never reuse a foreign folder."""
    root = root.resolve()
    marker = root / SANDBOX_MARKER
    if root.exists() and not marker.exists():
        raise RuntimeError(
            "Нужна новая disposable R2-папка с маркером BRIDGE_R2_SANDBOX, "
            "а не существующая рабочая папка."
        )
    root.mkdir(parents=True, exist_ok=True)
    (root / "projects").mkdir(exist_ok=True)
    (root / "state").mkdir(exist_ok=True)
    marker.write_text("Disposable R2 hello sandbox only — no real projects.\n", encoding="utf-8")
    return root


def assert_in_sandbox(path: Path, sandbox_root: Path) -> Path:
    """Reject any path that escapes the disposable sandbox (incl. symlink escape)."""
    root = sandbox_root.resolve()
    resolved = path.resolve()
    if resolved.is_symlink() or path.is_symlink():
        raise ValueError("Симлинк проекта в R2 sandbox запрещён")
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Путь вне disposable sandbox: {resolved}") from exc
    if not resolved.is_dir():
        raise ValueError("R2 sandbox project must be a directory")
    return resolved


def create_hello_project(sandbox_root: Path) -> Path:
    """Brand-new hello repo under sandbox/projects. Never overwrite an old one."""
    root = ensure_sandbox_root(sandbox_root)
    projects = root / "projects"
    project = projects / f"hello_{uuid.uuid4().hex[:8]}"
    project.mkdir()
    (project / "README.md").write_text(
        "# Disposable Bridge hello (R2)\n\nНе рабочий проект. Можно удалять.\n",
        encoding="utf-8",
    )
    (project / "check_result.py").write_text(
        "from pathlib import Path\n"
        "p = Path(__file__).with_name('hello_dispatcher.txt')\n"
        "assert p.is_file(), 'hello_dispatcher.txt missing'\n"
        "assert p.read_bytes() == b'GPT_CURSOR_BRIDGE_OK', 'content mismatch'\n"
        "print('HELLO_DISPATCHER_CHECK_OK')\n",
        encoding="utf-8",
    )
    for args in (
        ("init",),
        ("add", "."),
        (
            "-c",
            "user.name=Bridge R2",
            "-c",
            "user.email=r2@localhost",
            "commit",
            "-m",
            "R2 hello baseline",
        ),
    ):
        subprocess.run(
            ["git", *args],
            cwd=project,
            check=True,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return assert_in_sandbox(project, root)


def load_or_create_hello(sandbox_root: Path) -> Path:
    root = ensure_sandbox_root(sandbox_root)
    index = root / "projects.json"
    if index.exists():
        raw = json.loads(index.read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not raw:
            raise ValueError("R2 projects.json повреждён")
        project = assert_in_sandbox(Path(raw[0]), root)
        if not (project / "check_result.py").is_file():
            raise ValueError("R2 hello project incomplete")
        return project
    project = create_hello_project(root)
    index.write_text(json.dumps([str(project)], ensure_ascii=False, indent=2), encoding="utf-8")
    return project


def live_provider_factory(*, pin: str, sandbox_root: Path, port: int = 9222):
    """Factory for DesktopService: real providers, sandbox-gated on every call."""
    pin = (pin or "").strip()
    if not pin:
        raise ValueError("R2 требует chrome pin (/c/ conversation id)")
    root = ensure_sandbox_root(sandbox_root)

    def factory(project: Path):
        project = assert_in_sandbox(Path(project), root)
        chrome = ChromeGptProvider(project, port=int(port), pin=pin)
        cursor = CursorCliProvider(project, model="auto")
        return chrome, cursor

    return factory


def cursor_agent_available() -> bool:
    return find_agent_cmd() is not None


def make_r2_service(
    sandbox_root: Path,
    *,
    pin: str,
    port: int = 9222,
    provider_factory=None,
) -> DesktopService:
    """DesktopService bound to one disposable hello project + isolated state."""
    root = ensure_sandbox_root(sandbox_root)
    project = load_or_create_hello(root)
    factory = provider_factory or live_provider_factory(pin=pin, sandbox_root=root, port=port)
    return DesktopService(
        root / "state",
        [project],
        factory,
        hello_command(),
        chrome_session_id=pin.strip(),
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=list(HELLO_ALLOWED_PATHS),
    )
