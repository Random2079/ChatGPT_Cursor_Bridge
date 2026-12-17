"""B-IMG.4 — visual attachments for executor tasks.

Keeps the image on disk, verifies its SHA-256, and returns metadata that is written into
the task history. Text-only tasks are unaffected: an empty list means "no attachment".
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

MAX_IMAGE_BYTES = 12 * 1024 * 1024


@dataclass(frozen=True)
class ImageAttachment:
    path: str
    sha256: str
    bytes: int
    source: str = ''

    def as_meta(self, *, delivered: str = 'pending') -> dict:
        return dict(path=self.path, sha256=self.sha256, bytes=self.bytes,
                    source=self.source, delivered=delivered)

    def public(self) -> dict:
        """History copy: no absolute path leakage beyond what the owner already has."""
        return self.as_meta()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def is_png(head: bytes) -> bool:
    return head[:8] == b'\x89PNG\r\n\x1a\n'


def store_image(data: bytes, *, root: Path, source: str = '') -> ImageAttachment:
    """Persist a captured PNG under ``root`` keyed by its own hash. Raises ValueError."""
    if not data:
        raise ValueError('image_empty')
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError('image_too_large')
    if not is_png(data):
        raise ValueError('image_not_png')
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    path = root / (digest[:32] + '.png')
    if path.exists() and path.stat().st_size == len(data):
        # Same content already stored — reuse, but still verify.
        if sha256_file(path) != digest:
            raise ValueError('image_store_mismatch')
    else:
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(data)
        tmp.replace(path)
        if sha256_file(path) != digest:
            path.unlink(missing_ok=True)
            raise ValueError('image_store_mismatch')
    return ImageAttachment(path=str(path), sha256=digest, bytes=len(data), source=source)


def load_image(path: str | Path, *, expect_sha256: str = '') -> ImageAttachment:
    """Validate an existing file before it is handed to an executor."""
    p = Path(path)
    if not p.is_file():
        raise ValueError('image_missing')
    size = p.stat().st_size
    if size == 0 or size > MAX_IMAGE_BYTES:
        raise ValueError('image_size_invalid')
    with p.open('rb') as handle:
        if not is_png(handle.read(8)):
            raise ValueError('image_not_png')
    digest = sha256_file(p)
    if expect_sha256 and digest != expect_sha256:
        raise ValueError('image_sha_mismatch')
    return ImageAttachment(path=str(p), sha256=digest, bytes=size)


def resolve_for_task(paths, *, required: bool = False) -> tuple[list[ImageAttachment], str]:
    """Validate all attachments. Returns (attachments, refusal_reason).

    A task that declares the image mandatory must never run without it.
    """
    items = [p for p in (paths or []) if p]
    if not items:
        return [], ('image_required' if required else '')
    resolved: list[ImageAttachment] = []
    for raw in items:
        try:
            resolved.append(load_image(raw))
        except ValueError as exc:
            return [], str(exc)
    return resolved, ''
