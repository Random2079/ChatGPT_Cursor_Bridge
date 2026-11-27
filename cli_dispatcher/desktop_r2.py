"""R2: real Chrome/Cursor providers ONLY for a disposable hello sandbox.

Uses the EXISTING ProjectLoopRunner via DesktopService. Does not create a
second runner, does not touch real working projects, and never auto-sends.
Live Send remains a separate explicit owner confirmation (default DISARMED).
"""
from __future__ import annotations

import json
import hashlib
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import is_live_send_armed, require_live_send_armed
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider, find_agent_cmd

SANDBOX_MARKER = "BRIDGE_R2_SANDBOX"
HELLO_ALLOWED_PATHS = ["hello_dispatcher.txt"]
DEFAULT_PIN_HINT = "6ad9065a-8d94-83ed-82dd-f713b472d8df"
DEFAULT_DATA_DIR_NAME = "Bridge-React-R2-hello"
DEFAULT_GOAL = (
    "Disposable hello only. First reply MUST be exactly one JSON object "
    "(fenced ```json or bare) with action=execute and instruction: create only "
    "hello_dispatcher.txt with exact UTF-8 bytes GPT_CURSOR_BRIDGE_OK and no "
    "trailing newline; do not touch README.md or check_result.py; host will run "
    "python check_result.py. Do not answer need_user on the first turn. After "
    "successful host check, confirm complete. At most 2 executor rounds."
)

# Bounded RO probe cache — avoid blocking every React poll.
_READINESS_TTL_S = 2.0
_readiness_lock = threading.Lock()
_readiness_cache: dict[str, tuple[float, dict]] = {}

LEGACY_SESSIONS = Path.home() / ".cli_chat_dispatcher" / "sessions.json"


def hello_command() -> str:
    return f'"{sys.executable}" check_result.py'


def default_r2_data_dir() -> Path:
    import tempfile

    return Path(tempfile.gettempdir()) / DEFAULT_DATA_DIR_NAME


_SANDBOX_RESIDUE = frozenset({"state", "projects", SANDBOX_MARKER})


def _disposable_sandbox_residue(root: Path) -> bool:
    """Named disposable dir whose marker file disappeared. Not a user project."""
    if root.name != DEFAULT_DATA_DIR_NAME or not root.is_dir():
        return False
    try:
        entries = list(root.iterdir())
    except OSError:
        return False
    if not entries:
        return False
    for item in entries:
        if item.name not in _SANDBOX_RESIDUE or item.is_symlink():
            return False
        if item.name != SANDBOX_MARKER and not item.is_dir():
            return False
    return True


def ensure_sandbox_root(root: Path) -> Path:
    """Create/validate an isolated R2 data root. Never reuse a foreign folder."""
    root = root.resolve()
    marker = root / SANDBOX_MARKER
    if root.exists() and not marker.exists() and not _disposable_sandbox_residue(root):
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


def load_or_create_hello(sandbox_root: Path, *, allow_incomplete: bool = False) -> Path:
    root = ensure_sandbox_root(sandbox_root)
    index = root / "projects.json"
    if index.exists():
        raw = json.loads(index.read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not raw:
            raise ValueError("R2 projects.json повреждён")
        project = assert_in_sandbox(Path(raw[0]), root)
        if not allow_incomplete and not (project / "check_result.py").is_file():
            raise ValueError("R2 hello project incomplete")
        return project
    project = create_hello_project(root)
    index.write_text(json.dumps([str(project)], ensure_ascii=False, indent=2), encoding="utf-8")
    return project


def cursor_agent_available() -> bool:
    return find_agent_cmd() is not None


_cursor_status_cache: tuple[float, str] | None = None
_CURSOR_STATUS_TTL_S = 20.0


def probe_cursor_agent_status(*, busy: bool = False, phase: str = "") -> str:
    """Cursor Agent CLI status without requiring the Cursor editor window.

    available — CLI found and answers --version
    working — Bridge currently running an executor phase
    needs_attention — CLI path present but broken / no reply
    missing — CLI not installed
    """
    global _cursor_status_cache
    phase = (phase or "").strip().lower()
    if busy and phase in {"executor", "host_tests", "awaiting_plan"}:
        # awaiting_plan is GPT-side; executor/host_tests mean CLI work or next step.
        if phase in {"executor", "host_tests"}:
            return "working"
    cmd = find_agent_cmd()
    if not cmd:
        return "missing"
    now = time.monotonic()
    if _cursor_status_cache and now - _cursor_status_cache[0] < _CURSOR_STATUS_TTL_S:
        return _cursor_status_cache[1]
    status = "available"
    try:
        result = subprocess.run(
            list(cmd) + ["--version"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 or not ((result.stdout or result.stderr) or "").strip():
            status = "needs_attention"
    except (OSError, subprocess.SubprocessError, TimeoutError):
        status = "needs_attention"
    _cursor_status_cache = (now, status)
    return status


def inspect_legacy_chrome_guard(pin: str, *, sessions_path: Path | None = None) -> dict:
    """Read-only consult of global Tk sessions. Never clear/copy/write shared file.

    Fail closed on missing/invalid structure when the file exists but is unreadable.
    """
    path = sessions_path or LEGACY_SESSIONS
    pin = (pin or "").strip()
    out: dict = {
        "sessions_path": str(path),
        "exists": path.is_file(),
        "ok": True,
        "blocked": False,
        "state": None,
        "blocked_n": 0,
        "note": "Read-only; digests not cleared; no chrome_checked.",
    }
    if not path.is_file():
        return out
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {
                **out,
                "ok": False,
                "blocked": True,
                "error": "invalid sessions.json root (fail closed)",
            }
        ops = raw.get("chrome_operations")
        if ops is None:
            return out
        if not isinstance(ops, dict):
            return {
                **out,
                "ok": False,
                "blocked": True,
                "error": "invalid chrome_operations (fail closed)",
            }
        op = ops.get(pin) or {}
        if op and not isinstance(op, dict):
            return {
                **out,
                "ok": False,
                "blocked": True,
                "error": "invalid chrome op entry (fail closed)",
            }
        state = op.get("state")
        blocked = op.get("blocked") or []
        if state not in (None, "pending", "uncertain", "ok", "manually_checked") or not isinstance(blocked, list) or not all(isinstance(x, str) for x in blocked):
            raise ValueError("invalid guard state/blocked digests")
        out.update(state=state, blocked_n=len(blocked))
        if state in ("pending", "uncertain"):
            out["blocked"] = True
            out["pending_or_uncertain"] = True
        else:
            out["pending_or_uncertain"] = False
        return out
    except Exception as exc:  # noqa: BLE001
        return {
            **out,
            "ok": False,
            "blocked": True,
            "error": f"sessions read failed (fail closed): {exc}",
        }


def _cdp_ro_probe(port: int) -> dict:
    """Read-only CDP probe. Never create_tab / navigate / insert."""
    out: dict = {"port": int(port), "cdp_ok": False, "listening": False, "open_pins": []}
    try:
        from bridge.cdp.launch import probe_cdp
        from bridge.cdp.client import list_targets
        from bridge.adapters.chatgpt_guard import extract_conversation_id
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"import: {exc}"
        return out
    try:
        probe = probe_cdp(port)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
        return out
    out.update({k: probe.get(k) for k in ("cdp_ok", "listening", "browser", "error")})
    pins: list[str] = []
    titles: dict[str, str] = {}
    if probe.get("cdp_ok"):
        try:
            for t in list_targets(port):
                if t.get("type") != "page":
                    continue
                cid = extract_conversation_id(t.get("url") or "")
                if not cid:
                    continue
                pins.append(cid)
                titles[cid] = (t.get("title") or "")[:80]
        except Exception as exc:  # noqa: BLE001
            out["list_error"] = str(exc)
    out["open_pins"] = sorted(set(pins))
    out["titles"] = titles
    return out



def _probe_chat_readonly(pin: str, port: int) -> dict:
    """Read only the exact pinned page; never log drafts/messages or mutate DOM."""
    from urllib.parse import urlsplit
    from bridge.cdp.client import list_targets, SyncCdp
    from bridge.adapters.cdp_chatgpt import _PAGE_STATE_JS
    from bridge.adapters.chatgpt_guard import extract_conversation_id
    from bridge.adapters.chatgpt_turns import parse_chatgpt_assistant_turns
    result = dict(ok=False, authorized=False, has_composer=False, draft_chars=None,
                  assistant_turns_read=0, blockers=[])
    client = None
    try:
        targets = [t for t in list_targets(port) if t.get('type') == 'page'
            and urlsplit(t.get('url', '')).hostname in ('chatgpt.com', 'chat.openai.com')
            and extract_conversation_id(t.get('url', '')) == pin]
        if len(targets) != 1:
            raise ValueError('pinned target missing or ambiguous')
        client = SyncCdp(targets[0]['webSocketDebuggerUrl'], enable_runtime=False)
        expression = "(() => { const s = " + _PAGE_STATE_JS.strip() + "; " + r"""
            s.loginVisible = Array.from(document.querySelectorAll('button,a')).some(e =>
                !!e.getClientRects().length && /^(log in|login|sign in|войти|вход)$/i.test((e.innerText||'').trim()));
            return s; })()
        """
        from bridge.cdp.background import background_page
        with background_page(client):
            state = client.evaluate(expression, await_promise=False, timeout=5)
        if not isinstance(state, dict):
            raise ValueError('invalid page state')
        actual = urlsplit(state.get('href') or '')
        authorized = (actual.hostname in ('chatgpt.com', 'chat.openai.com')
            and extract_conversation_id(state.get('href') or '') == pin
            and state.get('conversationId') == pin and state.get('isConversation') is True
            and state.get('hasComposer') is True and state.get('loginVisible') is False)
        result.update(authorized=authorized, has_composer=state.get('hasComposer') is True)
        blockers = []
        if not authorized:
            blockers.append('chat_not_authorized_or_ready')
        draft = state.get('draft')
        if not isinstance(draft, str) or not result['has_composer']:
            blockers.append('draft_unreadable')
        else:
            result['draft_chars'] = len(draft.strip())
            if draft.strip():
                blockers.append('composer_not_empty')
        if state.get('streaming'):
            blockers.append('chat_generating')
        replies = parse_chatgpt_assistant_turns(state.get('body') or '')
        result['assistant_turns_read'] = len(replies)
        result.update(ok=not blockers, blockers=blockers)
    except Exception:
        result['blockers'] = ['chat_probe_failed']
    finally:
        if client is not None:
            client.close()
    return result


def probe_r2_readiness(
    *,
    pin: str,
    port: int = 9222,
    use_cache: bool = True,
    sessions_path: Path | None = None,
) -> dict:
    """Truthful RO readiness: disarmed | not_ready | blocked | ready.

    Never ready without: armed, CDP, exact pin open, Cursor available, legacy guard OK.
    Does not navigate or create Chrome tabs.
    """
    pin = (pin or "").strip()
    armed = is_live_send_armed()
    # Cache key includes arm bit so arming after a disarmed probe is not sticky.
    cache_key = f"{pin}|{int(port)}|{sessions_path}|armed={int(armed)}"
    now = time.monotonic()
    if use_cache:
        with _readiness_lock:
            hit = _readiness_cache.get(cache_key)
            if hit and now - hit[0] < _READINESS_TTL_S:
                cached = dict(hit[1])
                cached["cached"] = True
                cached["live_send_armed"] = armed
                if not armed:
                    if cached.get('status') != 'blocked':
                        cached["status"] = "disarmed"
                    cached["ready"] = False
                    blockers = list(cached.get("blockers") or [])
                    if "live_send_disarmed" not in blockers:
                        blockers.append("live_send_disarmed")
                    cached["blockers"] = blockers
                return cached

    blockers: list[str] = []
    if not armed:
        blockers.append("live_send_disarmed")

    cdp = _cdp_ro_probe(int(port))
    if not cdp.get("cdp_ok"):
        blockers.append("cdp_down")
    pin_open = bool(pin) and pin in (cdp.get("open_pins") or [])
    if not pin:
        blockers.append("pin_missing")
    elif not pin_open:
        blockers.append("pin_not_open")

    chat = _probe_chat_readonly(pin, int(port)) if pin_open else {
        'ok': False, 'authorized': False, 'draft_chars': None, 'blockers': ['chat_not_open']}
    blockers.extend(chat.get('blockers') or [])
    cursor_status = probe_cursor_agent_status()
    cursor_ok = cursor_status in ("available", "working")
    if cursor_status == "missing":
        blockers.append("cursor_agent_missing")
    elif cursor_status == "needs_attention":
        blockers.append("cursor_agent_unhealthy")

    legacy = inspect_legacy_chrome_guard(pin, sessions_path=sessions_path)
    if not legacy.get("ok") or legacy.get("blocked"):
        blockers.append("legacy_sessions_blocked")

    infra_blockers = [b for b in blockers if b != "live_send_disarmed"]
    if "legacy_sessions_blocked" in blockers:
        status = "blocked"
    elif not armed:
        status = "disarmed"
    elif infra_blockers:
        status = "not_ready"
    else:
        status = "ready"

    result = {
        "status": status,
        "ready": status == "ready",
        "live_send_armed": armed,
        "blockers": blockers,
        "infra_blockers": infra_blockers,
        "cdp": {k: cdp.get(k) for k in ("cdp_ok", "listening", "port", "error", "list_error")},
        "pin": pin,
        "pin_open": pin_open,
        "chat": chat,
        "pin_title": (cdp.get("titles") or {}).get(pin),
        "cursor_available": cursor_ok,
        "cursor_agent_status": cursor_status,
        "legacy_guard": legacy,
        "cached": False,
        "backend_ok": True,
    }
    with _readiness_lock:
        _readiness_cache[cache_key] = (now, dict(result))
    return result


def clear_readiness_cache() -> None:
    with _readiness_lock:
        _readiness_cache.clear()


class LiveSendGuardProvider:
    """Wrap real R2 providers: re-check arm+readiness before every send/execute."""

    def __init__(self, provider, *, readiness_check, pin=None, sessions_path=None,
                 authorization=None, project=None):
        self.authorization = authorization
        self.project = project
        self.pin = pin
        self.sessions_path = sessions_path
        self.provider = provider
        self.readiness_check = readiness_check
        self.reply_timeout = getattr(provider, "reply_timeout", 600)

    def _gate(self, action: str, prompt=None) -> None:
        if self.authorization is not None:
            self.authorization.require(action, project=self.project, pin=self.pin)
        else:
            require_live_send_armed(action=action)
        snap = self.readiness_check()
        if not snap.get("ready"):
            raise RuntimeError(
                f"Live Send refused ({action}): readiness={snap.get('status')} "
                f"blockers={snap.get('blockers')}"
            )

    def send(self, *args, **kwargs):
        prompt = args[0] if args else kwargs.get("prompt")
        self._gate('send' if self.pin else 'execute', prompt)
        if self.authorization is not None:
            if self.pin:
                self.authorization.require('send', project=self.project, pin=kwargs.get('session_id') or self.pin)
            elif kwargs.get('workspace') is not None:
                self.authorization.require('execute', project=kwargs['workspace'])
        if self.pin:
            path = self.sessions_path or LEGACY_SESSIONS
            guard = inspect_legacy_chrome_guard(self.pin, sessions_path=path)
            if not guard["ok"] or guard["blocked"]:
                raise RuntimeError("SEND_UNCERTAIN: legacy guard blocked; no retry")
            if path.is_file():
                raw = json.loads(path.read_text(encoding="utf-8"))
                blocked = ((raw.get("chrome_operations") or {}).get(self.pin) or {}).get("blocked") or []
                digest = hashlib.sha256(str(prompt).encode("utf-8")).hexdigest()
                if digest in blocked:
                    raise RuntimeError("SEND_UNCERTAIN: original payload remains blocked")
        if self.authorization is not None and self.pin:
            self.authorization.consume_send(project=self.project, pin=self.pin)
        self.provider.reply_timeout = self.reply_timeout
        if self.authorization is not None and self.pin:
            from bridge.host_send_gate import bound_submit
            with bound_submit(self.authorization, payload='' if prompt is None else str(prompt)):
                return self.provider.send(*args, **kwargs)
        return self.provider.send(*args, **kwargs)

    def execute(self, *args, **kwargs):
        self._gate("execute")
        if self.authorization is not None and kwargs.get('workspace') is not None:
            self.authorization.require('execute', project=kwargs['workspace'], pin=self.pin)
        self.provider.reply_timeout = self.reply_timeout
        prompt = args[0] if args else kwargs.get('prompt')
        if self.authorization is not None:
            from bridge.host_send_gate import bound_submit
            with bound_submit(self.authorization, payload='' if prompt is None else str(prompt)):
                return self.provider.execute(*args, **kwargs)
        return self.provider.execute(*args, **kwargs)

    def stop(self):
        return self.provider.stop()

    def __getattr__(self, name):
        return getattr(self.provider, name)


def live_provider_factory(*, pin: str, sandbox_root: Path, port: int = 9222,
                          sessions_path: Path | None = None):
    """Factory for DesktopService: real providers, sandbox-gated + live-send gated."""
    pin = (pin or "").strip()
    if not pin:
        raise ValueError("R2 требует chrome pin (/c/ conversation id)")
    root = ensure_sandbox_root(sandbox_root)
    port = int(port)

    def readiness_check():
        return probe_r2_readiness(pin=pin, port=port, use_cache=False, sessions_path=sessions_path)

    def factory(project: Path, *, authorization=None):
        # Refuse constructing real adapters while disarmed / not ready (bypass guard).
        project = assert_in_sandbox(Path(project), root)
        if authorization is None:
            require_live_send_armed(action="provider_factory")
            check = readiness_check
        else:
            from cli_dispatcher.task_authorization import TaskAuthorization, scoped_readiness
            if not isinstance(authorization, TaskAuthorization):
                raise RuntimeError('Invalid task permission')
            authorization.require('factory', project=project, pin=pin)
            def check():
                return scoped_readiness(readiness_check(), authorization, project=project, pin=pin)
        snap = check()
        if not snap.get("ready"):
            raise RuntimeError(
                f"R2 provider factory refused: readiness={snap.get('status')} "
                f"blockers={snap.get('blockers')}"
            )
        project = assert_in_sandbox(Path(project), root)
        chrome = ChromeGptProvider(project, port=port, pin=pin)
        from cli_dispatcher.model_prefs import ModelPrefs
        cursor = CursorCliProvider(project, model=ModelPrefs().effective('Cursor') or 'auto')
        return (
            LiveSendGuardProvider(chrome, readiness_check=check, pin=pin, sessions_path=sessions_path,
                                  authorization=authorization, project=project),
            LiveSendGuardProvider(cursor, readiness_check=check, authorization=authorization, project=project),
        )

    return factory


def make_r2_service(
    sandbox_root: Path,
    *,
    pin: str,
    port: int = 9222,
    provider_factory=None,
    readiness_probe=None,
    sessions_path: Path | None = None,
    extra_projects=(),
    allow_incomplete_hello: bool = False,
) -> DesktopService:
    """DesktopService bound to one disposable hello project + isolated state.

    Default live_send DISARMED. Injected provider_factory for offline tests still
    goes through DesktopService real-mode confirm/readiness gates unless the test
    supplies an explicit readiness_probe that reports ready AND arms live send.
    """
    root = ensure_sandbox_root(sandbox_root)
    project = load_or_create_hello(root, allow_incomplete=allow_incomplete_hello)
    pin = pin.strip()
    port = int(port)
    if readiness_probe is None:
        def readiness_probe():
            return probe_r2_readiness(
                pin=pin, port=port, use_cache=True, sessions_path=sessions_path
            )
    def launch_guard():
        return probe_r2_readiness(pin=pin, port=port, use_cache=False, sessions_path=sessions_path)
    factory = provider_factory
    if factory is None:
        factory = live_provider_factory(
            pin=pin, sandbox_root=root, port=port, sessions_path=sessions_path
        )
    return DesktopService(
        root / "state",
        [project] + [assert_in_sandbox(Path(p), root) for p in extra_projects],
        factory,
        hello_command(),
        chrome_session_id=pin,
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=list(HELLO_ALLOWED_PATHS),
        readiness_probe=readiness_probe,
        readiness_guard=(launch_guard if provider_factory is None else readiness_probe),
        default_goal=DEFAULT_GOAL,
        supports_task_permissions=provider_factory is None,
    )
