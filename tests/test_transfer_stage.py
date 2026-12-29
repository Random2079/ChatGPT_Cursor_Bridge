"""Current stage of the compact transfer: document-driven, not a number heuristic."""
from pathlib import Path

import pytest

from cli_dispatcher.handoff_recovery import prepare_session_transfer

SESSION = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
PROJECT_ID = 'a0000000-0000-4000-8000-000000000001'
GIT = dict(head='b' * 40, branch='dev', wip=7, upstream='origin/dev', cached_head='a' * 40,
           subject='stage', committed_at='2026-12-21')
LONG = ('M1.1–M1.4 реализованы; M1.5 закрыл потерю ответов; M1.6 исправил сбой из inbox №623; '
        'M1.7 снял блокировку переноса историческими результатами другого исполнителя; '
        'M1.8 передаёт содержимое последних результатов сессии в компактный контекст; '
        'требуется перезапуск Production')


def docs(project: Path, *, plan_phase=LONG, work='## Текущая работа — M1.8: содержимое результатов\n\n'
                                               'Работа M1.8 на диске: генератор получает тексты.\n'):
    (project / 'README.md').write_text(
        '# Test\n\nЦель проекта — перенос контекста.\n\n## Что умеет\n\n| Возможность |\n|---|\n| Перенос |\n',
        encoding='utf-8')
    (project / 'plan.md').write_text(
        f'> Сейчас: **{plan_phase}**\n> Ближайший результат: **передача контекста**\n', encoding='utf-8')
    (project / 'MAP.md').write_text(
        '## MAP\n\n### M1.8 — содержимое последних результатов (23 декабря)\n\n'
        '- 📍 Git: ветка dev, HEAD bbbb.\n- ✅ Реализовано минимально.\n', encoding='utf-8')
    (project / 'DEV_HANDOFF.md').write_text(
        '| HEAD local | `bbbbbbb` |\n\n' + work + '\n## Ранее — M1.7: прошлый этап\n\nСтарая работа.\n',
        encoding='utf-8')
    (project / 'ARCHITECTURE.md').write_text(
        'Bridge — транспорт и диспетчер. handoff_recovery готовит перенос.\n', encoding='utf-8')
    (project / 'AGENTS.md').write_text(
        '- Не отправляй реальные сообщения без разрешения.\n', encoding='utf-8')


def build(project, monkeypatch, *, limit=12000, **kwargs):
    docs(project, **kwargs)
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    return prepare_session_transfer(
        project, inputs=dict(project_rows=[], lane={}, result_rows=[], inbox={}, returns={},
                             incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, model='m', mode='agent',
        limit=limit)


def stage_section(text):
    return text[text.index('## Цель проекта и текущий этап'):text.index('## Решения, ограничения')]


def test_long_stage_is_not_cut_at_the_old_190_limit(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch)['transfer']
    stage = stage_section(text)
    assert 'M1.8' in stage and 'требуется перезапуск Production' in stage
    assert 'M1.8 передаёт содержимое последних результатов сессии' in stage


def test_stage_comes_from_documents_not_from_the_highest_number(tmp_path, monkeypatch):
    # A higher number exists only in the history section of DEV_HANDOFF.md.
    text = build(tmp_path, monkeypatch, work='## Текущая работа — M1.8: на диске\n\nРабота идёт.\n',
                 plan_phase='этап A')['transfer']
    stage = stage_section(text)
    assert 'M1.8: на диске' in stage
    assert 'M1.7: прошлый этап' not in stage


def test_project_state_and_agent_history_stay_apart(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch)['transfer']
    stage = stage_section(text)
    assert 'Этап по plan.md' in stage
    assert 'Текущая работа:' in stage
    assert 'Состояние реализации:' in stage
    # The MAP Git line belongs to the Git section, not to the implementation state.
    assert 'HEAD `90305eb' not in stage and 'ветка `cursor' not in stage


def test_missing_documents_are_reported_not_invented(tmp_path, monkeypatch):
    docs(tmp_path)
    (tmp_path / 'DEV_HANDOFF.md').unlink()
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    result = prepare_session_transfer(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=[], inbox={}, returns={},
                              incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, limit=12000)
    stage = stage_section(result['transfer'])
    assert 'Этап по plan.md' in stage
    assert 'Текущая работа:' not in stage


def test_restrictions_survive_the_size_limit_with_the_new_stage_lines(tmp_path, monkeypatch):
    result = build(tmp_path, monkeypatch, limit=2400)
    text = result['transfer']
    assert len(text) <= 2400
    assert 'Не отправляй реальные сообщения без разрешения.' in text
    assert 'Подтверди получение' in text


def test_current_stage_survives_trimming_before_background_lines(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch, limit=2600)['transfer']
    assert len(text) <= 2600
    stage = stage_section(text)
    assert 'Этап по plan.md' in stage
    assert 'M1.8 передаёт содержимое последних результатов сессии' in stage


@pytest.mark.parametrize('phase', ['этап A', LONG])
def test_stage_line_present_for_short_and_long_markers(tmp_path, monkeypatch, phase):
    text = build(tmp_path, monkeypatch, plan_phase=phase)['transfer']
    assert 'Этап по plan.md' in stage_section(text)
