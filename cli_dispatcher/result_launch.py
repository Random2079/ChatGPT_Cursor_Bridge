"""Local application review only. No model commands, shell, installs or sends."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import threading
import uuid
from functools import lru_cache
from pathlib import Path


def _file(project: Path, name: str) -> Path:
    path = project / name
    if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(project):
        raise ValueError('Точка запуска выходит за рабочую копию')
    return path


@lru_cache(maxsize=16)
def _syntax(path: Path, mtime: int, size: int):
    text = path.read_text(encoding='utf-8-sig')
    return text, ast.parse(text)


def _parse(path: Path):
    stat = path.stat()
    return _syntax(path, stat.st_mtime_ns, stat.st_size)


def app_recipe(project: Path) -> dict:
    """Recognise limited Python GUI entry points; never interpret model output."""
    project = project.resolve()
    overlay = _file(project, 'overlay_player.py')
    if overlay.is_file():
        _, tree = _parse(overlay)
        if any(isinstance(n, ast.FunctionDef) and n.name == 'open_overlay_player' for n in tree.body):
            return dict(kind='overlay', entry='overlay_player.py', label='Окно «Фон» из копии')
    matches = []
    for name in ('main.py', 'app.py', 'gui.py'):
        path = _file(project, name)
        if not path.is_file():
            continue
        text, tree = _parse(path)
        imports = [n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        if not any(m.split('.')[0] in ('PySide6', 'PyQt6', 'PyQt5', 'tkinter') for m in imports):
            continue
        # Shared singleton IPC can activate the original instead of this copy.
        if any(word in text for word in ('CreateMutex', 'QLocalServer', 'QLocalSocket', 'QSharedMemory', 'QLockFile', 'single_instance')):
            raise ValueError('У приложения общий механизм одного экземпляра. Нужен отдельный запуск копии.')
        matches.append(dict(kind='script', entry=name, label='Приложение из копии'))
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError('Найдено несколько точек запуска. Способ открытия результата ещё не настроен.')
    if (project / 'package.json').is_file():
        raise ValueError('Это сайт. Открытие локальных сайтов — следующий этап.')
    raise ValueError('Способ запуска приложения не найден. Нужна поддерживаемая Python GUI-точка входа.')


class ResultApps:
    def __init__(self, data_dir: Path):
        self.root = data_dir / 'result_apps'
        self.running = {}
        self.lock = threading.Lock()

    def describe(self, task_id: str, project: Path) -> dict:
        recipe = app_recipe(project)
        stamp = hashlib.sha256(json.dumps([task_id, str(project), recipe,
            hashlib.sha256(_file(project, recipe['entry']).read_bytes()).hexdigest()],
            sort_keys=True).encode()).hexdigest()
        state = dict(available=True, token=stamp, label=recipe['label'], project=str(project),
                     status='idle', message='Откроется рабочая копия с отдельными настройками.', log='')
        with self.lock:
            run = self.running.get(task_id)
            if run:
                code = run['process'].poll()
                with run['log'].open('rb') as output:
                    output.seek(max(0, run['log'].stat().st_size - 8000))
                    log = output.read(8000).decode('utf-8', errors='replace')
                if code is None:
                    state.update(status='running', message='Приложение запущено. Проверьте его окно.')
                elif code == 0:
                    state.update(status='closed', message='Приложение закрыто. Можно открыть снова.')
                else:
                    state.update(status='error', message='Не удалось открыть копию. Подробности в журнале запуска.')
                state['log'] = log
        return state

    def start(self, task_id: str, project: Path, token: str) -> dict:
        current = self.describe(task_id, project)
        if not isinstance(token, str) or current['token'] != token:
            raise ValueError('Результат изменился. Обновите задачу перед открытием.')
        recipe = app_recipe(project)
        with self.lock:
            prior = self.running.get(task_id)
            if prior and prior['process'].poll() is None:
                return current
            if any(r['project'] == project and r['process'].poll() is None for r in self.running.values()):
                raise ValueError('Эта копия уже открыта для другой задачи. Сначала закройте её окно.')
            runtime = self.root / hashlib.sha256(task_id.encode()).hexdigest()[:24]
            runtime.mkdir(parents=True, exist_ok=True)
            home = runtime / 'home'
            for path in (home, home / 'AppData/Roaming', home / 'AppData/Local'):
                path.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env.update(HOME=str(home), USERPROFILE=str(home),
                       APPDATA=str(home / 'AppData/Roaming'), LOCALAPPDATA=str(home / 'AppData/Local'),
                       PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
            env.pop('PYTHONPATH', None)
            # Use Python's GUI interpreter on Windows, with output kept in our log.
            python = Path(sys.executable)
            if os.name == 'nt' and python.with_name('pythonw.exe').is_file():
                python = python.with_name('pythonw.exe')
            log = runtime / ('launch_' + uuid.uuid4().hex[:12] + '.log')
            command = [str(python), '-u', str(Path(__file__).with_name('result_app_host.py')),
                       str(project), recipe['kind'], recipe['entry'], str(runtime)]
            with log.open('wb') as output:
                try:
                    proc = subprocess.Popen(command, cwd=project, env=env, stdout=output,
                        stderr=subprocess.STDOUT, shell=False,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except OSError as exc:
                    raise ValueError('Не удалось запустить Python для проверки копии: ' + str(exc)) from exc
            self.running[task_id] = dict(process=proc, log=log, project=project)
        return self.describe(task_id, project)
