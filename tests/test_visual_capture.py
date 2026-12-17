"""B-IMG.5: visual attachment validation — extension captures, Bridge only validates.

Architecture under test: capture happens in the Chrome extension (chrome.debugger behind
Native Messaging); the Bridge receives `visual_path` + `visual_sha256` and must refuse
rather than degrade to a text-only task.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from bridge.visual.auto_capture import (
    VisualCaptureError,
    plan_visual,
    validate_extension_capture,
)


def _write_png(path: Path, width: int = 798, height: int = 217, size: int = 3000) -> bytes:
    raw = bytearray(size)
    raw[0:8] = b"\x89PNG\r\n\x1a\n"
    raw[16:20] = width.to_bytes(4, "big")
    raw[20:24] = height.to_bytes(4, "big")
    for i in range(24, size):
        raw[i] = i & 0xFF
    path.write_bytes(bytes(raw))
    return bytes(raw)


def test_valid_capture_accepted(tmp_path: Path):
    png = tmp_path / "block.png"
    data = _write_png(png)
    shot = validate_extension_capture(str(png), hashlib.sha256(data).hexdigest(), marker_id="dash")
    assert shot.path == str(png)
    assert shot.sha256 == hashlib.sha256(data).hexdigest()
    assert shot.bytes == len(data)
    assert shot.marker_id == "dash"


def test_sha_mismatch_refused(tmp_path: Path):
    png = tmp_path / "block.png"
    _write_png(png)
    with pytest.raises(VisualCaptureError) as exc:
        validate_extension_capture(str(png), "0" * 64)
    assert exc.value.reason == "image_sha_mismatch"


def test_missing_file_refused(tmp_path: Path):
    with pytest.raises(VisualCaptureError) as exc:
        validate_extension_capture(str(tmp_path / "nope.png"), "0" * 64)
    assert exc.value.reason == "image_missing"


def test_non_png_refused(tmp_path: Path):
    bad = tmp_path / "x.png"
    bad.write_bytes(b"not a png at all, definitely not")
    with pytest.raises(VisualCaptureError) as exc:
        validate_extension_capture(str(bad), "")
    assert exc.value.reason == "image_not_png"


def test_tiny_file_refused(tmp_path: Path):
    small = tmp_path / "tiny.png"
    small.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 10)
    with pytest.raises(VisualCaptureError) as exc:
        validate_extension_capture(str(small), "")
    assert exc.value.reason == "incomplete_png"


def test_no_sha_still_validates_file(tmp_path: Path):
    """Extension may omit the hash; the file itself must still be a real PNG."""
    png = tmp_path / "block.png"
    data = _write_png(png)
    shot = validate_extension_capture(str(png), "")
    assert shot.sha256 == hashlib.sha256(data).hexdigest()


# ---------------- plan_visual: the no-text-fallback guarantee ----------------

def test_plan_without_visual_is_text_task():
    images, refusal = plan_visual(None, visual_path="", visual_sha256="")
    assert images == () and refusal is None


def test_plan_refuses_when_extension_sent_nothing():
    images, refusal = plan_visual("dash", visual_path="", visual_sha256="")
    assert images == ()
    assert refusal["reason"] == "visual_not_captured"


def test_plan_refuses_on_sha_mismatch(tmp_path: Path):
    png = tmp_path / "block.png"
    _write_png(png)
    images, refusal = plan_visual("dash", visual_path=str(png), visual_sha256="a" * 64)
    assert images == ()
    assert refusal["reason"] == "image_sha_mismatch"


def test_plan_returns_path_on_success(tmp_path: Path):
    png = tmp_path / "block.png"
    data = _write_png(png)
    images, refusal = plan_visual("dash", visual_path=str(png),
                                  visual_sha256=hashlib.sha256(data).hexdigest())
    assert refusal is None
    assert images == (str(png),)


# ---------------- architecture guard: no CDP dependency ----------------

def test_bridge_module_has_no_cdp_dependency():
    """The owner requirement: no port 9222, no SyncCdp in the visual path."""
    import inspect
    import bridge.visual.auto_capture as mod

    source = inspect.getsource(mod)
    for forbidden in ("SyncCdp", "captureScreenshot", "9222", "list_chatgpt_chats",
                      "connect_over_cdp"):
        assert forbidden not in source, f"visual path must not depend on {forbidden}"


def test_capture_service_module_is_gone():
    """The CDP-based service was replaced by the extension path."""
    import importlib.util

    assert importlib.util.find_spec("cli_dispatcher.visual_capture_service") is None
