"""Thread-safe CDP session (Runtime.evaluate / JS click only — no OS input)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import threading
import urllib.request
from typing import Any

from bridge.cdp.errors import CdpProtocolError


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
        self._reader: asyncio.Task | None = None

    async def connect(self) -> None:
        import websockets

        self.ws = await websockets.connect(self.ws_url, max_size=16 * 1024 * 1024)

        async def reader() -> None:
            assert self.ws is not None
            try:
                async for raw in self.ws:
                    msg = json.loads(raw)
                    mid = msg.get("id")
                    fut = self._pending.get(mid) if mid is not None else None
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
            finally:
                # Connection drop / reader exit: fail waiters so callers do not hang.
                for mid, fut in list(self._pending.items()):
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
        try:
            await self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
            try:
                resp = await asyncio.wait_for(fut, timeout=timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                # Abandon late CDP replies so a timed-out/cancelled call cannot
                # complete later and look like a successful phase.
                if not fut.done():
                    fut.cancel()
                raise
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
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            # Cancel the in-flight CDP wait so a late reply cannot finish after
            # the caller already treated the phase as timed out / uncertain.
            fut.cancel()
            raise TimeoutError(f"CDP call timed out after {timeout:.2f}s") from None
        except concurrent.futures.CancelledError as exc:
            raise RuntimeError("CDP call cancelled") from exc

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        assert self._cdp is not None
        # Inner asyncio timeout fires first; submit margin covers thread handoff.
        return self._submit(self._cdp.call(method, params, timeout=timeout), timeout=timeout + 1.0)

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
                self._loop.stop()

            try:
                asyncio.run_coroutine_threadsafe(_shutdown(), self._loop).result(timeout=5)
            except Exception:
                self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=3)
