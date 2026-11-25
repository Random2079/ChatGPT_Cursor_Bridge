from types import SimpleNamespace
import threading
from cli_dispatcher.window_lifetime import WindowLifetime


def setup_lifetime(allow=True):
 calls=[]
 main=SimpleNamespace(hide=lambda:calls.append('hide-main'),destroy=lambda:calls.append('destroy-main'))
 panel=SimpleNamespace(shutdown=lambda:calls.append('shutdown-panel'),window_error='')
 life=WindowLifetime(main,panel,lambda:allow,defer=lambda fn:fn())
 life.tray=SimpleNamespace(dispose=lambda:calls.append('dispose-tray'))
 return life,calls


def test_main_x_only_hides_without_shutdown_or_exit_permission():
 life,calls=setup_lifetime(False)
 assert life.main_closing() is False
 assert calls==['hide-main'] and not life.exiting.is_set()
 assert life.main_closing() is False and calls==['hide-main','hide-main']


def test_exit_is_explicit_single_and_disposes_tray_before_main_destroy():
 life,calls=setup_lifetime()
 threads=[threading.Thread(target=life.request_exit) for _ in range(4)]
 for t in threads:t.start()
 for t in threads:t.join()
 assert calls==['shutdown-panel','dispose-tray','destroy-main']
 assert life.main_closing() is True


def test_exit_denied_keeps_application_and_existing_worker_running():
 life,calls=setup_lifetime(False)
 life.request_exit()
 assert calls==[] and not life.exiting.is_set() and life.tray is not None


def test_missing_tray_keeps_main_available_instead_of_losing_all_windows():
 life,calls=setup_lifetime();life.tray=None
 assert life.main_closing() is False and calls==[]
 assert life.panel.window_error
