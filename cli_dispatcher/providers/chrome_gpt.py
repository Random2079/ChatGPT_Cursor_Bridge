"""ChatGPT via Bridge Chrome CDP — manual turns only, no send_journal.

Reuses ``bridge.adapters.cdp_chatgpt.ChatGPTCdpAdapter`` and discover helpers.
Does NOT touch Bridge SQLite journal / durable_submit. No auto-retry on
uncertain/ambiguous outcomes.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.model_info import UNKNOWN
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult

# Lazy/optional bridge imports kept inside methods where possible for offline
# unit tests that inject a fake adapter.

# Bound how long restore may wait for SPA navigation / composer after create_tab.
_RESTORE_WAIT_S = 10.0
_RESTORE_POLL_S = 0.2


def _connect_error_kind(exc: BaseException) -> str:
    """Classify connect/restore failures: ``wait`` (loading) or ``fail`` (safe stop).

    Metadata ``/c/`` is not readiness. Transitional ``about:blank`` / missing
    composer may wait; wrong conversation or login must not become "ready".
    """
    msg = str(exc)
    low = msg.lower()
    if "поле сообщения недоступно" in msg:
        return "wait"
    if "about:blank" in low:
        return "wait"
    login_marks = ("/auth", "login", "accounts.google", "signin", "auth0")
    if "conversation mismatch" in low:
        if "current=none" in low:
            if any(m in low for m in login_marks):
                return "fail"
            return "wait"
        return "fail"
    if "not on /c/ conversation" in low:
        if any(m in low for m in login_marks):
            return "fail"
        return "wait"
    # Tab metadata may still omit /c/ while the chosen target is navigating.
    if isinstance(exc, RuntimeError) and "not found among open" in low:
        return "wait"
    return "fail"


class ChromeGptProvider:
    name = "Chrome GPT"

    def __init__(
        self,
        workspace: Path | None = None,
        *,
        port: int = 9222,
        pin: str | None = None,
        reply_timeout: float = 180.0,
        poll_interval: float = 0.5,
        adapter: object | None = None,
        exact_context_operation: str | None = None,
    ) -> None:
        self.workspace = workspace or Path.home() / ".cli_chat_dispatcher" / "workspace"
        self.port = int(port)
        self.pin = (pin or "").strip() or None
        self.reply_timeout = reply_timeout
        self.poll_interval = poll_interval
        self._adapter = adapter  # injected for offline tests
        self.exact_context_operation = exact_context_operation
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.connection_info: dict = {}
        self.last_model: str | None = "chatgpt-web"  # free web UI — not a paid CLI id

    def configured_model(self) -> str | None:
        return "chatgpt-web"

    def set_pin(self, conversation_id: str | None, *, port: int | None = None) -> None:
        wanted = (conversation_id or "").strip() or None
        if wanted == self.pin and (port is None or int(port) == self.port):
            return
        self.pin = wanted
        self.connection_info = {}
        if port is not None:
            self.port = int(port)
        # Drop live adapter so next send rebinds to new pin
        with self._lock:
            old = self._adapter
            self._adapter = None
        if old is not None and hasattr(old, "close"):
            try:
                old.close()  # type: ignore[misc]
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop.set()

    def discover_conversations(self) -> dict:
        """Read ChatGPT sidebar titles/ids (RO). Does not open conversations."""
        from bridge.cdp.discover import discover_chatgpt_sidebar

        return discover_chatgpt_sidebar(self.port)

    def list_pinned_targets(self) -> list[dict]:
        """Discover /c/ chats from the ChatGPT sidebar (live). Offline tests mock this.

        Raises when the sidebar cannot be read — never returns [] to mean “read failed”.
        An empty list means the sidebar was readable but had no /c/ links.
        """
        result = self.discover_conversations()
        if not result.get("ok"):
            raise RuntimeError(
                str(result.get("error") or "Не удалось прочитать список разговоров ChatGPT.")
            )
        out = []
        for c in result.get("chats") or []:
            cid = str(c.get("conversation_id") or "").strip()
            if not cid:
                continue
            out.append(
                {
                    "target_id": c.get("target_id"),
                    "title": c.get("title") or "ChatGPT",
                    "url": c.get("url") or f"https://chatgpt.com/c/{cid}",
                    "conversation_id": cid,
                    "source": c.get("source") or "sidebar",
                }
            )
        # Preserve empty_reason for UI via attribute (tests may ignore).
        self._last_discover_meta = {
            "source": result.get("source") or "sidebar",
            "empty_reason": result.get("empty_reason"),
            "page_url": result.get("page_url"),
            "chrome_connected": bool(result.get("chrome_connected")),
        }
        return out

    def connect(self, *, pin: str | None = None, target_id: str | None = None) -> str:
        """Bind adapter to pinned /c/ conversation. Returns conversation id."""
        want = (pin or self.pin or "").strip()
        if not want:
            raise RuntimeError("Chrome GPT: set pin (/c/ conversation id) before Connect")
        from cli_dispatcher.providers.chrome_adapter import DispatcherChatGPTAdapter
        from bridge.cdp.discover import list_chatgpt_chats

        targets = list_chatgpt_chats(self.port)
        match = None
        for t in targets:
            cid = _conv_from_url(t.url)
            if cid == want and (not target_id or getattr(t, "target_id", None) == target_id):
                match = t
                break
        if match is None:
            titles = [f"{_conv_from_url(t.url)}:{t.title[:40]}" for t in targets[:8]]
            raise RuntimeError(
                f"Chrome GPT: pin {want!r} not found among open /c/ tabs on :{self.port}. "
                f"После выбора из списка разговор открывается отдельно. Seen: {titles or 'none'}"
            )
        adapter = DispatcherChatGPTAdapter(match, require_conversation=True)
        try:
            state = adapter._page_state()  # Read-only proof of pin, loaded composer and login.
            if not state.get("hasComposer"):
                raise RuntimeError("Чат открыт, но поле сообщения недоступно. Проверьте вход и загрузку страницы в Chrome.")
        except Exception:
            adapter.close()
            raise
        self.connection_info = {"id": want, "title": state.get("title") or want,
                                "streaming": bool(state.get("streaming")), "draft": bool(state.get("draft"))}
        with self._lock:
            old = self._adapter
            self._adapter = adapter
            self.pin = want
        if old is not None and hasattr(old, "close") and old is not adapter:
            try:
                old.close()  # type: ignore[misc]
            except Exception:  # noqa: BLE001
                pass
        return want

    def _open_tab_targets(self) -> list[dict]:
        """Open /c/ browser tabs only (not sidebar titles). Used after user pick."""
        from bridge.cdp.discover import list_chatgpt_chats

        out = []
        for t in list_chatgpt_chats(self.port):
            cid = _conv_from_url(t.url)
            if not cid:
                continue
            out.append(
                {
                    "target_id": t.target_id,
                    "title": t.title,
                    "url": t.url,
                    "conversation_id": cid,
                    "source": "open_tab",
                }
            )
        return out

    def _raw_target(self, target_id: str) -> dict | None:
        """Lookup one CDP target by id. Raises when CDP list itself fails."""
        from bridge.cdp.client import list_targets

        for t in list_targets(self.port):
            if t.get("id") == target_id:
                return t
        return None

    def _connect_when_ready(
        self, pin: str, *, created_target_id: str | None = None
    ) -> str:
        """Bounded read-only wait until live pin + composer are proven.

        CDP open-tab metadata URL is never treated as navigation proof. The
        optional ``created_target_id`` keeps identity of the one new tab and
        forbids opening another while waiting.
        """
        deadline = time.monotonic() + _RESTORE_WAIT_S
        last_err: BaseException | None = None
        while time.monotonic() < deadline:
            if created_target_id:
                try:
                    meta = self._raw_target(created_target_id)
                except Exception as exc:  # noqa: BLE001
                    raise RuntimeError(
                        f"Не удалось проверить выбранную вкладку: {exc}. Сообщения не отправлялись."
                    ) from exc
                else:
                    if meta is None:
                        raise RuntimeError(
                            "Созданная вкладка закрыта до проверки. Сообщения не отправлялись."
                        )
                    meta_cid = _conv_from_url(str(meta.get("url") or ""))
                    if meta_cid and meta_cid != pin:
                        raise RuntimeError(
                            f"Во вкладке открыт другой разговор ({meta_cid}). "
                            f"Нужный /c/{pin} не подключён. Сообщения не отправлялись."
                        )
                    # about:blank / non-/c/ metadata → keep waiting; do not connect yet.
                    if not meta_cid:
                        url = str(meta.get("url") or "")
                        if url not in ("", "about:blank", "https://chatgpt.com/", "https://chatgpt.com"):
                            raise RuntimeError(
                                "В выбранной вкладке не открыт разговор ChatGPT. Проверьте вход; сообщения не отправлялись."
                            )
                        last_err = RuntimeError(
                            f"Вкладка ещё загружается (metadata url={meta.get('url')!r})"
                        )
                        time.sleep(_RESTORE_POLL_S)
                        continue
            try:
                if created_target_id:
                    return self.connect(pin=pin, target_id=created_target_id)
                return self.connect(pin=pin)
            except Exception as exc:  # noqa: BLE001
                if _connect_error_kind(exc) == "fail":
                    raise
                last_err = exc
                time.sleep(_RESTORE_POLL_S)
        detail = f" Последняя причина: {last_err}" if last_err else ""
        raise RuntimeError(
            "Не удалось проверить загруженный чат за 10 секунд. "
            "Проверьте вкладку и вход в Chrome; сообщения не отправлялись."
            + detail
        )

    def restore(self, pin: str) -> str:
        """Open exactly one chosen conversation if needed; never submit a turn.

        Sidebar discovery only supplies titles/ids. This method opens the selected
        /c/ URL (fresh tab) when it is not already open, then verifies the pin via
        live page state — not via open-tab metadata alone.
        """
        from cli_dispatcher.chrome_setup import create_tab
        if not pin or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in pin):
            raise ValueError("Некорректный conversation ID")
        # Open-tab probe — must not use sidebar list (ids appear there without a tab).
        try:
            targets = self._open_tab_targets()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Не удалось проверить открытые вкладки перед открытием чата: {exc}"
            ) from exc
        if any(t.get("conversation_id") == pin for t in targets):
            # Already-open tab may still be loading (about:blank / no composer).
            return self._connect_when_ready(pin)
        created = create_tab(self.port, "https://chatgpt.com/c/" + pin)
        created_id = str((created or {}).get("id") or "").strip()
        if not created_id:
            raise RuntimeError(
                "Не удалось получить id новой вкладки. Сообщения не отправлялись."
            )
        # Create exactly once; only read/verify operations repeat while DOM loads.
        return self._connect_when_ready(pin, created_target_id=created_id)

    def ensure_adapter(self) -> object:
        with self._lock:
            if self._adapter is not None:
                return self._adapter
        if not self.pin:
            raise RuntimeError("Chrome GPT: not connected — pin a /c/ chat first")
        self.connect(pin=self.pin)
        with self._lock:
            assert self._adapter is not None
            return self._adapter

    def send(
        self,
        prompt: str,
        *,
        session_id: str | None,
        on_delta: OnDelta | None = None,
        on_status: OnStatus | None = None,
        on_event: OnEvent | None = None,
        should_stop: Callable[[], bool] | None = None,
        workspace: Path | None = None,  # noqa: ARG002
        mode: str | None = None,  # noqa: ARG002
        force: bool = False,  # noqa: ARG002
        idle_timeout: float | None = None,  # noqa: ARG002
        model: str | None = None,  # noqa: ARG002 — web UI model not set via CDP here
    ) -> TurnResult:
        self._stop.clear()
        t0 = time.monotonic()
        pin = (session_id or self.pin or "").strip() or None
        if pin and pin != self.pin:
            self.set_pin(pin)

        def stopped() -> bool:
            return self._stop.is_set() or bool(should_stop and should_stop())

        if on_event:
            on_event(CliEvent("stage", "Chrome GPT CDP", f"pin={self.pin or '—'}", provider=self.name))
            on_event(CliEvent("status", "model", self.configured_model() or UNKNOWN, provider=self.name))

        if not (prompt or "").strip():
            return TurnResult(text="", error="empty prompt", outcome="error", model=self.configured_model())

        try:
            adapter = self.ensure_adapter()
        except Exception as exc:  # noqa: BLE001
            if on_event:
                on_event(CliEvent("error", "connect failed", str(exc), provider=self.name))
            return TurnResult(
                text="",
                session_id=self.pin,
                error=str(exc),
                outcome="error",
                model=self.configured_model(),
            )

        if on_status:
            on_status("1/3 Проверяем закреплённый чат и отправляем один раз")

        from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
        from bridge.adapters.chatgpt_file_attach import materialize_prompt_attachment

        composer_text = prompt
        attachment = None
        try:
            packed = (materialize_prompt_attachment(prompt, threshold=0, preserve_bytes=True,
                       operation_id=self.exact_context_operation) if self.exact_context_operation else
                      materialize_prompt_attachment(prompt))
            if packed is not None:
                attachment = packed.path
                composer_text = packed.instruction
                if on_event:
                    on_event(
                        CliEvent(
                            "stage",
                            "Chrome GPT TXT attach",
                            f"full={packed.full_chars} instruction={len(composer_text)} file={packed.path.name}",
                            provider=self.name,
                        )
                    )
        except Exception as exc:  # noqa: BLE001
            return TurnResult(
                text="",
                session_id=self.pin,
                error=f"TXT attach prepare failed: {exc}",
                outcome="error",
                model=self.configured_model(),
            )

        try:
            # Direct adapter call — NEVER durable_submit / send_journal.
            # The adapter still refuses unless the host bound this payload.
            if composer_text != prompt:
                from bridge.host_send_gate import retarget_granted_submit
                retarget_granted_submit(composer_text)
            adapter.paste_and_send(  # type: ignore[attr-defined]
                composer_text,
                cancel=stopped,
                attachment=attachment,
            )
        except AdapterSendUncertain as exc:
            msg = ("Не удалось подтвердить отправку. Сообщение могло появиться в браузере. "
                   "Не отправляйте его повторно. Техническая причина: " + str(exc))
            if on_event:
                on_event(CliEvent("error", "uncertain", msg, provider=self.name))
            return TurnResult(
                text="",
                session_id=self.pin,
                error=msg,
                outcome="uncertain",
                model=self.configured_model(),
            )
        except AdapterAmbiguity as exc:
            msg = str(exc)
            if on_event:
                on_event(CliEvent("error", "ambiguity", msg, provider=self.name))
            return TurnResult(
                text="",
                session_id=self.pin,
                error=msg,
                outcome="error",
                model=self.configured_model(),
            )
        except Exception as exc:  # noqa: BLE001
            if stopped():
                return TurnResult(
                    text="",
                    session_id=self.pin,
                    error="Stopped by user",
                    stopped=True,
                    outcome="stopped",
                    model=self.configured_model(),
                )
            if on_event:
                on_event(CliEvent("error", "send failed", str(exc), provider=self.name))
            return TurnResult(
                text="",
                session_id=self.pin,
                error=str(exc),
                outcome="error",
                model=self.configured_model(),
            )

        if on_status:
            on_status("2/3 Отправка завершена; ждём подтверждённый ответ ChatGPT")

        deadline = time.monotonic() + self.reply_timeout
        text = ""
        while time.monotonic() < deadline:
            if stopped():
                return TurnResult(
                    text="",
                    session_id=self.pin,
                    error="Stopped while waiting for reply",
                    stopped=True,
                    outcome="stopped",
                    model=self.configured_model(),
                )
            try:
                busy = bool(adapter.is_generating())  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                if on_event:
                    on_event(CliEvent("error", "poll failed", str(exc), provider=self.name))
                return TurnResult(
                    text="",
                    session_id=self.pin,
                    error=str(exc),
                    outcome="disconnect",
                    model=self.configured_model(),
                )
            if busy:
                time.sleep(self.poll_interval)
                continue
            try:
                text = str(adapter.copy_last_response() or "")
            except AdapterAmbiguity as exc:
                msg = str(exc)
                transient = (
                    "ChatGPT still generating", "ChatGPT streaming during read",
                    "ChatGPT streaming during correlated read", "ChatGPT: correlated reply unstable",
                    "ChatGPT: refuse uncorrelated assistant turn — no reply paired to outbound",
                )
                if any(msg.startswith(prefix) for prefix in transient):
                    time.sleep(self.poll_interval)
                    continue
                return TurnResult(text="", session_id=self.pin, error=msg,
                                  outcome="uncertain", model=self.configured_model())
            except Exception as exc:
                return TurnResult(text="", session_id=self.pin, error=str(exc),
                                  outcome="disconnect", model=self.configured_model())
            break
        else:
            err = f"Chrome GPT reply timeout after {self.reply_timeout:.0f}s (no auto-retry)"
            if on_event:
                on_event(CliEvent("error", "stalled", err, provider=self.name))
            return TurnResult(
                text="",
                session_id=self.pin,
                error=err,
                outcome="stalled",
                model=self.configured_model(),
            )

        if on_delta and text:
            on_delta(text)
        elapsed = time.monotonic() - t0
        if on_status:
            on_status("3/3 Ответ получен и проверен")
        if on_event:
            on_event(
                CliEvent(
                    "result",
                    "turn done",
                    f"{elapsed:.1f}s · chars={len(text)}",
                    provider=self.name,
                )
            )
        return TurnResult(
            text=text,
            session_id=self.pin,
            outcome="ok" if text.strip() else "uncertain",
            error=None if text.strip() else "Empty reply from ChatGPT (no auto-retry)",
            model=self.configured_model(),
        )


def _conv_from_url(url: str) -> str | None:
    from bridge.adapters.chatgpt_guard import extract_conversation_id

    return extract_conversation_id(url or "")


def chrome_chat_kind(title: str) -> str:
    """Rough tag from tab title — helps separate Bridge-test vs old personal /c/."""
    import re

    t = (title or "").lower()
    if any(x in t for x in ("bridge", "dispatcher", "cli chat", "[[bridge")):
        return "bridge"
    # Word-ish tokens only — avoid "ping" matching inside "Shopping"
    if re.search(r"(?i)(^|[^a-z0-9])(test|smoke|пин|pin-test|ping)([^a-z0-9]|$)", title or ""):
        return "test"
    return "other"


def format_chrome_chat_label(chat: dict, *, index: int = 1) -> str:
    """Human line with symbols so two /c/ tabs are easy to tell apart."""
    cid = str(chat.get("conversation_id") or "").strip()
    title = str(chat.get("title") or "ChatGPT").strip() or "ChatGPT"
    kind = chrome_chat_kind(title)
    mark = {"bridge": "★", "test": "●", "other": "○"}.get(kind, "○")
    short = cid[:10] + ("…" if len(cid) > 10 else "")
    return f"{mark} [{index}] {title[:48]}  ·  id={short}  ·  {kind}"


def resolve_chrome_pin(
    chats: list[dict],
    *,
    preferred: str | None = None,
) -> tuple[str | None, str]:
    """Pick a /c/ id without grabbing personal chats.

    Returns (conversation_id | None, reason) where reason is:
    preferred | tagged | need_pick | empty

    Never auto-picks ○ personal/other titles. Auto only when exactly one ★/●
    (bridge|test) tab exists, or when ``preferred`` pin matches.
    """
    want = (preferred or "").strip() or None
    usable = [
        c
        for c in chats
        if str(c.get("conversation_id") or "").strip()
    ]
    ids = [str(c.get("conversation_id")).strip() for c in usable]
    if not ids:
        return None, "empty"
    if want and want in ids:
        return want, "preferred"
    tagged = [
        c
        for c in usable
        if chrome_chat_kind(str(c.get("title") or "")) in ("bridge", "test")
    ]
    if len(tagged) == 1:
        return str(tagged[0]["conversation_id"]).strip(), "tagged"
    # 0 or 2+ tagged, or only personal ○ tabs → user must pick explicitly
    return None, "need_pick"
