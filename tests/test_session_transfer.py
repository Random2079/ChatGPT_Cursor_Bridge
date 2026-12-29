"""Compact transfer text for a new ACP session. Reuses the M4 handoff."""
from pathlib import Path

import pytest

from cli_dispatcher.handoff_recovery import (
    AGENT_INSTRUCTION, prepare_project_handoff, prepare_session_transfer, redact,
)

SESSION = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
PROJECT_ID = 'a0000000-0000-4000-8000-000000000001'
GIT = dict(head='b' * 40, branch='dev', wip=7, upstream='origin/dev', cached_head='a' * 40,
           subject='stage', committed_at='2026-12-21')


def docs(project: Path, *, agents=True, long_results=False):
    (project / 'README.md').write_text(
        '# Test\n\nЦель проекта — перенос контекста.\n\n## Что умеет\n\n| Возможность |\n|---|\n| Перенос |\n',
        encoding='utf-8')
    (project / 'plan.md').write_text(
        '> Сейчас: **M9.08**\n> Ближайший результат: **передача контекста**\n', encoding='utf-8')
    (project / 'MAP.md').write_text('## M9.08\n\nСостояние зафиксировано.\n', encoding='utf-8')
    (project / 'DEV_HANDOFF.md').write_text('| HEAD local | `bbbbbbb` |\n', encoding='utf-8')
    (project / 'ARCHITECTURE.md').write_text(
        'Bridge — транспорт и диспетчер. handoff_recovery готовит перенос.\n', encoding='utf-8')
    if agents:
        (project / 'AGENTS.md').write_text(
            '- Не отправляй реальные сообщения без разрешения.\n'
            '- Не перезапускай Production.\n', encoding='utf-8')
    if long_results:
        (project / 'MAP.md').write_text(
            '## M9.08\n\n' + '\n'.join(f'- Результат номер {n}: подтверждён.' for n in range(200)),
            encoding='utf-8')


def build(project, monkeypatch, *, notes='', limit=12000, agents=True, long_results=False,
          session_id=SESSION):
    docs(project, agents=agents, long_results=long_results)
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    return prepare_session_transfer(
        project, inputs=dict(project_rows=[], lane={}, result_rows=[], inbox={}, returns={},
                             incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=session_id,
        model='deepseek-v41-flash-1017[reasoning_effort=high]', mode='agent',
        notes=notes, skills=('documentation-gate', 'git-workflow-agent-sync'), limit=limit)


def test_full_context_has_required_sections_in_order(tmp_path, monkeypatch):
    result = build(tmp_path, monkeypatch, notes='Решения: держать M4 handoff.')
    text = result['transfer']
    assert result['incomplete'] is False
    order = ['## Идентификаторы', '## Рабочая копия и Git', '## Цель проекта и текущий этап',
             '## Решения, ограничения и запреты владельца',
             '## Последние значимые результаты', '## Незавершённая работа и безопасный следующий шаг',
             '## Каноническая документация и Skills', '## Инструкция новой сессии']
    positions = [text.index(item) for item in order]
    assert positions == sorted(positions)
    assert 'BridgeCursor' in text and PROJECT_ID in text and SESSION in text
    assert str(tmp_path) in text
    assert GIT['head'][:12] in text and 'dev' in text and 'Записей WIP: 7' in text
    assert 'M9.08' in text
    assert 'Решения: держать M4 handoff.' in text
    assert 'Не отправляй реальные сообщения без разрешения.' in text
    assert 'documentation-gate' in text and 'git-workflow-agent-sync' in text
    assert len(text) <= 12000


def test_empty_notes_are_stated_and_not_confused_with_missing_sources(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch, notes='')['transfer']
    assert 'Дополнительных заметок владельца нет.' in text
    assert 'AGENTS.md недоступен' not in text


def test_unavailable_restriction_source_is_reported_as_incomplete(tmp_path, monkeypatch):
    result = build(tmp_path, monkeypatch, agents=False)
    text = result['transfer']
    assert 'AGENTS.md недоступен' in text
    assert 'Дополнительных заметок владельца нет.' in text
    assert result['incomplete'] is True


def test_secrets_are_redacted_but_identifiers_survive(tmp_path, monkeypatch):
    result = build(tmp_path, monkeypatch, notes='TOKEN=must-not-copy')
    text = result['transfer']
    assert 'must-not-copy' not in text
    assert SESSION in text and PROJECT_ID in text
    assert SESSION in text
    assert 'must-not-copy' not in repr(result)


def test_size_limit_keeps_restrictions_and_reports_incomplete(tmp_path, monkeypatch):
    many = [dict(task_id=f'r{n}', status='answered', has_result=True, stored_at=1730000000 + n)
            for n in range(8)]
    docs(tmp_path)
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    full = prepare_session_transfer(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=many, inbox={}, returns={},
                              incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, limit=12000)
    assert full['transfer'].count('- Результат') == 8

    trimmed = prepare_session_transfer(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=many, inbox={}, returns={},
                              incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, limit=2100)
    assert len(trimmed['transfer']) <= 2100
    assert trimmed['transfer'].count('- Результат') < 8
    assert 'Не отправляй реальные сообщения без разрешения.' in trimmed['transfer']
    assert '## Решения, ограничения и запреты владельца' in trimmed['transfer']
    assert 'Подтверди получение' in trimmed['transfer']
    assert trimmed['incomplete'] is False

    too_small = prepare_session_transfer(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=many, inbox={}, returns={},
                              incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, limit=300)
    assert too_small['transfer'] == ''
    assert too_small['incomplete'] is True
    assert 'лимит' in too_small['detail']


def test_history_is_reference_only_and_never_replayed(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch, notes='')['transfer']
    tail = text[text.index('## Инструкция новой сессии'):]
    assert 'Подтверди получение' in tail
    assert 'ожидай следующего задания' in tail
    assert 'не продолжай' in tail.lower()
    assert 'справочно' in text.lower()
    for forbidden in ('продолжай с', 'выполни заново', 'повтори задание'):
        assert forbidden not in tail.lower()


def test_git_state_is_not_duplicated_in_the_phase_section(tmp_path, monkeypatch):
    text = build(tmp_path, monkeypatch)['transfer']
    phase = text[text.index('## Цель проекта и текущий этап'):text.index('## Решения, ограничения')]
    assert '## Рабочая копия и Git' in text
    for duplicate in ('- Рабочая копия:', '- Локальный коммит:', '- Remote:'):
        assert duplicate not in phase
    assert 'Приёмка:' in phase


def test_manual_m4_handoff_is_unchanged(tmp_path, monkeypatch):
    docs(tmp_path)
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    result = prepare_project_handoff(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=[], inbox={}, returns={},
                              incomplete=False, accepted_id=None), notes='')
    assert AGENT_INSTRUCTION in result['handoff']
    assert '## Ограничения и запреты владельца' in result['handoff']


def test_redact_still_masks_secrets(tmp_path):
    assert 'must-not-copy' not in redact('TOKEN=must-not-copy')


def test_session_results_carry_task_and_answer_as_reference(tmp_path, monkeypatch):
    docs(tmp_path)
    monkeypatch.setattr('cli_dispatcher.handoff_recovery._read_git', lambda *_: dict(GIT))
    marker = 'SESSION-FACT-9911'
    rows = [
        dict(task_id='own-1', status='answered', has_result=True, stored_at=1730000100,
             alias='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION,
             request_text=f'Сделай {marker}', text=f'Готово: {marker}'),
        dict(task_id='foreign-1', status='answered', has_result=True, stored_at=1730000200,
             alias='Codex', project_id='Bridge', session_id='',
             request_text='Чужое задание', text='FOREIGN-BODY'),
        dict(task_id='other-session', status='answered', has_result=True, stored_at=1730000300,
             alias='BridgeCursor', project_id=PROJECT_ID, session_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
             request_text='Другая сессия', text='OTHER-SESSION-BODY'),
        dict(task_id='secret-1', status='answered', has_result=True, stored_at=1730000000,
             alias='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION,
             request_text='TOKEN=must-not-copy', text='ok'),
    ]
    result = prepare_session_transfer(
        tmp_path, inputs=dict(project_rows=[], lane={}, result_rows=rows, inbox={}, returns={},
                              incomplete=False, accepted_id=None),
        agent='BridgeCursor', project_id=PROJECT_ID, session_id=SESSION, limit=12000,
        session_summary='Сводка: держать текущий этап.')
    text = result['transfer']
    assert marker in text
    assert 'Сделай SESSION-FACT-9911' in text
    assert 'FOREIGN-BODY' not in text and 'OTHER-SESSION-BODY' not in text
    assert 'must-not-copy' not in text
    assert 'Сводка Cursor исходной сессии' in text
    assert 'повторно не выполнять' in text
    assert 'справочно' in text.lower()
    assert len(text) <= 12000
