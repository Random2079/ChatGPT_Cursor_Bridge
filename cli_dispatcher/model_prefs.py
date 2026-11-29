"""Per-provider model overrides for Dispatcher CLI calls.

Does NOT rewrite ~/.codex/config.toml. Empty override = let the CLI use its
own default/config. Non-empty → pass ``--model`` / ``-m`` on that invocation.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

from cli_dispatcher.model_info import read_codex_config_model, read_cursor_env_model
from cli_dispatcher.session_store import default_data_dir

# Soft fallbacks if ~/.codex/models_cache.json missing.
# ChatGPT-account Codex rejects many API ids (gpt-5.4/o3/…); prefer cache.
CODEX_SUGGESTIONS = (
    "",  # = config / CLI default
    "gpt-6-astra",
    "gpt-6-luna",
    "gpt-6.1-sol",
    "gpt-6-sol",
    "gpt-5.6-luna",
    "gpt-5.6-terra",
    "gpt-5.6-sol",
    "gpt-reserve",
)

# Verified locally by Cursor CLI; other choices come only from its catalog.
CURSOR_SUGGESTIONS = ("", "auto", "composer-2.5")
_CURSOR_CATALOG_LOCK = threading.RLock()
_CURSOR_CATALOG_TTL = 300


class ModelPrefs:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "models.json")
        self._data: dict[str, str] = {"Codex": "", "Cursor": ""}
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
        for key in ("Codex", "Cursor"):
            val = raw.get(key)
            if isinstance(val, str):
                self._data[key] = val.strip()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def get(self, provider: str) -> str:
        return (self._data.get(provider) or "").strip()

    def set(self, provider: str, model: str) -> None:
        self._data[provider] = (model or "").strip()
        self.save()

    def effective(self, provider: str) -> str | None:
        """Override if set; else None (CLI default / config)."""
        ov = self.get(provider)
        return ov or None


def read_codex_models_cache(path: Path | None = None) -> list[str]:
    """Ids from Codex desktop cache (what ChatGPT account actually offers)."""
    path = path or (Path.home() / ".codex" / "models_cache.json")
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    models = raw.get("models") if isinstance(raw, dict) else None
    out: list[str] = []
    if isinstance(models, list):
        for item in models:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                for key in ("id", "slug", "model", "model_id"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        out.append(val.strip())
                        break
    # de-dupe preserve order
    seen: set[str] = set()
    uniq: list[str] = []
    for m in out:
        if m not in seen:
            seen.add(m)
            uniq.append(m)
    return uniq


def list_codex_model_choices() -> list[str]:
    cached = read_codex_models_cache()
    out: list[str] = []
    seen: set[str] = set()
    for m in ("", *(cached or CODEX_SUGGESTIONS[1:])):
        if m not in seen:
            out.append(m)
            seen.add(m)
    return out


def cursor_model_catalog(cached: Path, *, refresh=False) -> list[str]:
    """Use only a fresh local cache or a successful CLI response."""
    from cli_dispatcher.atomic_state import write_state
    from cli_dispatcher.multi_agent import MODEL_ID
    from cli_dispatcher.providers.cursor_cli import CREATE_NO_WINDOW, find_agent_cmd

    with _CURSOR_CATALOG_LOCK:
        if not refresh:
            try:
                age = time.time() - cached.stat().st_mtime
                if 0 <= age < _CURSOR_CATALOG_TTL:
                    models = list(dict.fromkeys(cached.read_text(encoding="utf-8").splitlines()))
                    if models and all(MODEL_ID.fullmatch(model) for model in models):
                        return models
            except (OSError, UnicodeError):
                pass
        models = []
        try:
            base = find_agent_cmd()
            if base:
                proc = subprocess.run(
                    [*base, "--list-models"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                    check=False,
                    creationflags=CREATE_NO_WINDOW,
                )
                text = (proc.stdout or "") + "\n" + (proc.stderr or "")
                for line in (text.splitlines() if proc.returncode == 0 else []):
                    line = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', line).strip()
                    model, sep, _ = line.partition(' - ')
                    if sep and MODEL_ID.fullmatch(model):
                        models.append(model)
                if models:
                    models = list(dict.fromkeys(models))
                    cached.parent.mkdir(parents=True, exist_ok=True)
                    write_state(cached, "\n".join(models) + "\n")
                    return models
        except (OSError, subprocess.SubprocessError):
            pass
        raise ValueError('CursorCLI не подтвердил список моделей аккаунта')


def list_cursor_model_choices(*, refresh: bool = False) -> list[str]:
    cached = default_data_dir() / "cursor_models_cache.txt"
    lines: list[str] = []
    if refresh:
        try:
            lines = cursor_model_catalog(cached, refresh=True)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
    if not lines and cached.is_file():
        try:
            lines = [
                ln.strip()
                for ln in cached.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
        except OSError:
            lines = []
    out: list[str] = []
    seen: set[str] = set()
    for m in ("", *(lines or CURSOR_SUGGESTIONS[1:])):
        if m not in seen:
            out.append(m)
            seen.add(m)
    return out


def display_model_label(provider: str, prefs: ModelPrefs) -> str:
    ov = prefs.get(provider)
    if ov:
        return ov
    if provider == "Codex":
        return read_codex_config_model() or "(CLI default)"
    if provider == "Cursor":
        return read_cursor_env_model() or "(CLI default)"
    return "(CLI default)"
