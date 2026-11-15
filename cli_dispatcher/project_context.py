"""Bounded project context pack for ``project_loop`` consent preview.

Public entry: :func:`prepare_project` — builds an immutable-ish
:class:`ProjectPreview` (payload / manifest / baseline / scope / hash).
Does **not** send to Chrome and does **not** mutate the project.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

CONTEXT_CHAR_BUDGET = 120_000

# Priority filenames for context packing (basename match, then tracked text).
_PRIORITY_BASENAMES = (
    "AGENTS.md",
    "CLAUDE.md",
    "MAP.md",
    "README.md",
    "TZ.md",
    "PROMPT_FOR_AGENT.md",
    "INDEX.md",
)

_EXCLUDE_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".tox",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "runtime",
    "data",
    "logs",
    "archives",
    ".cli_chat_dispatcher",
}

_EXCLUDE_FILE_GLOBS = (
    ".env",
    ".env.",
    "credentials",
    "private",
    "secret",
    "token",
    "id_rsa",
    "id_ed25519",
    ".pem",
    ".p12",
    ".key",
    ".pfx",
)

_TEXT_SUFFIXES = {
    ".py",
    ".pyi",
    ".md",
    ".mdc",
    ".txt",
    ".toml",
    ".json",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".css",
    ".html",
    ".js",
    ".ts",
    ".tsx",
    ".ps1",
    ".bat",
    ".cmd",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
}

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    re.compile(r"(?i)api[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)secret[_-]?key\s*[:=]\s*['\"]?\S{12,}"),
    re.compile(r"(?i)aws_secret_access_key\s*[:=]\s*\S+"),
    re.compile(r"(?i)password\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
)


@dataclass(frozen=True)
class Omission:
    path: str
    reason: str


@dataclass(frozen=True)
class ProjectPreview:
    """Consent preview — immutable-ish snapshot before approval.

    ``prepare_project`` never sends this payload and never edits the project.
    """

    project: str
    goal: str
    chrome_session_id: str
    test_cmd: str
    allowed_paths: tuple[str, ...]
    payload: str
    manifest: dict[str, Any]
    baseline: dict[str, Any]
    scope: dict[str, Any]
    content_hash: str
    omissions: tuple[Omission, ...]
    secrets_detected: bool
    git_root: str
    dirty_paths: tuple[str, ...]
    error: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """GUI-safe summary without raw file bodies."""
        return {
            "project": self.project,
            "goal": self.goal,
            "chrome_session_id": self.chrome_session_id,
            "test_cmd": self.test_cmd,
            "allowed_paths": list(self.allowed_paths),
            "content_hash": self.content_hash,
            "secrets_detected": self.secrets_detected,
            "git_root": self.git_root,
            "dirty_paths": list(self.dirty_paths),
            "omissions": [asdict(o) for o in self.omissions],
            "manifest": {
                k: self.manifest.get(k)
                for k in (
                    "included_files",
                    "omission_count",
                    "char_budget",
                    "chars_used",
                    "priority_files",
                )
                if k in self.manifest
            },
            "baseline": {
                "dirty": self.baseline.get("dirty"),
                "file_hashes": self.baseline.get("file_hashes"),
            },
            "scope": self.scope,
            "error": self.error,
            "payload_chars": len(self.payload or ""),
        }


def resolve_git_root(project: Path) -> Path | None:
    """Return the git toplevel that *is* the selected project (not a parent repo)."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    root = Path((proc.stdout or "").strip())
    if not root.is_dir():
        return None
    try:
        proj_res = project.resolve()
        root_res = root.resolve()
    except OSError:
        return None
    if proj_res != root_res:
        # Selected path must itself be the git root (not nested dir of another repo
        # *and* not a parent that contains a nested .git elsewhere).
        # Allow selecting the repo root only.
        return None
    return root_res


def _is_symlink_outside(path: Path, root: Path) -> bool:
    try:
        if path.is_symlink():
            target = path.resolve()
            return root not in target.parents and target != root
        # junction / reparse on Windows: resolve and compare
        resolved = path.resolve()
        return root not in resolved.parents and resolved != root and path != resolved
    except OSError:
        return True


def _looks_excluded_name(name: str) -> bool:
    low = name.lower()
    if low == ".env" or low.startswith(".env."):
        return True
    for part in _EXCLUDE_FILE_GLOBS:
        if part in low:
            return True
    return False


def _is_probably_binary(sample: bytes) -> bool:
    if b"\x00" in sample:
        return True
    if not sample:
        return False
    # Count printable Unicode as text (Cyrillic docs etc.). A sample may end mid
    # multi-byte sequence — strip the incomplete trailing lead and retry.
    check = sample
    for _ in range(4):
        try:
            decoded = check.decode("utf-8")
            textish = sum(ch.isprintable() or ch in "\t\n\r" for ch in decoded)
            return textish / max(len(decoded), 1) < 0.85
        except UnicodeDecodeError as exc:
            if exc.reason == "unexpected end of data" and exc.start > 0:
                check = check[: exc.start]
                if check:
                    continue
            break
    # Fallback for non-UTF-8 / latin-1-ish: ASCII printable + common whitespace.
    textish = sum(1 for b in sample if b in (9, 10, 13) or 32 <= b < 127)
    return (textish / max(len(sample), 1)) < 0.85


def detect_secrets(text: str) -> list[str]:
    hits: list[str] = []
    for pat in _SECRET_PATTERNS:
        if pat.search(text or ""):
            hits.append(pat.pattern[:48])
    return hits


def git_status_paths(root: Path) -> list[str]:
    proc = subprocess.run(['git', 'status', '--porcelain=v1', '-z', '-uall'],
                          cwd=str(root), capture_output=True, timeout=60, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise RuntimeError('Cannot inspect git status: ' + proc.stderr.decode('utf-8', 'replace')[:300])
    entries = iter(proc.stdout.decode('utf-8', 'replace').split('\0'))
    paths = []
    for entry in entries:
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if 'R' in entry[:2] or 'C' in entry[:2]:
            old = next(entries, '')
            if old:
                paths.append(old)
    return list(dict.fromkeys(paths))


def file_content_hash(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()


def _normalize_rel(path: str) -> str:
    value = str(path).replace(chr(92), '/')
    while value.startswith('./'):
        value = value[2:]
    return value.rstrip('/') if value != '/' else value


def _path_in_allowlist(rel: str, allowed: Sequence[str] | None) -> bool:
    if not allowed:
        return True
    rel_n = _normalize_rel(rel)
    for a in allowed:
        an = _normalize_rel(a)
        if an in ('.', '*', '**'):
            return True
        if an and (rel_n == an or rel_n.startswith(an + '/')):
            return True
    return False


def _is_ephemeral_rel(rel: str) -> bool:
    """Host-check noise (bytecode/caches) must not trip scope/WIP gates."""
    rel_n = _normalize_rel(rel)
    parts = Path(rel_n).parts
    if any(p in _EXCLUDE_DIR_NAMES for p in parts):
        return True
    name = Path(rel_n).name.lower()
    return name.endswith((".pyc", ".pyo", ".pyd")) or name == ".coverage"


def _tracked_files(root: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=str(root),
            capture_output=True,
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    raw = proc.stdout or b""
    parts = [p.decode("utf-8", errors="replace") for p in raw.split(b"\x00") if p]
    return [_normalize_rel(p) for p in parts]


def _read_text_file(path: Path, *, max_bytes: int = 400_000) -> tuple[str | None, str | None]:
    try:
        raw = path.read_bytes()[:max_bytes]
    except OSError as exc:
        return None, f"read error: {exc}"
    if _is_probably_binary(raw[:8192]):
        return None, "binary"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        try:
            return raw.decode("utf-8", errors="replace"), None
        except Exception as exc:  # noqa: BLE001
            return None, f"decode error: {exc}"


def _collect_candidate_rels(root: Path, allowed_paths: Sequence[str] | None) -> list[str]:
    tracked = _tracked_files(root)
    for name in ('AGENTS.md', 'CLAUDE.md'):
        if name not in tracked and (root / name).is_file():
            tracked.insert(0, name)
    rules = root / '.cursor/rules'
    if rules.is_dir():
        for file in sorted(rules.iterdir()):
            rel = file.relative_to(root).as_posix()
            if file.is_file() and file.suffix in ('.mdc', '.md') and rel not in tracked:
                tracked.insert(0, rel)
    # Prefer priority docs even if under docs/
    priority: list[str] = []
    rest: list[str] = []
    for rel in tracked:
        name = Path(rel).name
        if name in _PRIORITY_BASENAMES or rel.startswith('.cursor/rules/'):
            priority.append(rel)
        else:
            rest.append(rel)
    # Stable: priority first, then alphabetical tracked text-ish
    ordered = priority + sorted(rest)
    if allowed_paths:
        # Explicit allowlist wins: do NOT auto-pull MAP/README outside scope
        # (large priority dumps break CDP insert budgets on tight UI tasks).
        filtered = [r for r in ordered if _path_in_allowlist(r, allowed_paths)]
        return filtered
    return ordered


def bridge_service_outputs(root: Path) -> set[str]:
    """Bridge's own disposable-hello artifact. Not user WIP."""
    root = Path(root)
    if not root.name.startswith("hello_"):
        return set()
    check = root / "check_result.py"
    try:
        text = check.read_text(encoding="utf-8")
    except OSError:
        return set()
    if "hello_dispatcher.txt" in text and "GPT_CURSOR_BRIDGE_OK" in text:
        return {"hello_dispatcher.txt"}
    return set()


def paths_blocking_reuse(project: Path, dirty: Sequence[str]) -> list[str]:
    """Dirty paths that still forbid reuse. Service output and bytecode do not."""
    ignored = bridge_service_outputs(project)
    blocking: list[str] = []
    for rel in dirty:
        norm = _normalize_rel(str(rel).strip().strip('"'))
        if norm in ignored or _is_ephemeral_rel(norm):
            continue
        blocking.append(str(rel))
    return blocking


def build_baseline(root: Path, allowed_paths: Sequence[str] | None) -> dict[str, Any]:
    ignored = bridge_service_outputs(root)
    dirty = [
        rel for rel in git_status_paths(root)
        if _normalize_rel(rel) not in ignored and not _is_ephemeral_rel(rel)
    ]
    hashes: dict[str, str] = {}
    for rel in dirty:
        p = root / rel
        if p.is_file() and not p.is_symlink():
            h = file_content_hash(p)
            if h:
                hashes[rel] = h
    return {
        "dirty": dirty,
        "file_hashes": hashes,
        "allowed_paths": [ _normalize_rel(a) for a in (allowed_paths or ()) ],
        "head_revision": subprocess.check_output(
            ['git','--no-optional-locks','rev-parse','HEAD'],cwd=root,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).decode().strip(),
    }


def prepare_project(
    project: str | Path,
    goal: str,
    chrome_session_id: str,
    test_cmd: str,
    allowed_paths: Sequence[str] | None = None,
    *,
    char_budget: int = CONTEXT_CHAR_BUDGET,
) -> ProjectPreview:
    """Build consent preview. Never sends to Chrome; never mutates the project.

    Returns a frozen :class:`ProjectPreview`. On hard validation failure
    ``error`` is set and ``secrets_detected`` / empty payload may apply —
    caller must not send when ``error`` or ``secrets_detected``.
    """
    omissions: list[Omission] = []
    proj = Path(project).expanduser()
    try:
        proj = proj.resolve()
    except OSError as exc:
        return _error_preview(
            project=str(project),
            goal=goal,
            chrome_session_id=chrome_session_id,
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            error=f"cannot resolve project path: {exc}",
        )

    if not proj.is_dir():
        return _error_preview(
            project=str(proj),
            goal=goal,
            chrome_session_id=chrome_session_id,
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            error="project path is not a directory",
        )

    git_root = resolve_git_root(proj)
    if git_root is None:
        return _error_preview(
            project=str(proj),
            goal=goal,
            chrome_session_id=chrome_session_id,
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            error="selected path is not a git root (or belongs to a parent repo)",
        )

    pin = (chrome_session_id or "").strip()
    if not pin:
        return _error_preview(
            project=str(proj),
            goal=goal,
            chrome_session_id="",
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            error="chrome_session_id (pinned conversation) is required",
            git_root=str(git_root),
        )

    goal_s = (goal or "").strip()
    if not goal_s:
        return _error_preview(
            project=str(proj),
            goal="",
            chrome_session_id=pin,
            test_cmd=test_cmd,
            allowed_paths=allowed_paths,
            error="goal is required",
            git_root=str(git_root),
        )

    allow = tuple(_normalize_rel(a) for a in (allowed_paths or ()) if str(a).strip())
    # Path traversal / outside project in allowlist
    for a in allow:
        if ".." in Path(a).parts or a.startswith("/") or re.match(r"^[a-zA-Z]:", a):
            return _error_preview(
                project=str(proj),
                goal=goal_s,
                chrome_session_id=pin,
                test_cmd=test_cmd,
                allowed_paths=allow,
                error=f"allowed_paths entry escapes project: {a}",
                git_root=str(git_root),
            )

    baseline = build_baseline(git_root, allow)
    dirty = tuple(baseline.get("dirty") or ())

    # Consent is project-wide by default; ALL pre-existing dirty paths remain read-only.
    effective_allow = list(allow) or ['.']

    sections: list[str] = []
    included: list[str] = []
    secrets_hit = False
    used = 0

    header = (
        f"# Project loop context\n"
        f"project: {git_root}\n"
        f"goal: {goal_s}\n"
        f"chrome_session_id: {pin}\n"
        f"test_cmd: {(test_cmd or '').strip()}\n"
        f"dirty_paths: {list(dirty)}\n"
    )
    sections.append(header)
    used += len(header)

    status_blob = "\n".join(dirty) if dirty else "(clean)"
    status_sec = f"\n## git status (paths)\n{status_blob}\n"
    if used + len(status_sec) <= char_budget:
        sections.append(status_sec)
        used += len(status_sec)
    else:
        omissions.append(Omission("git status", "char budget"))

    candidates = _collect_candidate_rels(git_root, effective_allow if allow else None)
    # Also include dirty files for read-context even if not in allow (foreign WIP = read only)
    for d in dirty:
        if d not in candidates:
            candidates.append(d)

    priority_included: list[str] = []
    for rel in candidates:
        if used >= char_budget:
            omissions.append(Omission(rel, "char budget"))
            continue
        name = Path(rel).name
        if name in _EXCLUDE_DIR_NAMES or any(p in rel.replace("\\", "/") for p in ("/.git/",)):
            omissions.append(Omission(rel, "excluded path"))
            continue
        if _looks_excluded_name(name) or _looks_excluded_name(rel):
            omissions.append(Omission(rel, "secret/credential name pattern"))
            continue
        parts = Path(rel).parts
        if any(p in _EXCLUDE_DIR_NAMES for p in parts):
            omissions.append(Omission(rel, "excluded directory"))
            continue
        full = git_root / rel
        try:
            if not full.exists():
                omissions.append(Omission(rel, "missing on disk"))
                continue
            if full.is_dir():
                omissions.append(Omission(rel, "directory"))
                continue
            if _is_symlink_outside(full, git_root):
                omissions.append(Omission(rel, "symlink/junction outside project"))
                continue
            if full.is_symlink():
                # symlink inside project still skip content for safety if points weird
                try:
                    if full.resolve().parent != full.parent and git_root not in full.resolve().parents:
                        omissions.append(Omission(rel, "symlink outside project"))
                        continue
                except OSError:
                    omissions.append(Omission(rel, "symlink resolve failed"))
                    continue
            suffix = full.suffix.lower()
            if suffix and suffix not in _TEXT_SUFFIXES and name not in _PRIORITY_BASENAMES:
                omissions.append(Omission(rel, f"non-text suffix {suffix or '(none)'}"))
                continue
        except OSError as exc:
            omissions.append(Omission(rel, f"stat error: {exc}"))
            continue

        text, reason = _read_text_file(full)
        if text is None:
            omissions.append(Omission(rel, reason or "unreadable"))
            continue
        secret_hits = detect_secrets(text)
        if secret_hits:
            secrets_hit = True
            omissions.append(Omission(rel, f"secret pattern: {secret_hits[0]}"))
            continue

        block = f"\n## file: {rel}\n```\n{text}\n```\n"
        if used + len(block) > char_budget:
            # try truncated with explicit omission note
            remain = char_budget - used - len(f"\n## file: {rel}\n```\n\n```\n[omitted: char budget]\n")
            if remain < 200:
                omissions.append(Omission(rel, "char budget"))
                continue
            truncated = text[:remain]
            block = (
                f"\n## file: {rel}\n```\n{truncated}\n```\n"
                f"[omitted remainder of {rel}: char budget]\n"
            )
            omissions.append(Omission(rel, "char budget (partial include)"))
        sections.append(block)
        used += len(block)
        included.append(rel)
        if name in _PRIORITY_BASENAMES:
            priority_included.append(rel)

    payload = "".join(sections)
    # Final whole-payload secret scan
    if detect_secrets(payload):
        secrets_hit = True

    scope = {
        "allowed_paths": list(effective_allow),
        "dirty_read_only": list(dirty),
        "project": str(git_root),
    }
    manifest = {
        "included_files": included,
        "omission_count": len(omissions),
        "char_budget": char_budget,
        "chars_used": len(payload),
        "priority_files": priority_included,
    }
    content_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    err = None
    if secrets_hit:
        err = "secrets_detected: refuse send"

    return ProjectPreview(
        project=str(git_root),
        goal=goal_s,
        chrome_session_id=pin,
        test_cmd=(test_cmd or "").strip(),
        allowed_paths=tuple(effective_allow),
        payload=payload if not secrets_hit else "",
        manifest=manifest,
        baseline=baseline,
        scope=scope,
        content_hash=content_hash,
        omissions=tuple(omissions),
        secrets_detected=secrets_hit,
        git_root=str(git_root),
        dirty_paths=dirty,
        error=err,
    )


def verify_preview_unchanged(preview: ProjectPreview) -> str | None:
    """Re-hash live context; if snapshot drifted before approval → needs_user."""
    fresh = prepare_project(
        preview.project,
        preview.goal,
        preview.chrome_session_id,
        preview.test_cmd,
        allowed_paths=preview.allowed_paths,
    )
    if fresh.error and fresh.error != preview.error:
        return f"preview rebuild error: {fresh.error}"
    if fresh.content_hash != preview.content_hash:
        return "preview snapshot changed before approval"
    return None


def check_scope_after_execute(
    root: Path,
    *,
    baseline: dict[str, Any],
    allowed_paths: Sequence[str],
) -> str | None:
    """After Cursor execute: foreign dirty hashes must be unchanged; new diffs only in allowlist."""
    old_hashes: dict[str, str] = dict(baseline.get("file_hashes") or {})
    old_dirty = set(baseline.get("dirty") or [])
    allow = list(allowed_paths or [])
    foreign = list(old_dirty)

    for rel in foreign:
        p = root / rel
        if not p.exists():
            if old_hashes.get(rel):
                return f"foreign dirty path disappeared: {rel}"
            continue
        h = file_content_hash(p)
        if h is None:
            return f"cannot hash foreign dirty path: {rel}"
        if old_hashes.get(rel) and h != old_hashes[rel]:
            return f"foreign dirty path changed by executor: {rel}"

    now_dirty = set(git_status_paths(root))
    for rel in sorted(now_dirty - old_dirty):
        if _is_ephemeral_rel(rel):
            continue
        if not _path_in_allowlist(rel, allow):
            return f"new change outside permitted paths: {rel}"
    for rel in sorted(now_dirty & old_dirty):
        if rel in foreign:
            continue
        if _is_ephemeral_rel(rel):
            continue
        if not _path_in_allowlist(rel, allow):
            # Already dirty + not allowed: content must stay at baseline hash
            p = root / rel
            if p.is_file():
                h = file_content_hash(p)
                if old_hashes.get(rel) and h != old_hashes[rel]:
                    return f"non-permitted dirty path changed: {rel}"
    return None


def scoped_diff_excerpt(root: Path, *, allowed_paths: Sequence[str], baseline: dict[str, Any] | None = None, limit: int = 12_000) -> tuple[str, list[str]]:
    """Return (diff_text, omissions)."""
    omissions: list[str] = []
    protected = set((baseline or {}).get("dirty") or [])
    changed = [p for p in git_status_paths(root) if p not in protected and _path_in_allowlist(p, allowed_paths)]
    if not changed:
        return "", omissions
    try:
        proc = subprocess.run(
            ["git", "diff", "HEAD", "--", *changed],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        diff = proc.stdout or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", [f"git diff failed: {exc}"]
    # untracked new files under allowlist
    for rel in changed:
        if not _path_in_allowlist(rel, allowed_paths):
            continue
        p = root / rel
        if p.is_file() and rel not in diff:
            text, reason = _read_text_file(p, max_bytes=8_000)
            if text is None:
                omissions.append(f"{rel}: {reason}")
                continue
            diff += f"\n--- /dev/null\n+++ b/{rel}\n{text}\n"
    if detect_secrets(diff):
        return "", ["diff omitted: secret pattern detected"]
    if len(diff) > limit:
        omissions.append(f"diff truncated to {limit} chars")
        diff = diff[:limit] + f"\n[omitted: diff char limit {limit}]\n"
    return diff, omissions


def _error_preview(
    *,
    project: str,
    goal: str,
    chrome_session_id: str,
    test_cmd: str,
    allowed_paths: Sequence[str] | None,
    error: str,
    git_root: str = "",
) -> ProjectPreview:
    allow = tuple(_normalize_rel(a) for a in (allowed_paths or ()) if str(a).strip())
    return ProjectPreview(
        project=project,
        goal=goal or "",
        chrome_session_id=chrome_session_id or "",
        test_cmd=(test_cmd or "").strip(),
        allowed_paths=allow,
        payload="",
        manifest={},
        baseline={},
        scope={},
        content_hash="",
        omissions=(),
        secrets_detected=False,
        git_root=git_root,
        dirty_paths=(),
        error=error,
    )
