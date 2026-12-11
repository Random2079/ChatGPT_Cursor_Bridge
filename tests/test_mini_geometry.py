"""Canonical mini DIP contract: 280–400 × Home 680, host.size on every dock path."""
from cli_dispatcher.mini_geometry import (
    BASE_HEIGHT,
    BASE_WIDTH,
    DEFAULT_SIZE,
    MAX_WIDTH,
    MIN_WIDTH,
    clamp_size,
    parse_size,
)
from cli_dispatcher.window_behavior import dock_rect


def test_default_and_clamp_contract():
    assert DEFAULT_SIZE == (450, 680) == (BASE_WIDTH, BASE_HEIGHT)
    assert clamp_size(200, 100) == (280, 320)
    assert clamp_size(720, 2000) == (520, 900)
    assert clamp_size(450, 560) == (450, 560)
    assert parse_size(None) == DEFAULT_SIZE
    assert parse_size([430, 480]) == (430, 480)
    assert parse_size(['x', 1]) == DEFAULT_SIZE


def test_dock_rect_uses_host_size_not_legacy_330x420():
    area = (0, 0, 1920, 1080)
    x, y, w, h = dock_rect(area, (100, 100), 'right', 1.0, size=(450, 560))
    assert (w, h) == (450, 560)
    assert x == 1920 - 450
    # Missing size falls back to baseline Home, never 330×420.
    _, _, dw, dh = dock_rect(area, (0, 0), 'left', 1.0, size=None)
    assert (dw, dh) == (450, 680)


def test_dock_rect_shrinks_native_viewport_to_work_area():
    area = (0, 0, 400, 400)
    x, y, w, h = dock_rect(area, (0, 0), 'left', 1.0, size=(450, 560))
    assert w == 400  # capped by work area width
    assert h == 400  # native viewport only; CSS scroll stays in .mini-page
    assert y == 0


def test_dpi_scales_physical_pixels():
    area = (0, 0, 2880, 1620)
    _, _, w, h = dock_rect(area, (0, 0), 'left', 1.5, size=(450, 560))
    assert (w, h) == (int(450 * 1.5), int(560 * 1.5))
    assert MIN_WIDTH <= MAX_WIDTH


def test_expanded_window_fits_monitor_at_high_dpi_without_changing_edge_handle():
    area = (-1000, 40, 0, 690)
    position = (-450, 150)
    assert dock_rect(area, position, 'right', 1.5, expanded=True) == (-1000, 40, 1000, 650)
    assert dock_rect(area, position, 'right', 1.5, True, expanded=True) == dock_rect(
        area, position, 'right', 1.5, True)
