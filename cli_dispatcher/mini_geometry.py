"""Canonical DIP geometry for the Bridge mini overlay.

Shared DIP sizes for the compact Home and expanded secondary pages.
"""
from __future__ import annotations

MIN_WIDTH = 280
BASE_WIDTH = 338
MAX_WIDTH = 400
MIN_HEIGHT = 320
BASE_HEIGHT = 680
MAX_HEIGHT = 900
DEFAULT_SIZE = (BASE_WIDTH, BASE_HEIGHT)
# Secondary pages (Tasks etc.) grow sideways; Home height stays the baseline.
EXPANDED_SIZE = (760, BASE_HEIGHT)
EXPANDED_MIN_WIDTH = 480
EXPANDED_MAX_WIDTH = 1200
EXPANDED_MAX_HEIGHT = 1200


def clamp_size(width, height, *, expanded=False) -> tuple[int, int]:
    if type(width) is not int or type(height) is not int:
        raise ValueError('Неверный размер пульта')
    min_width, max_width = (EXPANDED_MIN_WIDTH, EXPANDED_MAX_WIDTH) if expanded else (MIN_WIDTH, MAX_WIDTH)
    max_height = EXPANDED_MAX_HEIGHT if expanded else MAX_HEIGHT
    return max(min_width, min(max_width, width)), max(MIN_HEIGHT, min(max_height, height))


def parse_size(value, fallback=None, *, expanded=False) -> tuple[int, int]:
    if fallback is None:
        fallback = EXPANDED_SIZE if expanded else DEFAULT_SIZE
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return clamp_size(int(value[0]), int(value[1]), expanded=expanded)
        except (TypeError, ValueError, OverflowError):
            pass
    return clamp_size(int(fallback[0]), int(fallback[1]), expanded=expanded)
