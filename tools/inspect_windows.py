"""
Probe visible windows and shallow UIA Copy/Stop controls.

Usage:
  python tools/inspect_windows.py
  python tools/inspect_windows.py --hwnd 123456
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.adapters.uia_live import (  # noqa: E402
    COPY_NAME_HINTS,
    STOP_NAME_HINTS,
    _find_buttons,
    _window_by_handle,
    list_top_windows,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hwnd", type=int, default=0)
    args = parser.parse_args()

    if not args.hwnd:
        print("Top windows:")
        for w in list_top_windows(50):
            print(f"  {w.handle:>10}  {w.title}")
        print("\nRe-run with --hwnd <id> to list Copy/Stop candidates.")
        return

    root = _window_by_handle(args.hwnd)
    print(f"Window: {root.window_text()!r}")
    copies = _find_buttons(root, COPY_NAME_HINTS)
    stops = _find_buttons(root, STOP_NAME_HINTS)
    print(f"Copy-like controls: {len(copies)}")
    for el in copies[:20]:
        try:
            print(f"  COPY  {el.window_text()!r}  type={el.element_info.control_type}")
        except Exception as exc:
            print(f"  COPY  <err {exc}>")
    print(f"Stop-like controls: {len(stops)}")
    for el in stops[:20]:
        try:
            print(f"  STOP  {el.window_text()!r}  type={el.element_info.control_type}")
        except Exception as exc:
            print(f"  STOP  <err {exc}>")


if __name__ == "__main__":
    main()
