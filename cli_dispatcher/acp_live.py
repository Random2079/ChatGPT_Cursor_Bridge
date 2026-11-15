"""One prepared text turn for the real Cursor ACP CLI.

Preparing this object does not start a process and does not spend model usage.
The owner must confirm the exact operation ID. Tool requests stay rejected.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from cli_dispatcher.acp_cursor import AcpCursorClient, AcpError, hidden_agent_acp_command, protocol_gap
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer import sha

_SOURCE = type("AcpSource", (), {"journal_identity": "acp-live|bridge"})()
_TARGET = type("AcpTarget", (), {"journal_identity": "acp-live|cursor-cli"})()
_DELIVERED_NOTE = "запрос доставлен CLI, ответ не подтверждён протоколом"


def live_prompt(operation_id: str) -> str:
    return (
        "Текстовый тест Bridge. Ничего не меняй.\n"
        f"Operation: {operation_id}\n"
        "Ответь одним предложением и повтори Operation id без изменений. "
        "Не выполняй команды, не читай и не изменяй файлы, не вызывай инструменты."
    )


def default_client_factory(directory: Path) -> AcpCursorClient:
    return AcpCursorClient(
        hidden_agent_acp_command(),
        directory / "workspace",
        session_path=directory / "session.json",
    )


class AcpLiveTest:
    def __init__(self, directory: Path, journal, client_factory=None):
        self.directory = Path(directory)
        self.path = self.directory / "state.json"
        self.journal = journal
        self.client_factory = client_factory or default_client_factory
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.client = None
        self.thread: threading.Thread | None = None
        self._closure = None
        self.data = self._load()

    def _load(self) -> dict:
        if not self.path.is_file():
            return {"version": 1, "state": "idle", "preview": None, "attempts": [], "error": ""}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data.get("version") != 1 or not isinstance(data.get("attempts"), list):
            raise ValueError("Повреждена подготовка ACP-теста. Автоматический сброс запрещён.")
        if data.get("state") == "sending":
            data.update(state="uncertain", error="Запуск прервался. Повтор запрещён.")
            self._save(data)
        return data

    def _save(self, data=None) -> None:
        if data is not None:
            self.data = data
        write_state(self.path, json.dumps(self.data, ensure_ascii=False))

    def view(self) -> dict:
        with self.lock:
            return _public_view(self.data, self._public_closure())

    def _public_closure(self):
        pending = self._closure
        if not pending or time.monotonic() > pending["expires"]:
            return None
        return {key: pending[key] for key in (
            "preview_id", "operation_id", "fingerprint", "note", "summary",
            "payload_sha256", "answer_sha256",
        )}

    def prepare(self) -> dict:
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("Текстовый ACP-тест уже выполняется")
            if self.journal.find_blocking_operation():
                raise ValueError("Journal pending/uncertain: новая подготовка запрещена")
            if any(item.get("sent") for item in self.data["attempts"]):
                raise ValueError("Один текстовый ACP-тест уже запускался. Повтор запрещён.")
            if self.data.get("state") == "prepared":
                raise ValueError("Подготовка уже есть. Подтвердите её или отмените.")
            operation_id = uuid.uuid4().hex
            text = live_prompt(operation_id)
            digest = sha(text)
            if any(item.get("sha256") == digest or item.get("operation_id") == operation_id for item in self.data["attempts"]):
                raise ValueError("Такая операция уже есть. Повтор запрещён.")
            self.data.update(state="prepared", error="", preview={
                "operation_id": operation_id,
                "text": text,
                "sha256": digest,
                "kind": "text-only",
            })
            self._save()
            return self.view()

    def start(self, operation_id: str, consent: bool) -> dict:
        with self.lock:
            preview = self.data.get("preview")
            if consent is not True or not preview or preview.get("operation_id") != operation_id:
                raise ValueError("Нужно явное разрешение именно этой текстовой операции")
            if preview.get("text") != live_prompt(operation_id) or preview.get("kind") != "text-only":
                raise ValueError("Текст операции изменён. Подготовьте её заново.")
            if self.journal.find_blocking_operation():
                raise ValueError("Journal pending/uncertain: отправка запрещена")
            if any(item.get("operation_id") == operation_id or item.get("sha256") == preview["sha256"]
                   for item in self.data["attempts"]):
                raise ValueError("Эта операция уже использована. Повтор запрещён.")
            journal_id = self.journal.begin_send(
                source=_SOURCE,
                recipient=_TARGET,
                raw_source_response=operation_id + "\n" + preview["text"],
                send_payload=preview["text"],
                operation_id=operation_id,
            )
            if journal_id != operation_id:
                self.journal.mark_unresolved(journal_id, result=_uncertain(), exception_text="operation id mismatch")
                raise ValueError("Journal не сохранил выбранный operation ID. Повтор запрещён.")
            self.journal.mark_adapter_started(operation_id)
            self.data["attempts"].append({
                "operation_id": operation_id,
                "sha256": preview["sha256"],
                "text": preview["text"],
                "sent": True,
                "matched": False,
                "answer": "",
            })
            self.data.update(state="sending", error="", preview=None)
            self._save()
            self.cancel.clear()
            self.thread = threading.Thread(target=self._run, args=(preview["text"], operation_id), name="acp-live", daemon=True)
            self.thread.start()
            return self.view()

    def stop(self, operation_id: str) -> dict:
        with self.lock:
            current = (self.data["attempts"][-1]["operation_id"] if self.data["attempts"] else None)
            if self.data.get("state") == "prepared" and self.data.get("preview", {}).get("operation_id") == operation_id:
                self.data.update(state="idle", preview=None, error="")
                self._save()
                return self.view()
            if current != operation_id or self.data.get("state") != "sending":
                raise ValueError("Нет выполняемой ACP-операции с этим ID")
            self.cancel.set()
            client = self.client
        if client is not None:
            client.cancel_session()
        return self.view()

    def _run(self, text: str, operation_id: str) -> None:
        client = None
        try:
            if self.cancel.is_set():
                raise AcpError("Остановлено до запуска")
            client = self.client_factory(self.directory)
            self.client = client
            client.start()
            if self.cancel.is_set():
                raise AcpError("Остановлено до отправки")
            client.new_session()
            if self.cancel.is_set():
                raise AcpError("Остановлено до отправки")
            result = client.prompt(text, timeout=120, should_stop=self.cancel.is_set)
            self._accept(operation_id, result)
        except Exception as exc:  # noqa: BLE001
            self._fail(operation_id, str(exc))
        finally:
            self.client = None
            if client is not None:
                client.close()

    def _accept(self, operation_id: str, result: dict) -> None:
        with self.lock:
            answer = str(result.get("text") or "")
            gap = protocol_gap(result)
            text_bound = operation_id in answer
            attempt = self.data["attempts"][-1]
            attempt.update(
                answer=answer,
                matched=False,
                stop_reason=result.get("stopReason"),
                permissions=list(result.get("permissions") or []),
                actions=list(result.get("actions") or []),
                session_id=result.get("session_id") or "",
                prompt_request_id=result.get("prompt_request_id"),
                text_bound=text_bound,
                protocol_bound=not gap,
            )
            if not gap:
                self.journal.complete_success(operation_id)
                attempt["matched"] = True
                note = "" if text_bound else "Протокол session/request подтвердил ответ. Текст не повторил operation ID."
                self.data.update(state="complete", error=note)
            else:
                self._mark_uncertain(operation_id, gap)
            self._save()

    def prepare_delivered_closure(self) -> dict:
        """Read-only preview. Does not resolve the journal or allow a retry."""
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("Текстовый ACP-тест ещё выполняется")
            if self.data.get("state") not in ("uncertain", "finalizing_delivered"):
                raise ValueError("Нет отправленной неподтверждённой ACP-операции")
            attempt = self.data["attempts"][-1] if self.data["attempts"] else None
            if not attempt or not attempt.get("sent") or attempt.get("matched"):
                raise ValueError("Завершается только отправленный и неподтверждённый ответ")
            operation_id = attempt["operation_id"]
            record, others = self._journal_row(operation_id)
            if any(others):
                raise ValueError("Есть другая незавершённая journal-попытка")
            from bridge.send_journal.store import _pid_alive
            if record.owner_pid and _pid_alive(record.owner_pid):
                raise ValueError("Операцией ещё владеет живой процесс")
            note = f"acp_delivered_unconfirmed_v1:{operation_id}:{_DELIVERED_NOTE}"
            if record.phase == "resolved":
                if record.result != "abandoned" or record.manual_note != note:
                    raise ValueError("Journal уже завершён другим действием")
            elif record.phase != "inflight" or record.result != "uncertain":
                raise ValueError("Journal не в ожидаемом uncertain")
            from bridge.send_journal.store import operation_fingerprint
            preview = {
                "preview_id": uuid.uuid4().hex,
                "operation_id": operation_id,
                "fingerprint": operation_fingerprint(record),
                "note": note,
                "summary": "Запрос был доставлен CLI. Ответ не подтверждён протоколом. Повтор этой операции запрещён.",
                "payload_sha256": attempt.get("sha256") or "",
                "answer_sha256": sha(attempt.get("answer") or ""),
                "expires": time.monotonic() + 120,
            }
            self._closure = preview
            return self._public_closure()

    def confirm_delivered_closure(self, preview_id: str, consent: bool) -> dict:
        with self.lock:
            pending = self._closure
            if consent is not True or not pending or pending["preview_id"] != preview_id or time.monotonic() > pending["expires"]:
                raise ValueError("Нужно новое отдельное подтверждение владельца")
            self._closure = None
            attempt = self.data["attempts"][-1]
            if attempt.get("operation_id") != pending["operation_id"] or attempt.get("matched") or not attempt.get("sent"):
                raise ValueError("Операция изменилась. Повтор запрещён.")
            if sha(attempt.get("answer") or "") != pending["answer_sha256"]:
                raise ValueError("Сохранённый ответ изменился. Завершение запрещено")
            record, others = self._journal_row(pending["operation_id"])
            from bridge.send_journal.store import operation_fingerprint
            if any(others) or operation_fingerprint(record) != pending["fingerprint"]:
                raise ValueError("Journal изменился после проверки. Завершение запрещено")
            self.data.update(state="finalizing_delivered", closure_outcome=None, delivery=None)
            history = self.data.setdefault("history", [])
            if not any(
                item.get("event") == "owner_abandoned_delivered_unconfirmed"
                and item.get("operation_id") == pending["operation_id"]
                for item in history
            ):
                history.append({
                    "event": "owner_abandoned_delivered_unconfirmed",
                    "operation_id": pending["operation_id"],
                    "note": pending["note"],
                    "fingerprint": pending["fingerprint"],
                })
            self._save()
            if record.phase != "resolved":
                from bridge.send_journal import ManualOutcome
                self.journal.manual_resolve(
                    pending["operation_id"], ManualOutcome.ABANDONED, pending["note"],
                    expected_fingerprint=pending["fingerprint"],
                )
            self.data.update(
                state="closed_unconfirmed",
                closure_outcome="abandoned",
                delivery="delivered_unconfirmed",
            )
            self._save()
            return self.view()

    def cancel_delivered_closure(self) -> dict:
        with self.lock:
            self._closure = None
            return self.view()

    def _journal_row(self, operation_id: str):
        from bridge.send_journal.store import OperationRecord, _is_unresolved_row
        uri = self.journal.path.resolve().as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True)
        db.row_factory = sqlite3.Row
        try:
            records = [OperationRecord.from_row(row) for row in db.execute("SELECT * FROM send_operations")]
        finally:
            db.close()
        chosen = [item for item in records if item.operation_id == operation_id]
        if len(chosen) != 1:
            raise ValueError("Связь ACP-операции с journal не доказана")
        others = [
            item.operation_id != operation_id and _is_unresolved_row(item.phase, item.result)
            for item in records
        ]
        return chosen[0], others

    def _fail(self, operation_id: str, message: str) -> None:
        with self.lock:
            if self.data.get("state") != "sending":
                return
            self._mark_uncertain(operation_id, message)
            self._save()

    def _mark_uncertain(self, operation_id: str, message: str) -> None:
        from bridge.send_journal.store import SendResult
        try:
            self.journal.mark_unresolved(operation_id, result=SendResult.UNCERTAIN, exception_text=message[:500])
        except Exception:
            message = message + " Journal не обновлён."
        self.data.update(state="uncertain", error=message[:500])


def _uncertain():
    from bridge.send_journal.store import SendResult
    return SendResult.UNCERTAIN


def _public_view(data: dict, closure=None) -> dict:
    preview = data.get("preview")
    attempt = data["attempts"][-1] if data.get("attempts") else None
    return {
        "state": data.get("state") or "idle",
        "preview": preview,
        "operation_id": (attempt or preview or {}).get("operation_id"),
        "answer": (attempt or {}).get("answer") or "",
        "matched": bool((attempt or {}).get("matched")),
        "error": data.get("error") or "",
        "resume_verified": False,
        "stop_reason": (attempt or {}).get("stop_reason"),
        "permissions": list((attempt or {}).get("permissions") or []),
        "actions": list((attempt or {}).get("actions") or []),
        "text_bound": bool((attempt or {}).get("text_bound")),
        "protocol_bound": bool((attempt or {}).get("protocol_bound")),
        "session_id": (attempt or {}).get("session_id") or "",
        "prompt_request_id": (attempt or {}).get("prompt_request_id"),
        "closure_outcome": data.get("closure_outcome"),
        "delivery": data.get("delivery"),
        "acp_closure": closure,
    }
