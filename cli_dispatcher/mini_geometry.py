"""Canonical DIP geometry for the Bridge mini overlay.

One source for create / restore / resize / dock timer. Product range is 280–400
wide; Home baseline height is 560. Never silently fall back to 330×420.
"""
from __future__ import annotations

MIN_WIDTH = 280
BASE_WIDTH = 338
MAX_WIDTH = 400
MIN_HEIGHT = 320
BASE_HEIGHT = 560
MAX_HEIGHT = 900
DEFAULT_SIZE = (BASE_WIDTH, BASE_HEIGHT)


def clamp_size(width, height) -> tuple[int, int]:
    if type(width) is not int or type(height) is not int:
        raise ValueError('Неверный размер пульта')
    return (
        max(MIN_WIDTH, min(MAX_WIDTH, width)),
        max(MIN_HEIGHT, min(MAX_HEIGHT, height)),
    )


def parse_size(value, fallback=DEFAULT_SIZE) -> tuple[int, int]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return clamp_size(int(value[0]), int(value[1]))
        except (TypeError, ValueError):
            pass
    return clamp_size(int(fallback[0]), int(fallback[1]))
