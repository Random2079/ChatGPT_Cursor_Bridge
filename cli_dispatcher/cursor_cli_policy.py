"""Bounded approvals for CursorCLI tools. This module never executes their commands."""
from __future__ import annotations

import atexit
import base64
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / 'tools' / 'check_markdown_links.py'
_PARSER = Path(__file__).with_name('cursor_cli_powershell_ast.ps1')
_PARSER_SCRIPT = _PARSER.read_text(encoding='utf-8').encode('utf-16-le')
_PARSER_COMMAND = base64.b64encode(_PARSER_SCRIPT).decode('ascii')
POLICY_VERSION = 'powershell-ast-1-' + hashlib.sha256(_PARSER_SCRIPT + Path(__file__).read_bytes()).hexdigest()[:12]
_PARSER_LOCK = threading.Lock()
_parser_process = None
_parser_replies = None
_PROTECTED = {'.git', '.cursor', '.codex', '.agents'}
_REF = re.compile(r'[\w./~^+-]+')
_REPO = re.compile(r'[\w.-]+/[\w.-]+')
_PARSER_DIRECTIVES = re.compile(r'#\s*requires\b|\b(?:using|configuration)\b', re.IGNORECASE)
_EXEC_INPUTS = {'command', 'cwd', 'workdir', 'working_directory',
                'description', 'timeout', 'timeout_ms', 'timeoutMs', 'block_until_ms'}
_STOCK_GIT_DRIVERS = {
    b'diff.astextplain.textconv': b'astextplain',
    b'filter.lfs.clean': b'git-lfs clean -- %f',
    b'filter.lfs.smudge': b'git-lfs smudge -- %f',
    b'filter.lfs.process': b'git-lfs filter-process',
    b'filter.lfs.required': b'true',
}
_GIT_FLAGS = {
    'status': '-s -b -sb -bs -uno -uall --short --branch --ahead-behind --porcelain --porcelain=v1 --porcelain=v2 --untracked-files=no --untracked-files=normal --untracked-files=all',
    'diff': '--stat --shortstat --numstat --name-only --name-status --check --cached --staged --no-ext-diff --no-textconv --color=never --quiet --exit-code',
    'log': '--oneline --all --graph --decorate --no-decorate --stat --name-only --name-status --no-show-signature --no-ext-diff --no-textconv --color=never',
    'show': '--oneline --stat --name-only --name-status --no-show-signature --no-ext-diff --no-textconv --color=never',
    'branch': '--show-current --list -a --all -r --remotes -v -vv --verbose --no-color',
    'rev-parse': '--verify --short --show-toplevel --is-inside-work-tree --abbrev-ref',
    'ls-files': '--cached --others --exclude-standard --modified --deleted --stage -c -o -m -d -s',
    'ls-tree': '-r -t -d --name-only --full-tree',
    'merge-base': '',
    'remote': '-v --verbose',
}
_GH_ACTIONS = {
    ('repo', 'view'), ('repo', 'list'),
    ('pr', 'view'), ('pr', 'list'), ('pr', 'status'),
    ('issue', 'view'), ('issue', 'list'), ('issue', 'status'),
    ('run', 'view'), ('run', 'list'),
}
_GH_FLAGS = {
    '--json': r'[A-Za-z0-9_,]+', '--limit': r'[1-9][0-9]{0,2}', '-L': r'[1-9][0-9]{0,2}',
    '--repo': _REPO, '-R': _REPO, '--state': r'open|closed|merged|all',
    '--base': _REF, '--head': _REF, '--branch': _REF,
    '--author': r'[\w-]+|@me', '--assignee': r'[\w-]+|@me',
    '--jq': r'.+', '-q': r'.+',
}


def project_path(root, base, value):
    if not isinstance(value, str) or not value or value.startswith(('\\', '/')):
        return None
    path = Path(value)
    if (path.is_reserved() or (':' in value and (
            not path.is_absolute() or value.count(':') != 1 or not re.fullmatch(r'[A-Za-z]:', path.drive)))
            or any(part.endswith(' ') or (part.endswith('.') and part != '..')
                   for part in path.parts[1 if path.anchor else 0:])):
        return None
    resolved = (base / path).resolve()
    return resolved if resolved.is_relative_to(root) else None


def _native_file(root, tool, raw):
    kind = tool.get('kind')
    if kind not in ('read', 'search', 'edit', 'write'):
        return False
    if set(raw) & {'command', 'script', 'operation', 'destination', 'target', 'delete', 'new_path'}:
        return False
    paths = [raw[key] for key in ('path', 'file_path', 'target_file') if key in raw]
    paths.extend(row.get('path') for row in tool.get('locations') or [])
    for path in paths:
        resolved = project_path(root, root, path)
        if resolved is None:
            return False
        if kind in ('edit', 'write') and (_PROTECTED.intersection(
                part.casefold() for part in resolved.relative_to(root).parts)
                or resolved in (CHECKER, _PARSER, Path(__file__).resolve())):
            return False
    return bool(paths)


def _read_parser_replies(stream, replies):
    try:
        for line in stream:
            replies.put(line)
    finally:
        replies.put(None)


@atexit.register
def _close_parser():
    global _parser_process
    process, _parser_process = _parser_process, None
    if process is not None and process.poll() is None:
        process.kill()
        process.wait(timeout=2)


def _start_parser():
    global _parser_process, _parser_replies
    engine = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    _parser_process = subprocess.Popen(
        [str(engine), '-NoProfile', '-NonInteractive', '-OutputFormat', 'Text', '-EncodedCommand', _PARSER_COMMAND],
        cwd=engine.parent, encoding='utf-8', stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env={**os.environ, 'PSModulePath': str(engine.parent / 'Modules')},
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    _parser_replies = queue.Queue()
    threading.Thread(target=_read_parser_replies, args=(_parser_process.stdout, _parser_replies),
                     name='cursor-policy-powershell', daemon=True).start()


def _parse_powershell(source):
    # Pass data on stdin. The child evaluates only the bundled parser script.
    with _PARSER_LOCK:
        try:
            cold = _parser_process is None or _parser_process.poll() is not None
            if cold:
                _start_parser()
            _parser_process.stdin.write(json.dumps({'source': source}) + '\n')
            _parser_process.stdin.flush()
            reply = _parser_replies.get(timeout=20 if cold else 3)
            if reply is not None:
                return json.loads(reply)
        except (ValueError, OSError, queue.Empty):
            pass
        _close_parser()
        return {'error': 'powershell_parser_unavailable', 'operations': []}


def _git_config_safe(root, cwd, disable_fsmonitor):
    # Git read operations can still invoke configured helpers, including clean
    # filters, pagers and fsmonitor. Inspect effective settings before approval.
    if any(key.startswith(('GIT_CONFIG', 'GIT_TRACE')) or key in {
        'GIT_DIR', 'GIT_WORK_TREE', 'GIT_EXTERNAL_DIFF', 'GIT_EXEC_PATH',
        'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR',
    } for key in os.environ) or not _plain_pagers('GIT_PAGER', 'PAGER'):
        return False
    executable = shutil.which('git')
    if not executable or Path(executable).resolve().is_relative_to(root):
        return False
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    for directory in (cwd, *cwd.parents):
        if (directory / '.gitmodules').exists() or (directory / '.lfsconfig').exists():
            return False
        if (directory / '.git').exists() or directory == root:
            break
    result = subprocess.run([executable, '-C', str(cwd), 'config', '--includes', '--show-scope', '--null', '--list'],
                            capture_output=True, timeout=2, creationflags=flags)
    if result.returncode:
        return False
    fields = result.stdout.split(b'\0')
    for scope, item in zip(fields[::2], fields[1::2]):
        key, _, value = item.partition(b'\n')
        key = key.lower()
        if scope == b'system' and _STOCK_GIT_DRIVERS.get(key) == value:
            continue
        if key == b'core.fsmonitor' and not disable_fsmonitor and value.lower() not in (b'false', b'0', b'no', b'off'):
            return False
        if (key in {b'diff.external', b'core.pager', b'log.showsignature', b'core.worktree'}
                or key.startswith((b'filter.', b'pager.', b'submodule.', b'lfs.'))
                or (key.startswith(b'diff.') and key.endswith((b'.command', b'.textconv')))):
            return False
    # Verify a nested invocation stays within the selected project's Git tree.
    top = subprocess.run([executable, '-C', str(cwd), 'rev-parse', '--show-toplevel'],
                         capture_output=True, timeout=2, creationflags=flags)
    return not top.returncode and Path(os.fsdecode(top.stdout).strip()).resolve().is_relative_to(root)


def _git(root, base, args, checked):
    disable_fsmonitor = False
    while args:
        if args[0] == '--no-pager':
            args = args[1:]
        elif args[:2] == ['-c', 'core.fsmonitor=false']:
            disable_fsmonitor, args = True, args[2:]
        elif args[0] == '-C' and len(args) > 1:
            base, args = project_path(root, base, args[1]), args[2:]
            if not base or not base.is_dir():
                return False
        else:
            break
    if not args or args[0] not in _GIT_FLAGS:
        return False
    verb, tail = args[0], args[1:]
    if verb == 'remote' and len(tail) == 2 and tail[0] == 'get-url':
        valid = bool(re.fullmatch(r'[\w.-]+', tail[1]))
    elif verb == 'merge-base':
        valid = len(tail) == 2 and all(not arg.startswith('-') and _REF.fullmatch(arg) for arg in tail)
    else:
        flags = _GIT_FLAGS[verb].split()
        valid = True
        pos = iter(tail)
        for arg in pos:
            if arg in flags:
                continue
            if verb in ('log', 'show') and arg in ('-n', '--max-count'):
                if re.fullmatch(r'[0-9]{1,6}', next(pos, '')):
                    continue
            if verb in ('log', 'show') and re.fullmatch(r'(?:-|--max-count=)[0-9]{1,6}', arg):
                continue
            if verb == 'show' and ':' in arg and not arg.startswith('-'):
                revision, _, path = arg.partition(':')
                if _REF.fullmatch(revision) and project_path(root, base, path):
                    continue
            if verb in ('diff', 'log', 'show', 'ls-files', 'ls-tree', 'rev-parse') and (
                    arg == '--' or (not arg.startswith('-') and _REF.fullmatch(arg)
                                    and project_path(root, base, arg))):
                continue
            valid = False
            break
    if not valid:
        return False
    key = base, disable_fsmonitor
    if key not in checked:
        checked[key] = _git_config_safe(root, base, disable_fsmonitor)
    return checked[key]


def _plain_pagers(*keys):
    return all(os.environ.get(key, '') in ('', 'cat') for key in keys)


def _github(args):
    if (not args or not _plain_pagers('GH_PAGER', 'PAGER')
            or any(key in os.environ for key in ('GH_CONFIG_DIR', 'GH_HOST'))):
        return False
    api = args[0] == 'api'
    if not api and tuple(args[:2]) not in _GH_ACTIONS:
        return False
    options = ({'--method': 'GET', '-X': 'GET', '--jq': r'.+', '-q': r'.+'} if api else _GH_FLAGS)
    switches = {'--paginate', '--slurp'} if api else set()
    positional = []
    tokens = iter(args[1 if api else 2:])
    for arg in tokens:
        if arg in switches:
            continue
        if arg.startswith('-'):
            option, equals, value = arg.partition('=')
            pattern = options.get(option)
            if pattern is None or not re.fullmatch(pattern, value if equals else next(tokens, '')):
                return False
        else:
            positional.append(arg)
    if api:
        return (len(positional) == 1 and not any(part in ('..', '.') for part in positional[0].split('/'))
                and re.fullmatch(r'/?repos/[\w.-]+/[\w.-]+(?:/[\w./-]+)?(?:\?[A-Za-z0-9_=&.-]+)?',
                                 positional[0]) is not None)
    return len(positional) <= 1 and all(re.fullmatch(r'[\w./-]+', val) for val in positional)


def operation_rejections(workspace, tool, literal_read):
    raw = tool.get('rawInput')
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return [{'reason': 'invalid_tool_input'}]
    root = Path(workspace).resolve()
    if tool.get('kind') != 'execute':
        return [] if _native_file(root, tool, raw) else [{'reason': 'native_operation_requires_owner'}]
    command = raw.get('command')
    if (raw.keys() - _EXEC_INPUTS or not isinstance(command, str) or not command.strip()
            or len(command) > 12000 or '\0' in command):
        return [{'reason': 'invalid_shell_input'}]
    # These directives can resolve modules during parsing. Reject them before
    # handing text to the engine, regardless of the resulting statement tree.
    if _PARSER_DIRECTIVES.search(re.sub(r'`(?:\r?\n)?', '', command)):
        return [{'reason': 'powershell_module_directive'}]
    directories = [raw[key] for key in ('cwd', 'workdir', 'working_directory') if key in raw]
    bases = {project_path(root, root, value) for value in directories} or {root}
    if None in bases or len(bases) != 1:
        return [{'reason': 'shell_directory_outside_workspace'}]
    base = bases.pop()
    checked = {}
    parsed = _parse_powershell(command)
    if parsed['error'] or not parsed['operations']:
        return [{'reason': parsed['error'] or 'empty_script'}]
    rejected = []
    for index, operation in enumerate(parsed['operations'], 1):
        reasons = operation['reasons']
        if reasons:
            rejected.extend({'operation': index, 'reason': reason} for reason in dict.fromkeys(reasons))
            continue
        words = operation['words']
        name, args = words[0].casefold(), words[1:]
        if operation['piped'] and name not in ('select-object', 'format-table', 'write-output'):
            reason = 'unsafe_pipeline_target'
        elif name in ('git', 'git.exe', 'gh', 'gh.exe') and any('"' in arg or '\r' in arg or '\n' in arg for arg in args):
            # Windows native argument serialization must not re-tokenize a literal.
            reason = 'unsafe_native_argument'
        elif name in ('git', 'git.exe'):
            reason = None if _git(root, base, args, checked) else 'git_not_read_only'
        elif name in ('gh', 'gh.exe'):
            reason = None if _github(args) else 'github_not_read_only'
        elif name == 'get-location':
            reason = None if operation['literal'].casefold() == name and base.is_dir() else 'shell_operation_not_allowed'
        elif name == 'write-output' and operation['quotedArguments']:
            reason = None
        elif name == '&':
            allowed = (len(args) == 4 and all(Path(arg).is_absolute() for arg in (args[0], args[3]))
                       and Path(args[0]).resolve() == Path(sys.executable).resolve()
                       and args[1:3] == ['-I', '-B'] and Path(args[3]).resolve() == CHECKER
                       and not CHECKER.is_relative_to(root) and CHECKER.is_file())
            reason = None if allowed else 'unverified_invocation'
        else:
            reason = None if literal_read(operation['literal'], root, base) else 'shell_operation_not_allowed'
        if reason:
            rejected.append({'operation': index, 'reason': reason})
    return rejected
