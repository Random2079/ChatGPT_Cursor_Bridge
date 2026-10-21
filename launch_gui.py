"""GUI entry for pythonw shortcut — no console window."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_LOG = _ROOT / "_cli_dispatcher_launch_error.log"
_AUMID = "Yan.DS.CliChatDispatcher"


def _set_aumid() -> None:
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_AUMID)
    except Exception:
        pass


def main() -> int:
    _set_aumid()
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    try:
        from cli_dispatcher.app import main as app_main

        app_main()
        return 0
    except Exception:
        try:
            _LOG.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise


if __name__ == "__main__":
    raise SystemExit(main())
