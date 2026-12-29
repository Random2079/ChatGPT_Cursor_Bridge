from cli_dispatcher.handoff_recovery import prepare_project_handoff, redact


def build(project, **kwargs):
    return prepare_project_handoff(project, inputs=dict(
        project_rows=[], lane={}, result_rows=[], inbox={}, returns={}, incomplete=False,
        accepted_id=None, **kwargs.pop("inputs", {})), **kwargs)


def test_missing_sources_do_not_invent_release_or_acceptance(tmp_path):
    result = build(tmp_path)
    for label in ("Рабочая копия", "Локальный коммит", "Remote", "Загруженный код", "Приёмка"):
        assert label in result["handoff"]
    assert "неизвестно" in result["handoff"].lower()
    assert "Сформирован " in result["handoff"]
    assert result["incomplete"]


def test_dated_git_correction_and_result_conflict_keep_delivery_separate(tmp_path, monkeypatch):
    (tmp_path / "README.md").write_text("# Test\n\nРабочая цель проекта\nи возврат результата.\n", encoding="utf-8")
    (tmp_path / "plan.md").write_text("> Сейчас: **M4**\n> Ближайший результат: **Приёмка**\n", encoding="utf-8")
    (tmp_path / "MAP.md").write_text("## M4\n\nСостояние зафиксировано.", encoding="utf-8")
    (tmp_path / "DEV_HANDOFF.md").write_text("| HEAD local | `aaaaaaa` |\n", encoding="utf-8")
    monkeypatch.setattr("cli_dispatcher.handoff_recovery._read_git", lambda *_a, **_k: {
        "head": "b" * 40, "branch": "dev", "wip": 2, "upstream": "origin/dev", "cached_head": "a" * 40,
        "correction": True,
    })
    result = prepare_project_handoff(tmp_path, inputs=dict(
        project_rows=[], lane={"r1": "running"}, inbox={}, accepted_id=None, incomplete=False,
        result_rows=[dict(task_id="r1", status="answered", has_result=True, stored_at=1730000000)],
        returns={"r1": "uncertain"}), production_pid=222, notes="TOKEN=must-not-copy")
    text = result["handoff"]
    assert len(text) <= 12000
    assert "Рабочая цель проекта и возврат результата." in text
    assert "Устарело" in text and "aaaaaaa" in text and "bbbbbbb" in text
    assert "Противоречие" in text
    assert "доставка не подтверждена (uncertain)" in text
    assert "PID 222" in text and "Загруженный код" in text and "неизвестно" in text.lower()
    assert "must-not-copy" not in repr(result)
    assert "r1" in result["unfinished_ids"] and result["incomplete"]
    assert "r1" not in text


def test_secret_redaction_hides_multiline_private_key_and_session_path():
    raw = ("title\nTOKEN=fixture-token\n-----BEGIN PRIVATE KEY-----\n"
           "arbitrary-sensitive-material\n-----END PRIVATE KEY-----\n"
           "Cursor aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\n"
           "url https://someone:password-in-url@example.com/path\nend")
    clean = redact(raw)
    for value in ("fixture-token", "arbitrary-sensitive-material", "aaaaaaaa-bbbb", "password-in-url"):
        assert value not in clean
    assert "title" in clean and "end" in clean


def test_unstable_git_and_inaccessible_return_are_not_reported_as_verified(tmp_path, monkeypatch):
    monkeypatch.setattr("cli_dispatcher.handoff_recovery._read_git", lambda *_a, **_k: {"conflict": True})
    result = build(tmp_path, source_health={"returns": False})
    assert "Противоречие" in result["handoff"]
    assert "Локальный коммит" in result["handoff"] and "неизвестно" in result["handoff"].lower()
    assert not next(item for item in result["sources"] if item["ref"] == "R")["available"]


AGENT_INSTRUCTION = (
    "Ты продолжаешь существующую разработку. Сначала восстанови контекст по этому документу, "
    "затем прочитай указанные MAP.md, plan.md и релевантные Skills. Сверь Git HEAD и фактическое "
    "состояние проекта. Не повторяй завершённую работу и не выполняй действия, запрещённые владельцем. "
    "После проверки продолжай с указанного безопасного следующего шага"
)


def _agent_project(tmp_path):
    (tmp_path / "README.md").write_text(
        "# Demo\n\nЛокальный транспорт для передачи задания исполнителю и возврата результата.\n\n"
        "Bridge не подменяет исполнителя.\n\n"
        "## Что умеет\n\n| Возможность | Описание |\n|---|---|\n| Передача команды | Доставка |\n",
        encoding="utf-8",
    )
    (tmp_path / "plan.md").write_text(
        "> Сейчас: **M4 — handoff**\n> Ближайший результат: **ручная приёмка**\n\n"
        "9. ❌ Штатный выход не выполнен.\n",
        encoding="utf-8",
    )
    (tmp_path / "MAP.md").write_text(
        "# MAP\n\n### M4\n\n- Production не загружал новый UI.\n"
        "- Повторная визуальная приёмка владельцем **не принята**.\n"
        "- Tray «Выход» не открыл пункт меню; taskkill не применялся.\n",
        encoding="utf-8",
    )
    (tmp_path / "DEV_HANDOFF.md").write_text(
        "| HEAD local | `aaaaaaa` |\nСейчас: Production **111**.\n",
        encoding="utf-8",
    )
    (tmp_path / "ARCHITECTURE.md").write_text(
        "# Архитектура\n\nBridge — транспорт и диспетчер, а не вторая копия исполнителя.\n"
        "Основной маршрут: расширение Chrome, Native Messaging и локальный Bridge.\n",
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        "- Живые отправки выполнять только по согласованному разрешению владельца.\n"
        "- Не начинать M5 без отдельного решения.\n",
        encoding="utf-8",
    )
    return tmp_path


def test_agent_handoff_restores_goal_stage_architecture_and_next_step(tmp_path, monkeypatch):
    _agent_project(tmp_path)
    monkeypatch.setattr("cli_dispatcher.handoff_recovery._read_git", lambda *_a, **_k: {
        "head": "b" * 40, "branch": "dev", "wip": 2, "upstream": "origin/dev",
        "cached_head": "a" * 40, "subject": "Context UI", "committed_at": "2026-12-20",
    })
    text = prepare_project_handoff(tmp_path, inputs=dict(
        project_rows=[], lane={"open-1": "queued"}, inbox={}, accepted_id=None, incomplete=False,
        result_rows=[dict(task_id="open-1", status="answered", has_result=True, stored_at=1730000000)],
        returns={"open-1": "uncertain"}), production_pid=222)["handoff"]
    assert AGENT_INSTRUCTION in text
    for section in (
        "Цель проекта и основные требования владельца",
        "Текущее состояние и этап разработки",
        "Реализованные возможности",
        "Важные архитектурные решения и причины их принятия",
        "Ограничения и запреты владельца",
        "Незавершённые задачи и текущие блокеры",
        "Известные ошибки и уже испробованные способы исправления",
        "Следующий безопасный шаг для агента",
    ):
        assert section in text
    assert "Локальный транспорт для передачи задания" in text
    assert "M4 — handoff" in text
    assert "транспорт и диспетчер" in text
    assert "ручная приёмка" in text
    assert "Передача команды" in text


def test_agent_handoff_keeps_owner_limits_and_does_not_invent_release(tmp_path, monkeypatch):
    _agent_project(tmp_path)
    monkeypatch.setattr("cli_dispatcher.handoff_recovery._read_git", lambda *_a, **_k: {
        "head": "b" * 40, "branch": "dev", "wip": 2, "upstream": "origin/dev", "cached_head": "a" * 40,
    })
    text = build(tmp_path)["handoff"]
    assert "согласованному разрешению владельца" in text
    assert "Не начинать M5" in text
    for label in ("Рабочая копия", "Локальный коммит", "Remote", "Загруженный код", "Приёмка"):
        assert label in text
    assert "неизвестно" in text.lower()
    assert "опубликован" not in text.lower()
    assert "принят владельцем" not in text.lower()
    assert "bbbbbbb" in text and "dev" in text


def test_agent_handoff_marks_stale_facts_and_hides_noise(tmp_path, monkeypatch):
    _agent_project(tmp_path)
    monkeypatch.setattr("cli_dispatcher.handoff_recovery._read_git", lambda *_a, **_k: {
        "head": "b" * 40, "branch": "dev", "wip": 2, "upstream": "origin/dev", "cached_head": "a" * 40,
        "subject": "Context UI", "committed_at": "2026-12-20",
    })
    text = prepare_project_handoff(tmp_path, inputs=dict(
        project_rows=[], lane={}, inbox={}, accepted_id=None, incomplete=False,
        result_rows=[dict(task_id="very-long-task-id-123456", status="answered", has_result=True)],
        returns={"very-long-task-id-123456": "uncertain"}), production_pid=222,
        cursor_sources=[("BridgeCursor", {"count": 9, "reliability": "confirmed"})])["handoff"]
    assert "Устарело" in text and "aaaaaaa" in text and "111" in text and "222" in text
    assert "very-long-task-id-123456" not in text
    assert "Незавершённых записей: 1" in text
    assert "доставка не подтверждена (uncertain)" in text
    assert "обнаружено сохранённых summary 9" in text
    assert "сверено с архивом" in text
    body = text.split("## Источники", 1)[0]
    assert "[G]" not in body and "[D1]" not in body and "[C1]" not in body
    assert body.count("2026-") <= 3
    assert "Tray" in text or "Выход" in text
    assert "taskkill не применялся" in text


def test_agent_handoff_does_not_mix_original_cursor_summary(tmp_path):
    _agent_project(tmp_path)
    text = build(tmp_path, cursor_sources=[("BridgeCursor", {"count": 9, "reliability": "confirmed"})])["handoff"]
    assert "<conversation_summary>" not in text
    assert "This session is being continued" not in text
    assert "оригинальные summary" in text.lower() or "тексты доступны отдельно" in text.lower()


def test_agent_handoff_does_not_mark_distinct_doc_facts_as_conflicts(tmp_path):
    _agent_project(tmp_path)
    text = build(tmp_path)["handoff"]
    assert "Противоречие" not in text
    assert "Локальный транспорт для передачи задания" in text
    assert "Основной маршрут: расширение Chrome" in text
    assert "Demo" not in text.split("## Цель проекта", 1)[1].split("## ", 1)[0]
