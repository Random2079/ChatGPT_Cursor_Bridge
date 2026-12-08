"""Read the Cursor CLI ACP command list (skills appear as slash commands)."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(r'C:\Dev\DS\ChatGPT_Cursor_Bridge')
sys.path.insert(0, str(ROOT))

from cli_dispatcher.providers.cursor_cli import find_agent_cmd  # noqa: E402


def probe() -> list[str]:
    base = find_agent_cmd()
    if not base:
        print('NO_AGENT_CMD')
        return []
    cmd = [*base, 'acp']
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding='utf-8', errors='replace',
    )
    commands: list[str] = []
    stop = threading.Event()

    def reader():
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get('method') == 'session/update':
                update = (msg.get('params') or {}).get('update') or {}
                if update.get('sessionUpdate') == 'available_commands_update':
                    for item in update.get('availableCommands') or []:
                        name = item.get('name')
                        if name:
                            commands.append(str(name))
                    stop.set()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        assert proc.stdin is not None
        send = lambda obj: (proc.stdin.write(json.dumps(obj) + '\n'), proc.stdin.flush())
        send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
              'params': {'protocolVersion': 1,
                         'clientCapabilities': {'fs': {'readTextFile': False, 'writeTextFile': False},
                                                'terminal': False},
                         'clientInfo': {'name': 'skills-probe', 'version': '0'}}})
        send({'jsonrpc': '2.0', 'id': 2, 'method': 'authenticate',
              'params': {'methodId': 'cursor_login'}})
        send({'jsonrpc': '2.0', 'id': 3, 'method': 'session/new',
              'params': {'cwd': str(ROOT), 'mcpServers': []}})
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and not stop.is_set():
            time.sleep(0.2)
    finally:
        try:
            proc.kill()
        except Exception:
            pass
    return commands


if __name__ == '__main__':
    found = probe()
    print('COMMANDS_COUNT', len(found))
    interesting = [c for c in found if any(k in c.lower() for k in (
        'exam', 'impeccable', 'ui-design', 'work-from-tz', 'ideas', 'youtube', 'coding', 'explain'))]
    print('USER_SKILLS_SEEN', interesting)
    out = Path('C:/Dev/Skills/_acp_commands.json')
    out.write_text(json.dumps(sorted(found), ensure_ascii=False, indent=2), encoding='utf-8')
    print('SAVED', out)
