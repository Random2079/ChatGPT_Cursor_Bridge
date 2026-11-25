"""Private GitHub issue intake backed by offline HTTP fixtures only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
import json
import sqlite3
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from cli_dispatcher import github_issue_probe as probe
from cli_dispatcher.auto_transfer import sha


MARKER = 'a1' * 16
REPO = 'example/bridge-probe'
TOKEN = 'fixture_token_only'
PRIVATE_TEXT = 'unrelated fixture text must not reach output or state'


def issue(**overrides):
    title, body = probe.diagnostic_issue(MARKER)
    return dict(dict(id=7, number=3, state='open', title=title, body=body,
                     created_at=(datetime.now(timezone.utc) - timedelta(seconds=17)).isoformat()), **overrides)


class Response(io.BytesIO):
    def __init__(self, data, link=''):
        super().__init__(json.dumps(data).encode())
        self.headers = {'Link': link}


@pytest.fixture
def github(monkeypatch):
    repo = dict(id=42, full_name=REPO, visibility='private', private=True, has_issues=True)
    pages = {1: Response([issue()])}
    requests = []

    def open_request(request, *, timeout):
        requests.append(request)
        url = urlsplit(request.full_url)
        assert url.scheme == 'https' and url.hostname == 'api.github.com'
        assert request.get_method() == 'GET' and request.data is None
        assert request.get_header('Authorization') == f'Bearer {TOKEN}'
        assert request.get_header('X-github-api-version') == probe.API_VERSION
        assert timeout > 0
        if url.path == '/repos/' + REPO:
            return Response(repo)
        assert url.path == '/repos/' + REPO + '/issues'
        query = parse_qs(url.query)
        assert query['state'] == ['open']
        page = pages[int(query['page'][0])]
        if isinstance(page, int):
            raise HTTPError(request.full_url, page, PRIVATE_TEXT, {}, io.BytesIO(TOKEN.encode()))
        return Response(json.loads(page.getvalue()), page.headers['Link'])

    monkeypatch.setattr(probe, 'build_opener', lambda handler: SimpleNamespace(open=open_request))
    monkeypatch.setattr('subprocess.Popen', lambda *_a, **_kw: pytest.fail('A probe must never launch a process'))
    return SimpleNamespace(repo=repo, pages=pages, requests=requests)


def test_preview_latency_and_restart_deduplication(github, tmp_path):
    github.pages[1] = Response([issue(), issue(id=8, title='Unrelated', body=PRIVATE_TEXT)])
    state = tmp_path / 'probe.sqlite3'
    first, = probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state)
    assert first['issue_id'] == 7 and first['issue_number'] == 3
    assert first['preview_only'] and not first['permitted'] and not first['live_available']
    assert first['payload'] == probe.diagnostic_issue(MARKER)[1].split('\n', 1)[1]
    assert first['sha256'] == sha(first['payload'])
    expected_lag = datetime.fromisoformat(first['detected_at']) - datetime.fromisoformat(first['created_at'])
    assert first['detection_lag_seconds'] == round(expected_lag.total_seconds(), 3)
    assert probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state) == []
    with sqlite3.connect(state) as db:
        row, = db.execute('SELECT issue_id, preview_json FROM issue_previews').fetchall()
        assert row[0] == 7 and json.loads(row[1]) == first
        assert PRIVATE_TEXT not in row[1] and TOKEN not in row[1]


def test_only_exact_open_diagnostic_issues_are_accepted(github, tmp_path):
    title, body = probe.diagnostic_issue(MARKER)
    github.pages[1] = Response([
        issue(id=1, title=title + ' extra'), issue(id=2, body=body + '\n' + PRIVATE_TEXT),
        issue(id=3, pull_request={}), issue(id=4, state='closed'), issue(id=5, body=None),
        issue(id=6, created_at='invalid'), issue(id=7, created_at='2026-11-19T09:00:00'),
        issue(id=8, body=body.replace('@cursor\n', '@Cursor\r\n') + '\r\n'),
        issue(id='9'),
    ])
    saved = probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, tmp_path / 'probe.sqlite3')
    assert [row['issue_id'] for row in saved] == [8]


@pytest.mark.parametrize('metadata', [dict(private=False), dict(visibility='internal'),
                                      dict(has_issues=False), dict(full_name='another/private')])
def test_wrong_repository_fails_before_reading_issues(github, tmp_path, metadata):
    github.repo.update(metadata)
    state = tmp_path / 'probe.sqlite3'
    with pytest.raises(probe.ProbeError, match='exact repository'):
        probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state)
    assert len(github.requests) == 1 and not state.exists()


def test_pagination_keeps_api_origin_and_failed_scan_does_not_consume(github, tmp_path):
    github.pages[1] = Response([issue()], '<https://elsewhere.invalid/test>; rel="next"')
    github.pages[2] = 403
    state = tmp_path / 'probe.sqlite3'
    with pytest.raises(probe.ProbeError, match=r'^GitHub returned HTTP 403\.$'):
        probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state)
    assert not state.exists()
    github.pages[2] = Response([issue(id=8, number=4)])
    new = probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state)
    assert [preview['issue_id'] for preview in new] == [7, 8]
    assert probe.NoRedirect().redirect_request(None, None, 302, None, None, None) is None


def test_concurrent_polls_publish_only_one_preview(github, tmp_path):
    state = tmp_path / 'probe.sqlite3'

    def read():
        return probe.poll(probe.GitHubIssues(REPO, TOKEN), MARKER, state)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(read), pool.submit(read)
        assert len(first.result()) + len(second.result()) == 1


def test_cli_waits_for_new_issue_and_reports_preview(github, monkeypatch, tmp_path, capsys):
    github.pages[1] = Response([])
    now = 0

    def publish_after_delay(seconds):
        nonlocal now
        now += seconds
        github.pages[1] = Response([issue()])

    monkeypatch.setattr(probe, 'time', SimpleNamespace(monotonic=lambda: now, sleep=publish_after_delay))
    monkeypatch.setenv(probe.TOKEN_ENV, TOKEN)
    monkeypatch.setattr(probe.secrets, 'token_hex', lambda size: MARKER)
    args = ['--repo', REPO, '--wait', '10', '--state', str(tmp_path / 'probe.sqlite3')]
    assert probe.main(args) == 0
    output = capsys.readouterr()
    waiting, found = map(json.loads, output.out.splitlines())
    assert waiting['status'] == 'waiting' and waiting['marker'] == MARKER
    assert found['status'] == 'preview' and len(found['new_previews']) == 1
    assert now == probe.POLL_INTERVAL and not output.err
    assert TOKEN not in output.out and PRIVATE_TEXT not in output.out


def test_cli_http_error_logs_no_payload_or_credential(github, monkeypatch, tmp_path, capsys):
    github.pages[1] = 401
    monkeypatch.setenv(probe.TOKEN_ENV, TOKEN)
    assert probe.main(['--repo', REPO, '--marker', MARKER, '--state', str(tmp_path / 'probe.sqlite3')]) == 1
    captured = capsys.readouterr()
    assert captured.out == '' and captured.err.strip() == 'GitHub returned HTTP 401.'
