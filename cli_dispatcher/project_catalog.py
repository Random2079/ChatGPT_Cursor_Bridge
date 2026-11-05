"""Persistent project catalog for the «Мои проекты» home screen.

Scans a remembered root (and optional extras) for local project folders.
Does not open Chrome, send messages, or touch real project files beyond listing.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cli_dispatcher.session_store import default_data_dir

# Markers that a directory is a "project" worth listing.
_PROJECT_MARKERS = (
    ".git",
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "requirements.txt",
    "MAP.md",
    "docs/TZ.md",
)


@dataclass
class ProjectBinding:
    path: str
    chrome_session_id: str | None = None
    test_cmd: str = "git status --short"
    last_goal: str = ""
    title: str = ""
    # R3: disposable copy metadata (empty for plain/hello entries).
    kind: str = ""
    source_origin: str = ""
    allowed_paths: list[str] = field(default_factory=list)
    archived: bool = False
    profile: dict[str, Any] = field(default_factory=dict)
    last_task_id: str = ""


@dataclass
class ProjectCatalogData:
    root: str = ""
    extras: list[str] = field(default_factory=list)
    selected: str = ""
    bindings: dict[str, dict[str, Any]] = field(default_factory=dict)
    accepted_versions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    version: int = 1


class ProjectCatalog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "project_catalog.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = ProjectCatalogData()
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        self._data = ProjectCatalogData(
            root=str(raw.get("root") or ""),
            extras=[str(x) for x in (raw.get("extras") or []) if str(x).strip()],
            selected=str(raw.get("selected") or ""),
            bindings={
                str(k): dict(v) for k, v in (raw.get("bindings") or {}).items() if isinstance(v, dict)
            },
            accepted_versions=dict(raw.get("accepted_versions") or {}),
            version=int(raw.get("version") or 1),
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self._data.version,
            "root": self._data.root,
            "extras": list(self._data.extras),
            "selected": self._data.selected,
            "bindings": dict(self._data.bindings),
            "accepted_versions": self._data.accepted_versions,
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def accepted_for(self, identity: str) -> dict:
        versions = self._data.accepted_versions.get(identity) or []
        return dict(versions[-1]) if versions else {}

    def accept_version(self, identity: str, version: dict) -> None:
        versions = self._data.accepted_versions.setdefault(identity, [])
        versions.append(dict(version))
        try:
            self.save()
        except Exception:
            versions.pop()
            raise

    @property
    def root(self) -> str:
        return self._data.root

    @property
    def selected(self) -> str:
        return self._data.selected

    def set_root(self, root: str) -> None:
        self._data.root = str(Path(root)).rstrip("\\/") if root else ""
        self.save()

    def add_extra(self, path: str, *, select: bool = True) -> str:
        resolved = str(Path(path).resolve())
        extras = [x for x in self._data.extras if Path(x).resolve() != Path(resolved)]
        extras.append(resolved)
        self._data.extras = extras
        if select:
            self._data.selected = resolved
        self.save()
        return resolved

    def set_selected(self, path: str) -> None:
        self._data.selected = str(Path(path)) if path else ""
        self.save()

    def binding_for(self, path: str) -> ProjectBinding:
        key = str(Path(path).resolve()) if path else ""
        raw = self._data.bindings.get(key) or self._data.bindings.get(path) or {}
        allowed = raw.get("allowed_paths") or []
        if not isinstance(allowed, list):
            allowed = []
        return ProjectBinding(
            path=key or path,
            chrome_session_id=raw.get("chrome_session_id") or None,
            test_cmd=str(raw.get("test_cmd") or "git status --short"),
            last_goal=str(raw.get("last_goal") or ""),
            title=str(raw.get("title") or Path(path).name if path else ""),
            kind=str(raw.get("kind") or ""),
            source_origin=str(raw.get("source_origin") or ""),
            allowed_paths=[str(x) for x in allowed if str(x).strip()],
            archived=raw.get('archived') is True,
            profile=dict(raw.get('profile') or {}),
            last_task_id=str(raw.get('last_task_id') or ''),
        )

    def update_binding(
        self,
        path: str,
        *,
        chrome_session_id: str | None = None,
        test_cmd: str | None = None,
        last_goal: str | None = None,
        title: str | None = None,
        kind: str | None = None,
        source_origin: str | None = None,
        allowed_paths: list[str] | None = None,
        clear_chrome: bool = False,
        archived: bool | None = None,
        profile: dict | None = None,
        last_task_id: str | None = None,
    ) -> ProjectBinding:
        key = str(Path(path).resolve())
        cur = self.binding_for(key)
        if last_task_id is not None:
            cur.last_task_id = last_task_id
        if archived is not None:
            cur.archived = archived
        if profile is not None:
            cur.profile = profile
        if clear_chrome:
            cur.chrome_session_id = None
        elif chrome_session_id is not None:
            cur.chrome_session_id = chrome_session_id or None
        if test_cmd is not None:
            cur.test_cmd = test_cmd
        if last_goal is not None:
            cur.last_goal = last_goal
        if title is not None:
            cur.title = title
        if kind is not None:
            cur.kind = kind
        if source_origin is not None:
            cur.source_origin = source_origin
        if allowed_paths is not None:
            cur.allowed_paths = [str(x) for x in allowed_paths if str(x).strip()]
        payload = {k: v for k, v in asdict(cur).items() if k != "path" and v not in (None, "", [])}
        # Keep empty list omitted unless explicitly set with values.
        if cur.allowed_paths:
            payload["allowed_paths"] = list(cur.allowed_paths)
        self._data.bindings[key] = payload
        # Keep empty chrome_session_id omitted; path stored as key.
        self.save()
        return cur

    def list_projects(self, *, max_depth: int = 2) -> list[dict[str, str]]:
        """Return [{path, name, source}] for root scan + extras."""
        found: dict[str, dict[str, str]] = {}
        root = self._data.root.strip()
        if root and Path(root).is_dir():
            for item in scan_projects(Path(root), max_depth=max_depth):
                found[item["path"]] = item
        for extra in self._data.extras:
            p = Path(extra)
            if not p.is_dir():
                continue
            key = str(p.resolve())
            found[key] = {
                "path": key,
                "name": p.name,
                "source": "extra",
            }
        items = sorted(found.values(), key=lambda x: x["name"].lower())
        return items


def looks_like_project(path: Path) -> bool:
    if not path.is_dir():
        return False
    name = path.name
    if name.startswith(".") or name in ("node_modules", "__pycache__", "dist", "build", ".venv", "venv"):
        return False
    for marker in _PROJECT_MARKERS:
        if (path / marker).exists():
            return True
    # Nested DS-style folder with code/docs.
    if (path / "cli_dispatcher").is_dir() or (path / "docs").is_dir():
        return True
    return False


def scan_projects(root: Path, *, max_depth: int = 2) -> list[dict[str, str]]:
    """Find project folders under root up to max_depth (0 = root itself)."""
    root = root.resolve()
    results: list[dict[str, str]] = []
    if not root.is_dir():
        return results

    def walk(current: Path, depth: int) -> None:
        if looks_like_project(current):
            results.append(
                {
                    "path": str(current),
                    "name": current.name if current != root else root.name,
                    "source": "root",
                }
            )
            # Still scan children one level for monorepo-style folders.
        if depth >= max_depth:
            return
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for child in children:
            if not child.is_dir():
                continue
            if child.name.startswith(".") or child.name in (
                "node_modules",
                "__pycache__",
                "dist",
                "build",
                ".venv",
                "venv",
                "_ai_sandboxes",
            ):
                # Sandboxes / caches: add explicitly via «Другой…», not auto-scan.
                continue
            walk(child, depth + 1)

    # If root itself is a single project, include it; also scan children.
    walk(root, 0)
    # Deduplicate by resolved path.
    uniq: dict[str, dict[str, str]] = {}
    for item in results:
        try:
            key = str(Path(item["path"]).resolve())
        except OSError:
            key = item["path"]
        item = dict(item)
        item["path"] = key
        uniq[key] = item
    return sorted(uniq.values(), key=lambda x: x["name"].lower())
