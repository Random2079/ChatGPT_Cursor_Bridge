"""B-IMG.4: visual attachments — validation, command grammar, refusal, text compatibility."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.multi_agent import ParsedCommand
from cli_dispatcher.visual_attachment import (
    ImageAttachment,
    load_image,
    resolve_for_task,
    store_image,
)

# minimal valid PNG (2x2)
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000020806000000"
    "72b60d240000001849444154789c636460606060f80f0000050001ff"
    "9d5b0e1d0000000049454e44ae426082"
)


def test_store_image_writes_sha_named_file(tmp_path: Path):
    att = store_image(PNG, root=tmp_path, source="extension")
    assert att.sha256 == hashlib.sha256(PNG).hexdigest()
    assert att.bytes == len(PNG)
    assert Path(att.path).is_file()
    assert Path(att.path).name == att.sha256[:32] + ".png"
    assert att.source == "extension"


def test_store_image_rejects_non_png_and_empty(tmp_path: Path):
    with pytest.raises(ValueError, match="image_empty"):
        store_image(b"", root=tmp_path)
    with pytest.raises(ValueError, match="image_not_png"):
        store_image(b"not a png at all", root=tmp_path)


def test_store_image_is_idempotent(tmp_path: Path):
    first = store_image(PNG, root=tmp_path)
    second = store_image(PNG, root=tmp_path)
    assert first.path == second.path
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_load_image_verifies_sha(tmp_path: Path):
    att = store_image(PNG, root=tmp_path)
    assert load_image(att.path).sha256 == att.sha256
    with pytest.raises(ValueError, match="image_sha_mismatch"):
        load_image(att.path, expect_sha256="0" * 64)


def test_load_image_missing(tmp_path: Path):
    with pytest.raises(ValueError, match="image_missing"):
        load_image(tmp_path / "nope.png")


def test_resolve_requires_image_when_mandatory():
    resolved, refusal = resolve_for_task([], required=True)
    assert resolved == []
    assert refusal == "image_required"


def test_resolve_empty_is_fine_when_optional():
    resolved, refusal = resolve_for_task([], required=False)
    assert resolved == []
    assert refusal == ""


def test_resolve_rejects_bad_file(tmp_path: Path):
    bad = tmp_path / "x.png"
    bad.write_bytes(b"garbage")
    resolved, refusal = resolve_for_task([str(bad)], required=True)
    assert resolved == []
    assert refusal == "image_not_png"


# ---------------- command grammar ----------------

def test_command_parses_single_image():
    text = "@bridge\ntarget: Codex\nimage: C:\\Dev\\DS\\a.png\nDo the thing\n@endbridge"
    cmd = parse_addressed_command(text)
    assert cmd.target == "Codex"
    assert cmd.images == ("C:\\Dev\\DS\\a.png",)
    assert cmd.body == "Do the thing"


def test_command_parses_multiple_images():
    text = ("@bridge\ntarget: Codex\nimage: C:\\Dev\\a.png\nimage: C:\\Dev\\b.png\nGo\n@endbridge")
    cmd = parse_addressed_command(text)
    assert cmd.images == ("C:\\Dev\\a.png", "C:\\Dev\\b.png")


def test_command_rejects_bad_image_path():
    text = "@bridge\ntarget: Codex\nimage: not-a-path.txt\nGo\n@endbridge"
    with pytest.raises(ValueError):
        parse_addressed_command(text)


def test_text_only_command_has_no_images():
    cmd = parse_addressed_command("@bridge\ntarget: Codex\nPlain text task\n@endbridge")
    assert cmd.images == ()
    assert cmd.body == "Plain text task"


def test_old_command_without_image_still_parses():
    """Text transport compatibility: the pre-existing grammar must not change."""
    cmd = parse_addressed_command(
        "@bridge\ntarget: CursorCLI\nmodel: fixture[fast]\nmode: ask\nЗадача\n@endbridge")
    assert cmd.target == "CursorCLI"
    assert cmd.model == "fixture[fast]"
    assert cmd.mode == "ask"
    assert cmd.images == ()


def test_parsedcommand_carries_images_through_auto_transfer():
    text = "@bridge\ntarget: Codex\nimage: C:\\Dev\\a.png\nTask\n@endbridge"
    cmd = parse_addressed_command(text)
    assert isinstance(cmd, ParsedCommand)
    assert cmd.images == ("C:\\Dev\\a.png",)


def test_attachment_meta_shape():
    att = ImageAttachment(path="C:\\x.png", sha256="a" * 64, bytes=10, source="ext")
    meta = att.as_meta(delivered="attached")
    assert meta == {"path": "C:\\x.png", "sha256": "a" * 64, "bytes": 10,
                    "source": "ext", "delivered": "attached"}


# ---------------- visual: automation (B-IMG.5) ----------------

def test_command_parses_visual_id():
    cmd = parse_addressed_command(
        "@bridge\ntarget: Codex\nvisual: dashboard03\nОпиши макет\n@endbridge")
    assert cmd.target == "Codex"
    assert cmd.visual == "dashboard03"
    assert cmd.images == ()
    assert cmd.body == "Опиши макет"


def test_command_rejects_bad_visual_id():
    for bad in ("visual: bad id!", "visual: ", "visual: a\nvisual: b"):
        with pytest.raises(ValueError):
            parse_addressed_command("@bridge\ntarget: Codex\n%s\nTask\n@endbridge" % bad)


def test_command_rejects_visual_and_image_together():
    with pytest.raises(ValueError):
        parse_addressed_command(
            "@bridge\ntarget: Codex\nvisual: a\nimage: C:\\Dev\\a.png\nTask\n@endbridge")


def test_visual_command_keeps_text_command_compatible():
    """A plain command must still carry no visual and no images."""
    cmd = parse_addressed_command("@bridge\ntarget: Codex\nPlain task\n@endbridge")
    assert cmd.visual is None
    assert cmd.images == ()
    assert cmd.body == "Plain task"
