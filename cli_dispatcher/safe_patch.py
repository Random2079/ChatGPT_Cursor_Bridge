"""Validate and apply unified diffs strictly inside a Safe-task worktree."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

MAX_PATCH_BYTES = 200_000
MAX_PATCH_FILES = 12

# Block secret / binary-ish targets even inside worktree.
_BLOCKED_NAME_PARTS = (
    ".env",
    "credentials",
    "secret",
    ".pem",
    ".p12",
    "id_rsa",
    "send_journal.sqlite",
)

_ALLOWED_SUFFIXES = {
    ".py",
    ".pyi",
    ".md",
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
}


@dataclass
class PatchValidation:
    ok: bool
    diff_text: str = ""
    files: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class PatchApplyResult:
    ok: bool
    files: list[str] = field(default_factory=list)
    check_stdout: str = ""
    apply_stdout: str = ""
    error: str | None = None


def parse_diff_block(text: str) -> str | None:
    """Extract first ```diff / ```patch fence (unified diff)."""
    if not text:
        return None
    m = re.search(
        r"```(?:diff|patch)\s*\n(.*?)```",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return None
    body = m.group(1).strip("\n")
    return body if body.strip() else None


def _strip_prefix(path: str) -> str:
    p = path.strip().strip('"').replace("\\", "/")
    if p.startswith("a/") or p.startswith("b/"):
        p = p[2:]
    return p


def extract_paths_from_diff(diff_text: str) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            # diff --git a/foo b/foo
            parts = line.split()
            for token in parts[2:]:
                p = _strip_prefix(token)
                if p and p != "/dev/null" and p not in seen:
                    seen.add(p)
                    paths.append(p)
        elif line.startswith("+++ ") or line.startswith("--- "):
            rest = line[4:].strip()
            if rest == "/dev/null":
                continue
            # drop timestamp tab suffix
            if "\t" in rest:
                rest = rest.split("\t", 1)[0]
            p = _strip_prefix(rest)
            if p and p not in seen:
                seen.add(p)
                paths.append(p)
    return paths


def resolve_inside_worktree(worktree: Path, rel: str) -> Path | None:
    """Return resolved path if strictly inside worktree; else None."""
    if not rel or rel in (".",):
        return None
    # reject absolute / UNC / drive
    if re.match(r"^[a-zA-Z]:", rel) or rel.startswith("/") or rel.startswith("\\\\"):
        return None
    if ".." in Path(rel).parts:
        return None
    wt = worktree.resolve()
    try:
        target = (wt / rel).resolve()
    except (OSError, RuntimeError):
        return None
    try:
        target.relative_to(wt)
    except ValueError:
        return None
    return target


def path_allowed(rel: str) -> str | None:
    """Return error reason if file is not in the allow-policy."""
    low = rel.replace("\\", "/").lower()
    name = Path(low).name
    for part in _BLOCKED_NAME_PARTS:
        if part in low or part in name:
            return f"blocked name/pattern: {part!r}"
    suffix = Path(low).suffix
    if name == ".gitignore":
        return None
    if suffix and suffix not in _ALLOWED_SUFFIXES:
        return f"suffix not allowed: {suffix!r}"
    if not suffix and name not in (".gitignore",):
        # extensionless — only allow known short names
        if name not in ("makefile", "dockerfile", "readme"):
            return "extensionless path not allowed"
    return None


def validate_unified_diff(
    diff_text: str,
    *,
    worktree: Path,
    main_repo: Path | None = None,
) -> PatchValidation:
    raw = (diff_text or "").strip()
    if not raw:
        return PatchValidation(ok=False, error="empty patch")
    if len(raw.encode("utf-8", errors="replace")) > MAX_PATCH_BYTES:
        return PatchValidation(ok=False, error=f"patch too large (>{MAX_PATCH_BYTES} bytes)")
    if "\x00" in raw:
        return PatchValidation(ok=False, error="binary patch rejected")

    paths = extract_paths_from_diff(raw)
    if not paths:
        return PatchValidation(ok=False, error="no file paths found in patch")
    if len(paths) > MAX_PATCH_FILES:
        return PatchValidation(
            ok=False,
            error=f"too many files ({len(paths)} > {MAX_PATCH_FILES})",
        )

    wt = worktree.resolve()
    main = main_repo.resolve() if main_repo else None
    if main is not None and wt == main:
        return PatchValidation(
            ok=False,
            error="refusing to patch main repo path — worktree required",
        )

    for rel in paths:
        reason = path_allowed(rel)
        if reason:
            return PatchValidation(ok=False, error=f"{rel}: {reason}", files=paths)
        resolved = resolve_inside_worktree(wt, rel)
        if resolved is None:
            return PatchValidation(
                ok=False,
                error=f"path escapes worktree or invalid: {rel!r}",
                files=paths,
            )
        if main is not None:
            try:
                resolved.relative_to(main)
                # resolved is under main — only OK if also under worktree which is linked;
                # worktree path is separate directory, so relative_to(main) should fail
                # unless worktree is somehow inside main (unusual). If worktree is sibling
                # under task_worktrees, fine. If somehow resolved equals a file in main:
                if not str(resolved).startswith(str(wt)):
                    return PatchValidation(
                        ok=False,
                        error=f"resolves outside worktree toward main repo: {rel}",
                        files=paths,
                    )
            except ValueError:
                pass  # not under main — good

    # Must look like a unified diff
    if "diff --git " not in raw and "@@" not in raw:
        return PatchValidation(ok=False, error="not a unified diff (missing hunks)", files=paths)

    return PatchValidation(ok=True, diff_text=raw + ("\n" if not raw.endswith("\n") else ""), files=paths)


def apply_unified_diff(
    diff_text: str,
    *,
    worktree: Path,
    main_repo: Path | None = None,
) -> PatchApplyResult:
    """Write patch into worktree and `git apply --check` then `git apply`."""
    v = validate_unified_diff(diff_text, worktree=worktree, main_repo=main_repo)
    if not v.ok:
        return PatchApplyResult(ok=False, error=v.error, files=v.files)

    wt = worktree.resolve()
    if main_repo is not None and wt == main_repo.resolve():
        return PatchApplyResult(ok=False, error="refusing apply on main repo checkout")

    patch_path = wt / ".safe_task_pending.patch"
    try:
        patch_path.write_text(v.diff_text, encoding="utf-8")
    except OSError as exc:
        return PatchApplyResult(ok=False, error=f"cannot write patch file: {exc}", files=v.files)

    def _git(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(wt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    check = _git(["apply", "--check", str(patch_path.name)])
    if check.returncode != 0:
        err = (check.stderr or check.stdout or "git apply --check failed").strip()
        try:
            patch_path.unlink(missing_ok=True)
        except OSError:
            pass
        return PatchApplyResult(
            ok=False,
            files=v.files,
            check_stdout=(check.stdout or "") + (check.stderr or ""),
            error=f"git apply --check failed: {err}",
        )

    apply = _git(["apply", str(patch_path.name)])
    try:
        patch_path.unlink(missing_ok=True)
    except OSError:
        pass
    if apply.returncode != 0:
        err = (apply.stderr or apply.stdout or "git apply failed").strip()
        return PatchApplyResult(
            ok=False,
            files=v.files,
            check_stdout=check.stdout or "",
            apply_stdout=(apply.stdout or "") + (apply.stderr or ""),
            error=f"git apply failed: {err}",
        )

    # Re-verify no accidental change to main repo (status in main should be unrelated)
    if main_repo is not None:
        main = main_repo.resolve()
        # Ensure we did not write via absolute paths into main: compare that changed files
        # under worktree exist and main tip files for those paths were not required.
        for rel in v.files:
            wfile = wt / rel
            if not wfile.exists() and "deleted file" not in v.diff_text:
                # may be ok if patch deleted — skip
                pass
            # If main has same relative path and worktree is separate, main file mtime
            # shouldn't be our concern; block if worktree path somehow equals main file
            mfile = main / rel
            try:
                if wfile.exists() and mfile.exists() and wfile.resolve() == mfile.resolve():
                    return PatchApplyResult(
                        ok=False,
                        files=v.files,
                        error=f"worktree file aliases main repo file: {rel}",
                    )
            except OSError:
                return PatchApplyResult(
                    ok=False,
                    files=v.files,
                    error=f"cannot verify isolation for {rel}",
                )

    return PatchApplyResult(
        ok=True,
        files=v.files,
        check_stdout=check.stdout or "",
        apply_stdout=apply.stdout or "",
    )


def is_post_patch_command_allowed(cmd: str) -> str | None:
    """After a patch apply, only test/status/diff-like commands may run."""
    denied = None
    # reuse deny list via caller; here allowlist
    low = cmd.strip().lower()
    allow_tokens = (
        "pytest",
        "unittest",
        "git status",
        "git diff",
        "git log",
        "python -m pytest",
        "npm test",
        "npm run test",
    )
    if any(t in low for t in allow_tokens):
        return None
    return "after patch only test/status/diff commands are allowed"
