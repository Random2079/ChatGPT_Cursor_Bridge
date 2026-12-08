import subprocess
import sys

import pytest

from cli_dispatcher.acp_cursor import AcpPermissionRequests
from cli_dispatcher.cursor_cli_policy import CHECKER


@pytest.fixture
def repo(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    return tmp_path


def automatic(repo, command, **extra):
    return AcpPermissionRequests._automatic_read(
        repo, {'kind': 'execute', 'rawInput': {'command': command, 'cwd': str(repo), **extra}})


@pytest.mark.parametrize('command', [
    'Get-Location',
    "Write-Output 'Location:'",
    "Write-Output 'Location: (workspace)'",
    "Write-Output 'Location: (workspace)'; Get-Location | Select-Object Path; Get-ChildItem -LiteralPath . -Name",
    'git status -sb',
    'git --no-pager log --oneline -7',
    'git diff --stat HEAD~1 -- README.md',
    'git branch --show-current',
    'gh repo view Random2079/Portfolio --json name,visibility',
    'gh api --method GET repos/Random2079/Portfolio',
    'git status --short; gh pr list --limit 4 --repo Random2079/Portfolio | Select-Object -First 2',
    'git status -sb 2>&1',
    'git status -sb 2>&1; git diff --check 2>&1',
    'gh repo view Random2079/Portfolio --json name,visibility 2>&1',
    'git status -sb && git log --oneline -3',
    'git status -sb || git log --oneline -3',
    'git branch -a; git rev-parse --verify main 2>&1; git rev-parse --verify origin/main 2>&1; git log --oneline --decorate --graph -20 HEAD origin/main main 2>&1',
    'git log --oneline main..HEAD 2>$null; if (-not $?) { git log --oneline master..HEAD 2>$null }; git diff --stat main...HEAD 2>$null; if (-not $?) { git diff --stat master...HEAD 2>$null }; gh repo view Random2079/Portfolio --json description,homepageUrl,repositoryTopics,isPrivate,url 2>&1; gh api repos/Random2079/Cursor-TTS/contents/docs --jq ".[].name" 2>&1',
    'git branch -a; git log --oneline --all --decorate -15; git show main:README.md 2>$null | Select-Object -First 5; git diff --stat main...HEAD 2>$null; git ls-tree -r --name-only HEAD',
    'git status -sb; git branch -vv; git log --oneline -12; git merge-base HEAD main 2>$null; git log --oneline main..HEAD 2>$null; git diff --stat main...HEAD 2>$null; git ls-tree -r --name-only HEAD',
])
def test_read_operations_are_approved_with_varied_options(repo, command):
    assert automatic(repo, command)


@pytest.mark.parametrize('command', [
    'Get-Location -StackName outside',
    'Get-Location | Get-Content',
    'Get-Location | Select-Object -ExpandProperty Path; Set-Location ..',
    'Get-Location; Write-Output "Location: $(Get-Location)"',
    'Write-Output (Get-Location); Get-Location',
    'Write-Output "Location: (workspace)"; Get-Content -LiteralPath ../outside.txt',
    'Get-Location; Write-Output "Location: (workspace)" > result.txt',
    'Write-Output -OutVariable result "Location: (workspace)"',
    'git status -sb; git push',
    'git status | Remove-Item -Path README.md',
    'git branch publishing',
    'git diff --output=README.md',
    'git --config-env=core.pager=PAYLOAD log',
    'git -c pager.log=not-approved log',
    'git diff --no-index .. README.md',
    'gh api repos/Random2079/Portfolio --field visibility=public',
    'gh api --method DELETE repos/Random2079/Portfolio',
    'gh pr merge 12',
    'gh repo view --web',
    'git log $(Remove-Item README.md)',
    'git status > README.md',
    'git status 2> README.md',
    'git status *>&1',
    'git status 2>&1 > README.md',
    'git status 2>&1; Remove-Item README.md',
    'git status 2>&1 | Out-File README.md',
    'git status 2>&1; $(Remove-Item README.md)',
    '& { git status 2>&1 }',
    'gh pr list --jq --% --web',
    'git status 2>&1 | & "git" status',
    'if ($true) { git status 2>&1 }',
    'git status; if (-not $?) { git push }',
    'git status; if (-not $?) { git status } else { git push }',
    'git status 2>$(Write-Output README.md)',
    'git status 2>$output',
    'git show HEAD:../outside.txt',
    'git status 2>&1 && git push',
    '#requires -Modules UntrustedModule\ngit status 2>&1',
    'git status; & python tests.py',
    'pytest -q',
    "Write-Output '..' | Get-Item",
])
def test_unknown_or_mutating_operation_cannot_inherit_read_permission(repo, command):
    assert not automatic(repo, command)


def test_native_edit_is_scoped_and_deletion_waits(repo):
    policy = AcpPermissionRequests()
    def safe(kind, path):
        return policy._automatic_read(repo, {'kind': kind, 'rawInput': {'path': str(path)}})
    assert safe('read', repo / 'README.md')
    assert safe('edit', repo / 'README.md')
    assert not safe('edit', repo.parent / 'README.md')
    assert not safe('edit', repo / '.git' / 'config')
    assert not safe('write', repo / '.cursor' / 'cli.json')
    assert not safe('delete', repo / 'README.md')


def test_git_config_with_external_driver_requires_owner(repo):
    subprocess.run(['git', '-C', str(repo), 'config', 'diff.external', 'untrusted-driver'], check=True)
    assert not automatic(repo, 'git diff --stat')


def test_policy_logs_each_rejected_operation_and_loaded_version(repo):
    records = []
    broker = AcpPermissionRequests(diagnose=records.append)
    broker._notify = lambda _: broker.answer(broker.view()[0]['id'], False)
    tool = {'kind': 'execute', 'rawInput': {'command': 'git status; git push; git status > private.txt; $(Get-Item private.txt)'}}
    assert broker.wait('diagnostic-case', repo, tool, lambda: False) is False
    assert len(records) == 1
    assert records[0]['task_id'] == 'diagnostic-case'
    assert records[0]['policy_version']
    assert records[0]['decision'] == 'manual'
    assert records[0]['rejected'] == [
        {'operation': 2, 'reason': 'git_not_read_only'},
        {'operation': 3, 'reason': 'file_redirection'},
        {'operation': 4, 'reason': 'dynamic_expression'},
    ]
    assert 'private.txt' not in str(records)


def test_module_resolution_directives_do_not_reach_powershell(repo, monkeypatch):
    from cli_dispatcher import cursor_cli_policy

    def unexpected(_source):
        pytest.fail('A module-resolution directive reached the PowerShell parser')

    monkeypatch.setattr(cursor_cli_policy, '_parse_powershell', unexpected)
    assert not automatic(repo, "using module './untrusted.psm1'\ngit status")
    assert not automatic(repo, '#requires -Modules UntrustedModule\ngit status')
    assert not automatic(repo, 'Configuration Untrusted { }')


def test_plain_pager_environment_is_allowed_but_custom_pagers_wait(repo, monkeypatch):
    for key in ('PAGER', 'GIT_PAGER', 'GH_PAGER'):
        monkeypatch.setenv(key, 'cat')
    assert automatic(repo, 'git log -2')
    assert automatic(repo, 'gh repo view Random2079/Portfolio')
    monkeypatch.setenv('GIT_PAGER', 'custom-pager')
    monkeypatch.setenv('GH_PAGER', 'custom-pager')
    assert not automatic(repo, 'git log -2')
    assert not automatic(repo, 'gh repo view Random2079/Portfolio')


def test_only_bridge_owned_checker_is_approved(repo):
    (repo / 'README.md').write_text('[self](README.md)', encoding='utf-8')
    assert automatic(repo, f'& "{sys.executable}" -I -B "{CHECKER}"')
    assert not automatic(repo, f'& "{sys.executable}" -I -B "check_markdown_links.py"')
    assert not automatic(repo, f'& "{sys.executable}" -I -B "{CHECKER}" --anything')
    result = subprocess.run([sys.executable, '-I', '-B', str(CHECKER)], cwd=repo,
                            capture_output=True, text=True, check=True)
    assert 'MARKDOWN_LINKS_OK' in result.stdout
