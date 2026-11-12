"""Standalone child for local GUI review; never imports the Bridge service."""
import os
import runpy
import sys
import traceback
from pathlib import Path


def main():
    project, kind, entry, runtime = sys.argv[1:]
    project, runtime = Path(project).resolve(), Path(runtime).resolve()
    # A held lock also prevents a second app after the Bridge backend restarts.
    lock = (runtime / 'review.lock').open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            lock.write(b'0'); lock.flush(); lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise RuntimeError('Копия уже открыта. Закройте прежнее окно проверки.')
    os.chdir(project)
    sys.path.insert(0, str(project))
    sys.argv = [str(project / entry)]
    if kind == 'overlay':
        from PySide6.QtWidgets import QApplication
        app = QApplication(sys.argv)
        app.setApplicationName('BridgeResultReview')
        from overlay_player import open_overlay_player
        window = open_overlay_player()
        if window is None:
            raise RuntimeError('Не удалось создать окно «Фон»')
        window.setWindowTitle('SubRipper — ПРОВЕРКА КОПИИ — Фон')
        window.show()
        return app.exec()
    if kind != 'script':
        raise ValueError('Неподдерживаемый способ запуска')
    runpy.run_path(str(project / entry), run_name='__main__')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
