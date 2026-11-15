"""Read-only connection report for Автопередача.

Reads saved files, a CDP target list, and memory already collected by the
open panel. It does not read page DOM, focus a window, send a task, or
write baseline, journal, or chat data.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bridge.send_journal.store import _is_unresolved_row

_ZONE = ZoneInfo("Asia/Yekaterinburg")
_SECRET = re.compile(
    r"(?i)(api[_-]?key|secret|bearer\s+[a-z0-9._\-]{8,}|sk-[a-z0-9]{8,}|cursor_[a-z0-9]{12,})"
)
_BUILD = re.compile(r"index-[A-Za-z0-9_-]+\.js")


def public_text(value, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    if _SECRET.search(text):
        return "скрыто: похоже на секрет"
    return text[:limit]


def disk_build(root: Path) -> str:
    html = root / "desktop_ui" / "dist" / "index.html"
    if not html.is_file():
        return "сборка dist не найдена"
    match = _BUILD.search(html.read_text(encoding="utf-8"))
    return match.group(0) if match else "имя сборки в dist не найдено"


def window_build(value: str) -> str:
    match = _BUILD.search(str(value or ""))
    return match.group(0) if match else "окно не сообщило сборку"


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"_unreadable": True}
    return data if isinstance(data, dict) else {"_unreadable": True}


def _journal_facts(path: Path) -> dict:
    if not path.is_file():
        return dict(present=False, error="", unresolved=[], abandoned=0, last=None)
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as db:
            rows = db.execute(
                "SELECT operation_id, phase, result, exception_text, manual_outcome "
                "FROM send_operations ORDER BY updated_at DESC"
            ).fetchall()
    except sqlite3.Error as exc:
        return dict(present=True, error=public_text(exc), unresolved=[], abandoned=0, last=None)
    unresolved = [
        {"id": row[0], "phase": row[1], "result": row[2], "reason": public_text(row[3])}
        for row in rows if _is_unresolved_row(row[1], row[2])
    ]
    abandoned = sum(1 for row in rows if row[4] == "abandoned" or row[2] == "abandoned")
    last = None
    if rows:
        last = {"id": rows[0][0], "phase": rows[0][1], "result": rows[0][2], "reason": public_text(rows[0][3])}
    return dict(present=True, error="", unresolved=unresolved, abandoned=abandoned, last=last)


def _pin_from_url(url: str) -> str:
    match = re.search(r"/c/([A-Za-z0-9_-]{8,})", url or "")
    return match.group(1) if match else ""


def collect_auto_transfer_report(
    data_dir: Path,
    journal_path: Path,
    *,
    ui_build: str = "",
    transport: str = "cdp",
    memory: dict | None = None,
    list_targets=None,
    agent_present=None,
    dist_root: Path | None = None,
    now: datetime | None = None,
) -> str:
    data_dir = Path(data_dir)
    memory = dict(memory or {})
    moment = now or datetime.now(_ZONE)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_ZONE)
    local = moment.astimezone(_ZONE)
    root = dist_root or Path(__file__).resolve().parents[1]
    running = window_build(ui_build)
    saved = disk_build(root)
    transport = transport if transport in ("cdp", "acp") else "cdp"
    state = _read_json(data_dir / "auto_transfer_cdp" / "state.json")
    chats = _read_json(data_dir / "auto_transfer_chats.json")
    session = _read_json(data_dir / "auto_transfer_cdp" / "acp_live" / "session.json")
    live = _read_json(data_dir / "auto_transfer_cdp" / "acp_live" / "state.json")
    journal = _journal_facts(Path(journal_path))
    targets, target_error = _targets(list_targets)
    facts = _assemble(
        local=local, running=running, saved=saved, transport=transport,
        state=state, chats=chats, session=session, live=live, memory=memory,
        journal=journal, targets=targets, target_error=target_error,
        agent_present=_agent(agent_present),
    )
    return _render(facts)


def _targets(list_targets) -> tuple[list[dict], str]:
    if list_targets is None:
        return [], "список вкладок не запрашивался"
    try:
        raw = list_targets() or []
    except Exception as exc:  # noqa: BLE001
        return [], public_text(exc) or "CDP не ответил"
    items = []
    for item in raw:
        target_id = str(getattr(item, "target_id", "") or (item.get("target_id") if isinstance(item, dict) else ""))
        url = str(getattr(item, "url", "") or (item.get("url") if isinstance(item, dict) else ""))
        title = public_text(getattr(item, "title", "") if not isinstance(item, dict) else item.get("title"), 60)
        if target_id:
            items.append({"target_id": target_id, "url": url, "title": title, "pin": _pin_from_url(url)})
    return items, ""


def _agent(agent_present) -> str:
    if agent_present is None:
        return "не проверялся"
    try:
        found = bool(agent_present())
    except Exception as exc:  # noqa: BLE001
        return "проверка не удалась: " + (public_text(exc) or "ошибка")
    return "найден, процесс не запускался" if found else "не найден, процесс не запускался"


def _assemble(**parts) -> dict:
    state, chats, memory = parts["state"], parts["chats"], parts["memory"]
    selection = chats.get("selection") if isinstance(chats.get("selection"), dict) else {}
    binding = memory.get("binding") if isinstance(memory.get("binding"), dict) else {}
    pin = str(binding.get("confirmed_gpt_pin") or binding.get("selected_gpt_pin") or selection.get("gpt_pin") or "")
    target_id = str(binding.get("opened_gpt_target_id") or selection.get("gpt_target_id") or "")
    receipts = [item for item in state.get("observation_baselines") or [] if isinstance(item, dict) and item.get("gpt_pin") == pin and item.get("anchor_id")]
    anchor = receipts[-1]["anchor_id"] if receipts else ""
    order = memory.get("ordering_status") or ""
    if not order and state.get("_unreadable"):
        order = "unreadable"
    gpt_error = public_text(memory.get("error") or "")
    live_state = memory.get("acp_live") if isinstance(memory.get("acp_live"), dict) else {}
    if not live_state and isinstance(parts["live"].get("state"), str):
        attempt = (parts["live"].get("attempts") or [{}])[-1] if isinstance(parts["live"].get("attempts"), list) else {}
        attempt = attempt if isinstance(attempt, dict) else {}
        live_state = {
            "state": parts["live"].get("state"),
            "operation_id": attempt.get("operation_id") or "",
            "error": public_text(parts["live"].get("error")),
            "matched": bool(attempt.get("matched")),
        }
    return dict(
        parts,
        pin=pin,
        target_id=target_id,
        anchor=str(memory.get("anchor") or anchor),
        anchor_saved=bool(anchor),
        ordering=str(order or ("baseline_required" if pin and not anchor else "")),
        gpt_error=gpt_error,
        live_state=live_state,
        closure=str(state.get("closure_outcome") or ""),
        lane_state=str(state.get("state") or ""),
        lane_operation=str(state.get("operation_id") or ""),
    )


def _verdict(facts: dict) -> tuple[str, str, str]:
    journal = facts["journal"]
    if journal.get("error"):
        return "BLOCKED", "Journal не прочитан: " + journal["error"], "Не удаляйте и не исправляйте journal вручную. Повторите копирование диагностики."
    if journal["unresolved"]:
        item = journal["unresolved"][0]
        return (
            "BLOCKED",
            f"Journal блокирует операции: {item['id']} {item['phase']}/{item['result']}.",
            "Не отправляйте эту операцию снова. Диагностика её не закрывает и не повторяет.",
        )
    if facts["lane_state"] in ("uncertain", "paused_restart", "blocked", "finalizing_unsent"):
        return "BLOCKED", f"Сохранённая передача в состоянии {facts['lane_state']}.", "Дождитесь отдельного решения по этой попытке. Новую отправку не запускайте."
    if facts["target_error"]:
        return "BLOCKED", "GPT CDP недоступен: " + facts["target_error"] + ".", "Откройте уже существующий профиль Chrome Bridge. Эта кнопка браузер не запускает и окно не активирует."
    if not facts["pin"]:
        return "BLOCKED", "GPT-чат для автопередачи не выбран.", "Выберите сохранённый GPT-чат в разделе «Автопередача». Выбор ничего не отправляет."
    matched = [item for item in facts["targets"] if item["target_id"] == facts["target_id"]]
    if facts["target_id"] and not matched:
        return "BLOCKED", "Выбранная вкладка GPT закрыта.", "Откройте этот чат в уже запущенном профиле Chrome Bridge. Диагностика вкладку не активирует."
    if matched and matched[0]["pin"] and matched[0]["pin"] != facts["pin"]:
        return "BLOCKED", "URL открытой вкладки больше не совпадает с сохранённым pin.", "Проверьте выбранный GPT-чат. Диагностика чат не переключает."
    if "черновик" in facts["gpt_error"] or "генерац" in facts["gpt_error"]:
        return "BLOCKED", facts["gpt_error"], "Дождитесь конца ответа GPT и уберите черновик вручную."
    if facts["gpt_error"] and facts["ordering"] != "ordering_unproven":
        return "BLOCKED", facts["gpt_error"], "Устраните указанную ошибку GPT. Диагностика сама подключение не меняет."
    if not facts["anchor_saved"] and facts["ordering"] in ("", "baseline_required"):
        return "BLOCKED", "Baseline для выбранного GPT pin не установлена.", "Установите границу отдельной кнопкой после завершённого ответа GPT. Эта диагностика границу не ставит."
    if facts["ordering"] == "ordering_unproven":
        return "BLOCKED", "Граница не видна, а порядок новых сообщений не доказан.", "Прокрутите историю выбранного GPT-чата до сохранённой границы. Отправку не включайте."
    if facts["ordering"] == "idle_offscreen":
        return "BLOCKED", "Сохранённая граница сейчас не видна. Неизвестных ID нет, но порядок нового сообщения не доказан.", "Прокрутите историю GPT до границы. Диагностика окно не переключает."
    if facts["running"] != facts["saved"] and "не" not in facts["running"] and "не" not in facts["saved"]:
        return "BLOCKED", "Открытое окно показывает сборку, которая не совпадает со сборкой на диске.", "Закройте Bridge и откройте ярлык Bridge ещё раз."
    if facts["transport"] == "acp" and facts["agent_present"].startswith("не найден"):
        return "BLOCKED", "Выбран фоновый ACP, а Cursor CLI не найден.", "Установите Cursor Agent CLI. Эта проверка его не запускает."
    if facts["ordering"] in ("ready", "witness_ready"):
        visible = "видна" if facts["ordering"] == "ready" else "не видна, порядок доказан сохранённым witness"
        return "READY", f"GPT pin подтверждён, граница {visible}, journal не блокирует.", "Отправка не включена. Новое задание по-прежнему требует отдельного разрешения."
    return "BLOCKED", "Свежего наблюдения границы нет: диагностика не читает страницу.", "Оставьте «Автопередачу» открытой, пока обычная проверка увидит границу. Кнопка сама DOM не читает."


def _render(facts: dict) -> str:
    status, reason, action = _verdict(facts)
    journal = facts["journal"]
    last = _last_operation(facts)
    matched = next((item for item in facts["targets"] if item["target_id"] == facts["target_id"]), None)
    if facts["target_error"]:
        cdp = "недоступен: " + facts["target_error"]
    else:
        cdp = f"доступен, вкладок {len(facts['targets'])}"
    if not facts["pin"]:
        pin_state = "чат не выбран"
    elif matched and matched["pin"] == facts["pin"]:
        pin_state = "совпадает с открытой вкладкой"
    elif matched:
        pin_state = "вкладка открыта, pin URL не совпадает"
    elif facts["target_id"]:
        pin_state = "сохранён, вкладка в списке CDP не найдена"
    else:
        pin_state = "pin сохранён, target ещё не подтверждён"
    anchor_line = _anchor_line(facts)
    order_line = {
        "ready": "доказан: граница видна, новые сообщения только после неё",
        "witness_ready": "доказан сохранённым witness, хотя граница сейчас не видна",
        "ordering_unproven": "не доказан",
        "idle_offscreen": "не доказан для нового сообщения: граница вне загруженного фрагмента",
        "baseline_required": "не применяется: границы нет",
    }.get(facts["ordering"], "этой кнопкой не перечитывался")
    session_line = "сохранённой сессии нет" if not facts["session"] else (
        "файл сессии есть, восстановление настоящего CLI не доказано"
        if facts["session"].get("resume_verified") is not True else "resume_verified=true"
    )
    same = "да" if facts["running"] == facts["saved"] else "нет"
    lines = [
        "Диагностика автопередачи Bridge",
        f"Время: {facts['local'].strftime('%Y-%m-%d %H:%M:%S %z')}",
        f"Сборка окна: {facts['running']}",
        f"Сборка на диске: {facts['saved']}",
        f"Сборки совпадают: {same}",
        "",
        "GPT",
        f"CDP: {cdp}",
        f"Выбранный чат: pin {facts['pin'] or 'не выбран'}; target {facts['target_id'] or 'не подтверждён'}",
        f"Название вкладки: {matched['title'] if matched and matched['title'] else 'не показано'}",
        f"Состояние pin: {pin_state}",
        f"Ошибка: {facts['gpt_error'] or 'нет'}",
        "",
        "Baseline",
        f"Установлена: {'да' if facts['anchor_saved'] else 'нет'}",
        f"Anchor: {anchor_line}",
        f"Порядок новых сообщений: {order_line}",
        "",
        "ACP",
        f"Транспорт: {facts['transport']}",
        f"CLI: {facts['agent_present']}",
        f"Сессия: {session_line}",
        "Готовность транспорта: выбранный режим не вооружает отправку",
        "",
        "Последняя операция",
        f"ID: {last['id'] or 'нет'}",
        f"Статус: {last['status']}",
        f"Причина остановки: {last['reason'] or 'нет'}",
        "Текст задания: не включён",
        "",
        "Journal",
        f"Файл: {'есть' if journal['present'] else 'ещё не создан'}",
        f"Блокировки: {len(journal['unresolved'])}",
        f"uncertain: {'да' if any(item['result'] == 'uncertain' for item in journal['unresolved']) else 'нет'}",
        f"abandoned: {'да' if journal['abandoned'] or facts['closure'] == 'abandoned' else 'нет'}",
        "",
        f"Итог: {status}",
        f"Причина: {reason}",
        f"Действие: {action}",
        "Проверка ничего не отправила и не изменила baseline, journal и чаты.",
    ]
    text = "\n".join(lines)
    if _SECRET.search(text):
        text = _SECRET.sub("скрыто", text)
    return text


def _anchor_line(facts: dict) -> str:
    if not facts["anchor_saved"] and not facts["anchor"]:
        return "нет"
    if facts["ordering"] == "ready":
        return f"виден ({facts['anchor']})"
    if facts["ordering"] in ("witness_ready", "idle_offscreen", "ordering_unproven"):
        return f"не виден ({facts['anchor'] or 'сохранён'})"
    if facts["anchor"]:
        return f"сохранён ({facts['anchor']}), видимость заново не читалась"
    return "нет"


def _last_operation(facts: dict) -> dict:
    journal_last = facts["journal"]["last"]
    live = facts["live_state"] or {}
    if journal_last:
        reason = journal_last["reason"] or facts["closure"] or public_text(live.get("error"))
        return {"id": journal_last["id"], "status": f"{journal_last['phase']}/{journal_last['result']}", "reason": reason}
    if live.get("operation_id") or live.get("state") not in (None, "", "idle"):
        return {"id": str(live.get("operation_id") or ""), "status": str(live.get("state") or ""), "reason": public_text(live.get("error")) or facts["closure"]}
    if facts["lane_operation"] or facts["lane_state"]:
        return {"id": facts["lane_operation"], "status": facts["lane_state"] or "нет", "reason": facts["closure"]}
    return {"id": "", "status": "нет", "reason": ""}
