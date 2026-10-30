"""Explicit developer fixture. No live providers are imported or instantiated."""
import json
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.providers.base import TurnResult


def create_fixture(root: Path) -> Path:
    """Create a NEW disposable repository, never reset/overwrite an old one."""
    root.mkdir(parents=True, exist_ok=True)
    project = root / ('Пример-' + uuid.uuid4().hex[:8])
    project.mkdir()
    (project / 'README.md').write_text('# Тестовый проект R1\n', encoding='utf-8')
    (project / 'result.txt').write_text('pending\n', encoding='utf-8')
    (project / 'check_result.py').write_text(
        "from pathlib import Path\nassert Path('result.txt').read_text().strip() == 'ready'\nprint('PASS: result.txt = ready')\n",
        encoding='utf-8')
    for args in [('init',), ('add', '.'), ('-c','user.name=Bridge Fixture','-c',
                 'user.email=fixture@localhost','commit','-m','Fixture baseline')]:
        subprocess.run(['git', *args], cwd=project, check=True, capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return project


class FixtureProvider:
    def __init__(self, project: Path, role: str, delay=0.5, fault=''):
        self.project, self.role, self.delay, self.fault = project.resolve(), role, delay, fault
        self.reply_timeout = 600
        self.cancel = threading.Event()
        self.calls = 0

    def stop(self):
        self.cancel.set()

    def send(self, prompt, session_id=None, should_stop=None, on_event=None, **kwargs):
        self.calls += 1
        end = time.monotonic() + self.delay
        while time.monotonic() < end:
            if self.cancel.wait(0.02) or (should_stop and should_stop()):
                return TurnResult('', stopped=True, outcome='stopped')
        if self.cancel.is_set() or (should_stop and should_stop()):
            return TurnResult('', stopped=True, outcome='stopped')
        if self.fault == 'uncertain':
            return TurnResult('', error='Fixture SEND_UNCERTAIN — no retry', outcome='uncertain')
        if self.fault == 'error':
            raise RuntimeError('Fixture provider error')
        if self.role == 'coordinator':
            action = 'execute' if self.calls == 1 else 'complete'
            text = json.dumps(dict(action=action, instruction='Set result.txt to ready',
                                   reason='Тестовый цикл: проверка результата'), ensure_ascii=False)
            return TurnResult('invalid' if self.fault == 'json' else text, session_id=session_id)
        if Path(kwargs['workspace']).resolve() != self.project:
            raise ValueError('Fixture workspace mismatch')
        target = self.project / 'result.txt'
        if target.is_symlink() or target.resolve().parent != self.project:
            raise ValueError('Fixture scope mismatch')
        target.write_text('ready\n' if self.fault != 'check' else 'failed\n', encoding='utf-8')
        if on_event:
            on_event(CliEvent('tool', 'Записан result.txt', 'Тестовый исполнитель записал файл', 'Fixture Cursor'))
        return TurnResult('Изменён result.txt: ready. Проверку выполняет host.', session_id='fixture-cursor')

    def execute(self, prompt, **kwargs):
        return self.send(prompt, **kwargs)


def fixture_command():
    return f'"{sys.executable}" check_result.py'
