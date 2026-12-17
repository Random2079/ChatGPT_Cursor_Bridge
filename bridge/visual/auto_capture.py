"""B-IMG.5 — validation of visual attachments passed BY THE EXTENSION.

Architecture note (owner requirement): automatic capture runs inside the Chrome extension
(`capture_markers.js` + `chrome.debugger`), which already observes the pinned chat through
Native Messaging. The Bridge receives only `visual_path` + `visual_sha256` and validates
them — it never opens a CDP port and never starts a second Chrome.

A task that declared `visual:` never degrades to text: any failure returns a refusal.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


class VisualCaptureError(RuntimeError):
    """Refusal with a stable, user-facing reason code."""

    def __init__(self, reason: str, detail: str = '') -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail

    def public(self) -> dict:
        return dict(reason=self.reason, detail=self.detail)


@dataclass(frozen=True)
class CapturedVisual:
    path: str
    sha256: str
    bytes: int
    marker_id: str = ''
    clip: dict | None = None
    scroll_restored: bool = True


def marker_script() -> str:
    """Shared marker module (the extension build copies this exact file)."""
    from bridge.visual import capture_markers_js
    return capture_markers_js()


def validate_extension_capture(path: str, sha256: str, *, marker_id: str = '') -> CapturedVisual:
    """Check a PNG the extension already produced. Raises VisualCaptureError."""
    if not path:
        raise VisualCaptureError('visual_not_captured', 'расширение не передало PNG')
    p = Path(path)
    if not p.is_file():
        raise VisualCaptureError('image_missing', path)
    # Signature first: a 30-byte garbage file is "not a PNG", not "incomplete".
    with p.open('rb') as handle:
        if handle.read(8) != b'\x89PNG\r\n\x1a\n':
            raise VisualCaptureError('image_not_png', path)
    size = p.stat().st_size
    if size < 400:
        raise VisualCaptureError('incomplete_png', f'{size} bytes')
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    if sha256 and digest != sha256:
        raise VisualCaptureError('image_sha_mismatch', f'expected {sha256[:12]}, got {digest[:12]}')
    return CapturedVisual(path=str(p), sha256=digest, bytes=size, marker_id=marker_id)


def plan_visual(
    visual_id: str | None,
    *,
    visual_path: str = '',
    visual_sha256: str = '',
) -> tuple[tuple[str, ...], dict | None]:
    """Decide whether this task needs an image.

    Returns ``(images_tuple, None)`` on success or ``((), refusal)``.
    """
    if not visual_id:
        return (), None
    try:
        shot = validate_extension_capture(visual_path, visual_sha256, marker_id=visual_id)
    except VisualCaptureError as exc:
        return (), exc.public()
    except Exception as exc:  # noqa: BLE001 - never let a bug become a text task
        return (), dict(reason='visual_validation_failed', detail=type(exc).__name__)
    return (shot.path,), None
