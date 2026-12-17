"""Loader for the shared marker-capture JS (extension and Bridge use one copy)."""
from __future__ import annotations

import threading
from pathlib import Path

_JS_PATH = Path(__file__).with_name('capture_markers.js')
_cache: dict[str, str] = {}
_lock = threading.Lock()


def capture_markers_js() -> str:
    key = str(_JS_PATH)
    with _lock:
        if key not in _cache:
            _cache[key] = _JS_PATH.read_text(encoding='utf-8')
        return _cache[key]
