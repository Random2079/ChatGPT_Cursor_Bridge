"""Global emergency hotkey (Ctrl+Alt+Shift+B)."""

from __future__ import annotations

from typing import Callable

_DEFAULT = "ctrl+alt+shift+b"


class EmergencyHotkey:
    def __init__(self, callback: Callable[[], None], combo: str = _DEFAULT) -> None:
        self.callback = callback
        self.combo = combo
        self._hooked = False

    def start(self) -> str | None:
        """Register hotkey. Returns error message or None."""
        try:
            import keyboard
        except Exception as exc:  # noqa: BLE001
            return f"keyboard module unavailable: {exc}"

        try:
            # May require admin on some Windows setups
            keyboard.add_hotkey(self.combo, self._fire, suppress=False)
            self._hooked = True
            return None
        except Exception as exc:  # noqa: BLE001
            return f"hotkey register failed: {exc}"

    def _fire(self) -> None:
        try:
            self.callback()
        except Exception:
            pass

    def stop(self) -> None:
        if not self._hooked:
            return
        try:
            import keyboard

            keyboard.remove_hotkey(self.combo)
        except Exception:
            try:
                import keyboard

                keyboard.unhook_all_hotkeys()
            except Exception:
                pass
        self._hooked = False
