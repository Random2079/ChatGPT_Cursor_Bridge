"""B-IMG.7.1 — OUTGOING attachments: images an agent produced, sent back to ChatGPT.

Direction matters (owner requirement):
  * INCOMING  = `visual:` marker capture / task input images → see visual_attachment.py
  * OUTGOING  = files the agent itself created → this module

Transport keeps the 128 KB frame limit: the offer carries only metadata, and the bytes
travel in chunks that the extension reassembles and verifies by SHA-256.

Size policy: up to 10 MiB per file, no forced downscaling. Chunking is what raises the
limit — not recompression.
"""
from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path

MAX_ATTACHMENTS = 3
MAX_FILE_BYTES = 10 * 1024 * 1024          # 10 MiB per file, as agreed
MAX_TOTAL_BYTES = 24 * 1024 * 1024
# Raw bytes per frame. base64 adds 4/3, so ~60 KB → ~80 KB, comfortably under 128 KB.
CHUNK_BYTES = 60 * 1024
ALLOWED_MIME = {'image/png': b'\x89PNG\r\n\x1a\n',
                'image/jpeg': b'\xff\xd8\xff'}

# An agent marks a file it wants returned:  [[attach: C:\path\shot.png]]
ATTACH_MARK = '[[attach:'


@dataclass(frozen=True)
class Attachment:
    name: str
    mime: str
    sha256: str
    bytes: int
    path: str

    @property
    def parts(self) -> int:
        return max(1, -(-self.bytes // CHUNK_BYTES))

    def meta(self) -> dict:
        """Offer payload: metadata only, never the bytes."""
        return dict(name=self.name, mime=self.mime, sha256=self.sha256,
                    bytes=self.bytes, parts=self.parts)

    def chunk(self, index: int) -> dict:
        if not 0 <= index < self.parts:
            raise ValueError('attachment_chunk_out_of_range')
        with Path(self.path).open('rb') as handle:
            handle.seek(index * CHUNK_BYTES)
            raw = handle.read(CHUNK_BYTES)
        return dict(index=index, total=self.parts,
                    data=base64.b64encode(raw).decode('ascii'),
                    final=index == self.parts - 1)


def sniff_mime(head: bytes) -> str:
    for mime, magic in ALLOWED_MIME.items():
        if head.startswith(magic):
            return mime
    return ''


def _safe_name(name: str, mime: str) -> str:
    stem = Path(str(name or 'attachment')).stem
    keep = ''.join(ch for ch in stem if ch.isalnum() or ch in '-_')[:48] or 'attachment'
    return keep + ('.png' if mime == 'image/png' else '.jpg')


def load_attachment(path: Path | str) -> Attachment:
    p = Path(path)
    if not p.is_file():
        raise ValueError('attachment_missing')
    size = p.stat().st_size
    if size == 0 or size > MAX_FILE_BYTES:
        raise ValueError('attachment_too_large')
    with p.open('rb') as handle:
        mime = sniff_mime(handle.read(8))
    if not mime:
        raise ValueError('attachment_not_image')
    digest = hashlib.sha256()
    with p.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return Attachment(name=_safe_name(p.name, mime), mime=mime,
                      sha256=digest.hexdigest(), bytes=size, path=str(p))


def split_outgoing(text: str) -> tuple[str, list[str]]:
    """Pull ``[[attach: PATH]]`` markers out of an agent answer.

    Returns (clean_text, paths). Malformed markers are left in the text untouched so a
    genuine answer is never silently mangled.
    """
    if not isinstance(text, str) or ATTACH_MARK not in text:
        return text or '', []
    kept: list[str] = []
    paths: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(ATTACH_MARK) and stripped.endswith(']]'):
            inner = stripped[len(ATTACH_MARK):-2].strip()
            if inner and len(inner) <= 260:
                paths.append(inner)
                continue
        kept.append(line)
    return '\n'.join(kept).strip(), paths


def collect_attachments(paths, *, existing: int = 0) -> tuple[list[Attachment], str]:
    """Validate a batch of OUTGOING files. Returns (attachments, refusal)."""
    items = [p for p in (paths or []) if p]
    if not items:
        return [], ''
    if existing + len(items) > MAX_ATTACHMENTS:
        return [], 'attachment_count_exceeded'
    out: list[Attachment] = []
    total = 0
    seen: set[str] = set()
    for raw in items:
        try:
            att = load_attachment(raw)
        except ValueError as exc:
            return [], str(exc)
        if att.sha256 in seen:
            continue
        seen.add(att.sha256)
        total += att.bytes
        if total > MAX_TOTAL_BYTES:
            return [], 'attachments_total_too_large'
        out.append(att)
    return out, ''


def wire_payload(attachments: list[Attachment]) -> list[dict]:
    if len(attachments) > MAX_ATTACHMENTS:
        raise ValueError('attachment_count_exceeded')
    return [att.meta() for att in attachments]
