"""Bridge relay engine — markers, dedup, echo skip, max relays, pause-on-doubt."""

from __future__ import annotations

import threading
import time
from enum import Enum, auto
from typing import Callable

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain, AgentAdapter
from bridge.idle_diag import IdleWaitDiag, adapter_idle_evidence
from bridge.logging_util import BridgeLogger
from bridge.markers import parse_response
from bridge.safety import DedupStore, SafetyConfig
from bridge.send_journal import (
    JournalError,
    SendJournal,
    SendJournalBlocked,
    SendResult,
    block_message,
)


class BridgeState(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()
    STOPPED = auto()


class BridgeEngine:
    def __init__(
        self,
        source: AgentAdapter,
        target: AgentAdapter,
        *,
        safety: SafetyConfig | None = None,
        logger: BridgeLogger | None = None,
        on_state: Callable[[BridgeState], None] | None = None,
        on_fg_check: Callable[[str], None] | None = None,
        send_journal: SendJournal | None = None,
    ) -> None:
        self.source = source
        self.target = target
        self.safety = safety or SafetyConfig()
        self.logger = logger or BridgeLogger()
        self.on_state = on_state
        self.on_fg_check = on_fg_check
        self._journal = send_journal if send_journal is not None else SendJournal()
        self.dedup = DedupStore()
        self.state = BridgeState.IDLE
        self.relays = 0
        self.dupes_blocked = 0
        self.echoes_skipped = 0
        self._thread: threading.Thread | None = None
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._pause.set()
        # last outbound payload fingerprint per agent name (echo filter)
        self._last_sent_to: dict[str, str] = {}
        # last accepted reply fingerprint per agent
        self._last_seen: dict[str, str] = {}

    def _set_state(self, state: BridgeState) -> None:
        self.state = state
        if self.on_state:
            self.on_state(state)

    def start(self, *, bootstrap_from_source: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.dedup.clear()
        self.relays = 0
        self.dupes_blocked = 0
        self.echoes_skipped = 0
        self._last_sent_to.clear()
        self._last_seen.clear()
        self._stop.clear()
        self._pause.set()
        self._set_state(BridgeState.RUNNING)
        self.logger.log("SYS", "START", f"{self.source.name} → {self.target.name}")
        self._thread = threading.Thread(
            target=self._run,
            kwargs={"bootstrap_from_source": bootstrap_from_source},
            daemon=True,
        )
        self._thread.start()

    def pause(self) -> None:
        self._pause.clear()
        self._set_state(BridgeState.PAUSED)
        self.logger.log("SYS", "PAUSE", "")

    def resume(self) -> None:
        if self.state == BridgeState.PAUSED:
            if not self._journal_allows_progress():
                return
            self._pause.set()
            self._set_state(BridgeState.RUNNING)
            self.logger.log("SYS", "RESUME", "")

    def stop(self, reason: str = "manual") -> None:
        self._stop.set()
        self._pause.set()
        self._set_state(BridgeState.STOPPED)
        self.logger.log("SYS", "STOP", reason)

    def emergency_stop(self) -> None:
        self.stop(reason="emergency hotkey")

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout=timeout)

    def _wait_if_paused(self) -> bool:
        while not self._pause.is_set():
            if self._stop.is_set():
                return False
            time.sleep(0.1)
        return not self._stop.is_set()

    def _fg(self, step: str) -> None:
        if self.on_fg_check:
            try:
                self.on_fg_check(step)
            except Exception as exc:  # noqa: BLE001
                self.logger.log("SYS", "FG_ERR", str(exc))

    def _journal_allows_progress(self) -> bool:
        try:
            blocker = self._journal.find_blocking_operation()
        except JournalError as exc:
            self.logger.log("SYS", "SEND_BLOCKED", str(exc))
            self.pause()
            return False
        if blocker is not None:
            self.logger.log("SYS", "SEND_BLOCKED", block_message(blocker))
            self.pause()
            return False
        return True

    def _drafts_allow_progress(self) -> bool:
        # Real CDP adapters expose a fresh, read-only composer check. Mock adapters
        # have no browser composer. Check both sides before consuming the source.
        try:
            for agent in (self.source, self.target):
                read_draft = getattr(agent, "read_composer_draft", None)
                if callable(read_draft) and read_draft():
                    raise AdapterAmbiguity(f"{agent.name}: unsent composer text; preserved, clear or send manually")
        except Exception as exc:
            self.logger.log("SYS", "DRAFT_BLOCK", str(exc))
            self.pause()
            return False
        return True

    def _run(self, *, bootstrap_from_source: bool) -> None:
        current = self.source
        other = self.target
        first = True
        try:
            while not self._stop.is_set():
                if not self._wait_if_paused():
                    break
                if not self._journal_allows_progress():
                    continue
                if self.relays >= self.safety.max_relays:
                    self.logger.log("SYS", "LIMIT", f"max_relays={self.safety.max_relays}")
                    self.stop(reason="max relays")
                    break
                if not self._drafts_allow_progress():
                    continue

                try:
                    if first and not bootstrap_from_source:
                        current, other = other, current
                    waiting_for_new = not first
                    first = False

                    self._fg(f"before_wait:{current.name}")
                    raw = self._read_completed(
                        current,
                        require_new=waiting_for_new,
                    )
                    if self._stop.is_set():
                        break

                    parsed = parse_response(raw)
                    fp_payload = DedupStore.fingerprint(parsed.payload)
                    fp_raw = DedupStore.fingerprint(raw)

                    # Echo: assistant text is what we just sent to this agent
                    sent_fp = self._last_sent_to.get(current.name, "")
                    if sent_fp and (fp_raw == sent_fp or fp_payload == sent_fp):
                        self.echoes_skipped += 1
                        self.logger.log(current.name, "ECHO", "skip own outbound — wait")
                        time.sleep(self.safety.poll_interval_seconds)
                        continue

                    if parsed.stop:
                        self.logger.log(current.name, "STOP_MARKER", _preview(parsed.payload))
                        self._last_seen[current.name] = fp_raw
                        self.stop(reason="[[BRIDGE:STOP]]")
                        break

                    if not parsed.send:
                        self.logger.log(current.name, "NO_MARKER", "missing [[BRIDGE:SEND]] — pause")
                        self.pause()
                        continue

                    if not parsed.payload:
                        self.logger.log(current.name, "EMPTY", "payload empty after strip")
                        self.pause()
                        continue

                    if self.dedup.already_sent(parsed.payload):
                        self.dupes_blocked += 1
                        self.logger.log(current.name, "DEDUP", "same payload — pause")
                        self.pause()
                        continue

                    if other.is_generating():
                        self.logger.log(other.name, "BUSY", "wait target idle")
                        self._wait_idle(other)
                        if self._stop.is_set():
                            break

                    direction = f"{current.name}→{other.name}"
                    self.logger.log(direction, "RELAY", _preview(parsed.payload))
                    self._fg(f"before_send:{other.name}")
                    # Pause from FG/other must abort BEFORE paste (no OK after PAUSE).
                    if self._stop.is_set() or not self._pause.is_set():
                        self.logger.log("SYS", "SKIP_SEND", "paused/stopped before paste")
                        continue

                    send_op_id: str | None = None
                    try:
                        send_op_id = self._journal.begin_send(
                            source=current,
                            recipient=other,
                            raw_source_response=raw,
                            send_payload=parsed.payload,
                        )
                    except SendJournalBlocked as exc:
                        self.logger.log("SYS", "SEND_BLOCKED", str(exc))
                        self.pause()
                        continue
                    except JournalError as exc:
                        self.logger.log("SYS", "SEND_BLOCKED", str(exc))
                        self.pause()
                        continue

                    if self._stop.is_set() or not self._pause.is_set():
                        try:
                            self._journal.release_not_attempted(
                                send_op_id,
                                "paused/stopped after journal reserve, before adapter",
                            )
                        except JournalError as exc:
                            self.logger.log("SYS", "SEND_BLOCKED", str(exc))
                        self.logger.log("SYS", "SKIP_SEND", "paused/stopped before paste")
                        continue

                    try:
                        self._journal.mark_adapter_started(send_op_id)
                        if self._stop.is_set() or not self._pause.is_set():
                            self._journal.release_not_attempted(send_op_id, "cancelled before adapter entry")
                            self.logger.log("SYS", "SKIP_SEND", "paused/stopped before paste")
                            continue
                        from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter as _CgAd

                        if isinstance(other, _CgAd):
                            other.paste_and_send(
                                parsed.payload,
                                cancel=lambda: self._stop.is_set() or not self._pause.is_set(),
                            )
                        else:
                            other.paste_and_send(parsed.payload)
                        self._journal.complete_success(send_op_id)
                    except AdapterSendUncertain as exc:
                        self._journal_mark_send_unknown(send_op_id, SendResult.UNCERTAIN, exc)
                        self.logger.log("SYS", "SEND_UNCERTAIN", str(exc))
                        self.pause()
                        continue
                    except AdapterAmbiguity as exc:
                        # Enter path may have side-effected (e.g. Cursor Enter) — treat as unknown.
                        self._journal_mark_send_unknown(send_op_id, SendResult.UNCERTAIN, exc)
                        self.logger.log("SYS", "SEND_UNCERTAIN", f"ambiguity after send entered: {exc}")
                        self.pause()
                        continue
                    except JournalError as exc:
                        self.logger.log("SYS", "SEND_BLOCKED", str(exc))
                        self.pause()
                        continue
                    except Exception as exc:  # noqa: BLE001
                        self._journal_mark_send_unknown(send_op_id, SendResult.UNCERTAIN, exc)
                        self.logger.log("SYS", "SEND_UNCERTAIN", str(exc))
                        self.pause()
                        continue

                    send_op_id = None
                    self._last_sent_to[other.name] = DedupStore.fingerprint(parsed.payload)
                    self._last_seen[current.name] = fp_raw
                    self.dedup.remember(parsed.payload)
                    self.relays += 1
                    self.logger.log(direction, "OK", f"relay #{self.relays}")
                    self._fg(f"after_send:{other.name}")
                    # Direction advances only after a completed send; pause waits at loop top.
                    current, other = other, current
                    if self._stop.is_set() or not self._pause.is_set():
                        continue

                except AdapterSendUncertain as exc:
                    self.logger.log("SYS", "SEND_UNCERTAIN", str(exc))
                    self.pause()
                    continue
                except AdapterAmbiguity as exc:
                    self.logger.log("SYS", "AMBIGUITY", str(exc))
                    self.pause()
                    continue
                except Exception as exc:  # noqa: BLE001
                    self.logger.log("SYS", "ERROR", str(exc))
                    self.pause()
                    continue

        finally:
            self._journal.close()
            if self.state != BridgeState.STOPPED:
                self._set_state(BridgeState.STOPPED)

    def _wait_idle(self, agent: AgentAdapter) -> None:
        deadline = time.monotonic() + self.safety.generate_timeout_seconds
        diag = IdleWaitDiag(agent.name, self.logger, phase="wait_target")
        while time.monotonic() < deadline:
            if self._stop.is_set():
                return
            if not self._wait_if_paused():
                return
            busy = agent.is_generating()
            diag.tick(busy, adapter_idle_evidence(agent))
            if not busy:
                time.sleep(self.safety.settle_seconds)
                if not agent.is_generating():
                    return
            time.sleep(self.safety.poll_interval_seconds)
        still_busy = agent.is_generating()
        raise AdapterAmbiguity(diag.timeout_message(still_busy))

    def _read_completed(self, agent: AgentAdapter, *, require_new: bool) -> str:
        """Wait until idle + stable reply; optionally different from last seen / echo."""
        deadline = time.monotonic() + self.safety.generate_timeout_seconds
        saw_busy = False
        baseline = self._last_seen.get(agent.name, "")
        echo_fp = self._last_sent_to.get(agent.name, "")
        diag = IdleWaitDiag(agent.name, self.logger, phase="read_reply")

        while time.monotonic() < deadline:
            if self._stop.is_set():
                raise AdapterAmbiguity("stopped")
            if not self._wait_if_paused():
                raise AdapterAmbiguity("stopped while paused")

            busy = agent.is_generating()
            if busy:
                saw_busy = True
                diag.tick(True, adapter_idle_evidence(agent))
                time.sleep(self.safety.poll_interval_seconds)
                continue

            # After send we expect generation; if never busy, still settle then read
            if require_new and not saw_busy:
                # allow a short grace for streaming flag to appear
                time.sleep(self.safety.poll_interval_seconds)
                if agent.is_generating():
                    continue
                # may already be done very fast — fall through to read

            time.sleep(self.safety.settle_seconds)
            if agent.is_generating():
                continue

            raw = agent.copy_last_response()
            fp = DedupStore.fingerprint(raw)
            if require_new and baseline and fp == baseline:
                time.sleep(self.safety.poll_interval_seconds)
                continue
            if echo_fp and fp == echo_fp:
                self.echoes_skipped += 1
                time.sleep(self.safety.poll_interval_seconds)
                continue
            # also skip if raw is only the outbound payload (+ optional whitespace)
            if echo_fp and DedupStore.fingerprint(parse_response(raw).payload) == echo_fp:
                self.echoes_skipped += 1
                time.sleep(self.safety.poll_interval_seconds)
                continue
            return raw

        still_busy = agent.is_generating()
        if still_busy:
            raise AdapterAmbiguity(diag.timeout_message(still_busy))
        raise AdapterAmbiguity(f"{agent.name}: timeout waiting for completed reply")

    def _journal_mark_send_unknown(
        self,
        operation_id: str,
        result: SendResult,
        exc: BaseException,
    ) -> None:
        try:
            self._journal.mark_unresolved(
                operation_id,
                result=result,
                exception_text=str(exc),
            )
        except JournalError as journal_exc:
            self.logger.log(
                "SYS",
                "SEND_BLOCKED",
                f"journal could not record uncertain send: {journal_exc}",
            )


def _preview(text: str, n: int = 80) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= n else one[: n - 1] + "…"
