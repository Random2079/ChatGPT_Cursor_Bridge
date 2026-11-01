"""Thread-safe CDP session (Runtime.evaluate / JS click only — no OS input)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import threading
import time
import urllib.request
from typing import Any

from bridge.cdp.errors import CdpProtocolError

# Opt-in: enable DEBUG on this logger for stage timings (no payloads/JS/urls).
_log = logging.getLogger("bridge.cdp.client")


def list_targets(port: int) -> list[dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
        return json.load(r)


def browser_ws_url(port: int) -> str:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5) as r:
        return json.load(r)["webSocketDebuggerUrl"]


class _AsyncCdp:
    def __init__(self, ws_url: str, *, enable_runtime: bool = True) -> None:
        self.ws_url = ws_url
        self.enable_runtime = enable_runtime
        self.ws = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._event_waiters: dict[str, list[asyncio.Future]] = {}
        self._event_buffers: dict[str, list[dict]] = {}
        self._reader: asyncio.Task | None = None

    def _dispatch_event(self, method: str, params: dict) -> None:
        buf = self._event_buffers.setdefault(method, [])
        buf.append(params)
        if len(buf) > 32:
            del buf[:-32]
        waiters = self._event_waiters.get(method) or []
        alive: list[asyncio.Future] = []
        delivered = False
        for fut in waiters:
            if fut.done():
                continue
            if not delivered:
                fut.set_result(params)
                delivered = True
                # First waiter consumes; keep any extras for later events.
                continue
            alive.append(fut)
        self._event_waiters[method] = alive

    async def wait_event(self, method: str, *, timeout: float = 10.0) -> dict:
        buf = self._event_buffers.setdefault(method, [])
        if buf:
            return buf.pop(0)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._event_waiters.setdefault(method, []).append(fut)
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError:
            waiters = self._event_waiters.get(method) or []
            self._event_waiters[method] = [w for w in waiters if w is not fut and not w.done()]
            if not fut.done():
                fut.cancel()
            raise TimeoutError(f"CDP event {method} timed out after {timeout:.2f}s") from None

    def clear_event_buffer(self, method: str | None = None) -> None:
        if method is None:
            self._event_buffers.clear()
        else:
            self._event_buffers.pop(method, None)

    async def connect(self) -> None:
        import websockets

        self.ws = await websockets.connect(self.ws_url, max_size=16 * 1024 * 1024)

        async def reader() -> None:
            assert self.ws is not None
            try:
                async for raw in self.ws:
                    msg = json.loads(raw)
                    mid = msg.get("id")
                    if mid is None and isinstance(msg.get("method"), str):
                        self._dispatch_event(msg["method"], msg.get("params") or {})
                        continue
                    fut = self._pending.get(mid) if mid is not None else None
                    if fut is not None and not fut.done():
                        _log.debug("cdp response received id=%s", mid)
                        fut.set_result(msg)
            finally:
                # Connection drop / reader exit: fail waiters so callers do not hang.
                for mid, fut in list(self._pending.items()):
                    if not fut.done():
                        fut.set_exception(ConnectionError("CDP connection closed"))
                for waiters in self._event_waiters.values():
                    for fut in waiters:
                        if not fut.done():
                            fut.set_exception(ConnectionError("CDP connection closed"))

        self._reader = asyncio.create_task(reader())
        if self.enable_runtime:
            await self.call("Runtime.enable")

    async def close(self) -> None:
        if self._reader:
            self._reader.cancel()
            try:
                await self._reader
            except (asyncio.CancelledError, Exception):
                pass
            self._reader = None
        if self.ws:
            await self.ws.close()

    async def call(
        self,
        method: str,
        params: dict | None = None,
        timeout: float = 20.0,
        *,
        await_promise: bool | None = None,
    ) -> dict:
        assert self.ws is not None
        self._id += 1
        msg_id = self._id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending[msg_id] = fut
        t0 = time.monotonic()
        _log.debug("cdp call begin method=%s id=%s", method, msg_id)
        payload = json.dumps({"id": msg_id, "method": method, "params": params or {}})
        payload_len = len(payload)
        _log.debug("cdp request encoded method=%s id=%s encode_elapsed=%.3f", method, msg_id, time.monotonic() - t0)
        try:
            _log.debug(
                "cdp send start method=%s id=%s payload_len=%s timeout=%.3f",
                method,
                msg_id,
                payload_len,
                timeout,
            )
            t_send0 = time.monotonic()
            await self.ws.send(payload)
            t_send1 = time.monotonic()
            _log.debug(
                "cdp send end method=%s id=%s send_elapsed=%.3f",
                method,
                msg_id,
                t_send1 - t_send0,
            )
            try:
                resp = await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.CancelledError:
                # Abandon late CDP replies so a cancelled call cannot complete
                # later and look like a successful phase.
                if not fut.done():
                    fut.cancel()
                _log.debug(
                    "cdp response cancelled method=%s id=%s elapsed=%.3f",
                    method, msg_id, time.monotonic() - t0,
                )
                raise
            except TimeoutError:
                # asyncio.TimeoutError == builtin TimeoutError on 3.11+.
                elapsed = time.monotonic() - t0
                if not fut.done():
                    fut.cancel()
                # wait_for already cancels the awaited Future before raising.
                # Log unconditionally, otherwise the ordinary timeout disappears.
                _log.debug(
                    "cdp response timeout method=%s id=%s elapsed=%.3f budget=%.3f",
                    method, msg_id, elapsed, timeout,
                )
                # Named diagnostic; keep TimeoutError for callers/adapters.
                raise TimeoutError(
                    f"CDP {method} response timed out after {elapsed:.2f}s"
                ) from None
            _log.debug(
                "cdp response matched method=%s id=%s elapsed=%.3f resp_keys=%s",
                method,
                msg_id,
                time.monotonic() - t0,
                len(resp) if isinstance(resp, dict) else -1,
            )
        finally:
            self._pending.pop(msg_id, None)
        if "error" in resp:
            raise CdpProtocolError(
                method,
                resp["error"] if isinstance(resp["error"], dict) else {"message": str(resp["error"])},
                await_promise=await_promise,
            )
        return resp.get("result") or {}

    async def evaluate(
        self, expression: str, await_promise: bool = True, timeout: float = 20.0
    ) -> Any:
        result = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
            timeout=timeout,
            await_promise=await_promise,
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(str(result["exceptionDetails"]))
        return (result.get("result") or {}).get("value")


class SyncCdp:
    """Own asyncio loop in a daemon thread — safe from BridgeEngine worker threads."""

    def __init__(self, ws_url: str, *, enable_runtime: bool = True) -> None:
        self.ws_url = ws_url
        self.enable_runtime = enable_runtime
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._boot_error: BaseException | None = None
        self._closed = False
        self._cdp: _AsyncCdp | None = None
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="cdp-loop")
        self._thread.start()
        if not self._ready.wait(timeout=15):
            err = self._boot_error or RuntimeError("CDP loop failed to start")
            raise RuntimeError(str(err)) from self._boot_error

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._cdp = _AsyncCdp(self.ws_url, enable_runtime=self.enable_runtime)
        self._loop.create_task(self._boot())
        self._loop.run_forever()

    async def _boot(self) -> None:
        assert self._cdp is not None
        try:
            await self._cdp.connect()
            self._ready.set()
        except BaseException as exc:  # noqa: BLE001
            self._boot_error = exc
            self._ready.set()
            self._loop.stop()

    def _submit(self, coro, timeout: float = 30.0):
        if self._closed:
            raise RuntimeError("CDP session closed")
        t0 = time.monotonic()
        _log.debug("cdp thread queue submit outer_timeout=%.3f", timeout)
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            result = fut.result(timeout=timeout)
            _log.debug(
                "cdp outer wait done elapsed=%.3f",
                time.monotonic() - t0,
            )
            return result
        except TimeoutError:
            # On 3.11+, concurrent.futures.TimeoutError is builtin TimeoutError,
            # same type as asyncio.wait_for's TimeoutError. A Future that already
            # finished with an inner response timeout must not be cancelled or
            # relabeled as the outer thread-wait timeout.
            if fut.done():
                _log.debug(
                    "cdp outer wait got completed future elapsed=%.3f",
                    time.monotonic() - t0,
                )
                if fut.cancelled():
                    raise RuntimeError("CDP call cancelled") from None
                inner = fut.exception()
                if inner is not None:
                    raise inner from None
                # A result that raced the outer deadline is not confirmed success.
                # Abandoning this wait never undoes JavaScript already executing.
            # Outer wait expired — cancel only work that is still pending.
            _log.debug(
                "cdp outer wait expired elapsed=%.3f budget=%.3f cancelling",
                time.monotonic() - t0,
                timeout,
            )
            if not fut.done():
                fut.cancel()
            raise TimeoutError(f"CDP call timed out after {timeout:.2f}s") from None
        except concurrent.futures.CancelledError as exc:
            raise RuntimeError("CDP call cancelled") from exc

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        assert self._cdp is not None
        # Inner asyncio timeout fires first; submit margin covers thread handoff.
        return self._submit(self._cdp.call(method, params, timeout=timeout), timeout=timeout + 1.0)

    def wait_event(self, method: str, *, timeout: float = 10.0) -> dict:
        """Block until a CDP event (e.g. Page.fileChooserOpened)."""
        assert self._cdp is not None
        return self._submit(self._cdp.wait_event(method, timeout=timeout), timeout=timeout + 1.0)

    def clear_event_buffer(self, method: str | None = None) -> None:
        assert self._cdp is not None
        self._cdp.clear_event_buffer(method)

    def evaluate(self, expression: str, await_promise: bool = True, timeout: float = 30.0) -> Any:
        if self._closed:
            raise RuntimeError("CDP session closed")
        assert self._cdp is not None
        # Pass the real timeout into Runtime.evaluate (previously only the
        # thread wait used it while the CDP wait stayed at 20s default).
        return self._submit(
            self._cdp.evaluate(expression, await_promise, timeout=timeout),
            timeout=timeout + 1.0,
        )

    def click_aria_label(self, label: str, timeout: float = 20.0) -> bool:
        """Click element by aria-label via CDP mouse events (no OS mouse)."""

        async def _click() -> bool:
            assert self._cdp is not None
            await self._cdp.call("DOM.enable", timeout=timeout)
            doc = await self._cdp.call("DOM.getDocument", {"depth": 1}, timeout=timeout)
            root_id = doc["root"]["nodeId"]
            # Escape quotes in label
            safe = label.replace("\\", "\\\\").replace('"', '\\"')
            q = await self._cdp.call(
                "DOM.querySelector",
                {"nodeId": root_id, "selector": f'button[aria-label="{safe}"]'},
                timeout=timeout,
            )
            node_id = q.get("nodeId") or 0
            if not node_id:
                return False
            box = await self._cdp.call("DOM.getBoxModel", {"nodeId": node_id}, timeout=timeout)
            content = (box.get("model") or {}).get("content") or []
            if len(content) < 8:
                return False
            xs = content[0::2]
            ys = content[1::2]
            x = sum(xs) / len(xs)
            y = sum(ys) / len(ys)
            for typ, btn in (("mousePressed", "left"), ("mouseReleased", "left")):
                await self._cdp.call(
                    "Input.dispatchMouseEvent",
                    {
                        "type": typ,
                        "x": x,
                        "y": y,
                        "button": btn,
                        "clickCount": 1,
                    },
                    timeout=timeout,
                )
            return True

        return bool(self._submit(_click(), timeout=timeout + 1.0))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._cdp:

            async def _shutdown() -> None:
                assert self._cdp is not None
                await self._cdp.close()

            try:
                asyncio.run_coroutine_threadsafe(_shutdown(), self._loop).result(timeout=5)
            except Exception:
                pass
            finally:
                # The concurrent Future must finish BEFORE stopping the loop;
                # otherwise its completion callback cannot run and every close waits 5s.
                self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=3)
