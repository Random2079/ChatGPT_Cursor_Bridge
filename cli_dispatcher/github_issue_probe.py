"""Read a private GitHub issue queue and persist diagnostic previews only."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid
import warnings

from cli_dispatcher.auto_transfer import addressed_command, sha


API_ROOT = 'https://api.github.com'
API_VERSION = '2026-03-10'
TOKEN_ENV = 'BRIDGE_GITHUB_ISSUES_TOKEN'
DEFAULT_STATE = Path(__file__).resolve().parents[1] / 'data' / 'github_issue_probe.sqlite3'
REPOSITORY_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}')
MARKER_PATTERN = re.compile(r'[a-f0-9]{32}')
NEXT_PAGE = re.compile(r';\s*rel="next"')
POLL_INTERVAL = 5


class ProbeError(RuntimeError):
    """An error whose message is safe to display in the console."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def repository_name(value: str) -> str:
    if not REPOSITORY_PATTERN.fullmatch(value) or value.split('/')[1] in ('.', '..'):
        raise argparse.ArgumentTypeError('Expected a GitHub repository in OWNER/REPO format.')
    return value


def marker_value(value: str) -> str:
    value = value.lower()
    if not MARKER_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError('Expected a diagnostic marker of 32 hexadecimal characters.')
    return value


def diagnostic_issue(marker: str) -> tuple[str, str]:
    return (
        'BRIDGE_GITHUB_PROBE ' + marker,
        '@cursor\nReply with exactly one line: BRIDGE_OK ' + marker,
    )


class GitHubIssues:
    def __init__(self, repository: str, token: str):
        self.repository = repository_name(repository)
        if not re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', token):
            raise ProbeError('Missing or invalid GitHub credential.')
        self._token = token
        self._root = f'{API_ROOT}/repos/{self.repository}'
        self._opener = build_opener(NoRedirect)

    def _get(self, url: str):
        request = Request(url, method='GET', headers={
            'Accept': 'application/vnd.github+json',
            'Authorization': 'Bearer ' + self._token,
            'X-GitHub-Api-Version': API_VERSION,
        })
        try:
            with self._opener.open(request, timeout=10) as response:
                return json.load(response), response.headers.get('Link', '')
        except HTTPError as exc:
            exc.close()
            raise ProbeError(f'GitHub returned HTTP {exc.code}.') from None
        except (OSError, ValueError):
            raise ProbeError('GitHub request or JSON response failed.') from None

    def private_repository_id(self) -> int:
        info, _ = self._get(self._root)
        if (not isinstance(info, dict) or info.get('private') is not True
                or info.get('visibility') != 'private' or info.get('has_issues') is not True
                or not isinstance(info.get('full_name'), str)
                or info['full_name'].casefold() != self.repository.casefold()
                or type(info.get('id')) is not int or info['id'] <= 0):
            raise ProbeError('The exact repository must be private and have GitHub Issues enabled.')
        return info['id']

    def open_issues(self):
        page = 1
        while True:
            query = urlencode(dict(state='open', sort='created', direction='desc', per_page=30, page=page))
            items, link = self._get(f'{self._root}/issues?{query}')
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise ProbeError('GitHub returned an invalid issues list.')
            yield from items
            if not NEXT_PAGE.search(link):
                return
            page += 1


def _make_preview(issue: dict, repository: str, repo_id: int, marker: str) -> dict | None:
    title, text = diagnostic_issue(marker)
    if (issue.get('title') != title or 'pull_request' in issue or issue.get('state') != 'open'
            or type(issue.get('id')) is not int or issue['id'] <= 0
            or type(issue.get('number')) is not int or issue['number'] <= 0):
        return None
    body = issue.get('body')
    created_at = issue.get('created_at')
    if not isinstance(body, str) or not isinstance(created_at, str):
        return None
    try:
        payload = addressed_command(body.replace('\r\n', '\n').rstrip('\n'))
        created = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
        if created.tzinfo is None:
            return None
        created = created.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
    if payload != text.split('\n', 1)[1]:
        return None
    detected = datetime.now(timezone.utc)
    operation_id = uuid.uuid5(uuid.NAMESPACE_URL, f'bridge/github-issue-probe/{repo_id}/{issue["id"]}')
    return dict(
        source='github_issue', repository=repository, issue_id=issue['id'], issue_number=issue['number'],
        operation_id=str(operation_id), text=text, payload=payload, sha256=sha(payload),
        created_at=created.isoformat(), detected_at=detected.isoformat(),
        detection_lag_seconds=round((detected - created).total_seconds(), 3),
        preview_only=True, permitted=False, live_available=False,
    )


def poll(client: GitHubIssues, marker: str, state_path: Path) -> list[dict]:
    marker = marker_value(marker)
    repo_id = client.private_repository_id()
    candidates = [preview for issue in client.open_issues()
                  if (preview := _make_preview(issue, client.repository, repo_id, marker)) is not None]
    if not candidates:
        return []
    state_path.parent.mkdir(parents=True, exist_ok=True)
    new_previews = []
    with closing(sqlite3.connect(state_path, timeout=5)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS issue_previews (
            repo_id INTEGER NOT NULL,
            issue_id INTEGER NOT NULL,
            preview_json TEXT NOT NULL,
            PRIMARY KEY (repo_id, issue_id)
        )''')
        for preview in candidates:
            cursor = db.execute('''INSERT INTO issue_previews (repo_id, issue_id, preview_json)
                VALUES (?, ?, ?) ON CONFLICT (repo_id, issue_id) DO NOTHING''',
                (repo_id, preview['issue_id'], json.dumps(preview)))
            if cursor.rowcount == 1:
                new_previews.append(preview)
    return new_previews


def _read_token() -> str:
    token = os.environ.get(TOKEN_ENV)
    if token:
        return token
    if not sys.stdin.isatty():
        raise ProbeError(f'Set {TOKEN_ENV} for this process or run the probe in an interactive terminal.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        try:
            return getpass.getpass('GitHub read-only token: ')
        except (getpass.GetPassWarning, EOFError, OSError):
            raise ProbeError('Unable to read a token with hidden input.') from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=repository_name, help='Private GitHub OWNER/REPO')
    parser.add_argument('--marker', type=marker_value, help='Reuse the marker from an earlier run')
    parser.add_argument('--wait', type=int, default=0, metavar='SECONDS', help='Wait for an issue, up to 300 seconds')
    parser.add_argument('--state', type=Path, default=DEFAULT_STATE, help='Local SQLite file for issue previews')
    args = parser.parse_args(argv)
    if not 0 <= args.wait <= 300:
        parser.error('--wait must be between 0 and 300 seconds')
    marker = args.marker or secrets.token_hex(16)
    try:
        client = GitHubIssues(args.repo, _read_token())
        deadline = time.monotonic() + args.wait
        announced = False
        while True:
            started = time.monotonic()
            previews = poll(client, marker, args.state)
            duration = round(time.monotonic() - started, 3)
            remaining = deadline - time.monotonic()
            if previews or remaining <= 0:
                print(json.dumps(dict(status='preview' if previews else 'empty', marker=marker,
                                      poll_seconds=duration, new_previews=previews)), flush=True)
                return 0
            if not announced:
                title, body = diagnostic_issue(marker)
                print(json.dumps(dict(status='waiting', marker=marker, issue_title=title, issue_body=body)), flush=True)
                announced = True
            time.sleep(min(POLL_INTERVAL, remaining))
    except ProbeError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, sqlite3.Error):
        print('Unable to update local preview state.', file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
