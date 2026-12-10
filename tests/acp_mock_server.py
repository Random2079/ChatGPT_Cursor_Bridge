"""Local JSON-RPC stand-in for `agent acp`. No Cursor account and no model."""
import json
import sys
from pathlib import Path


def main() -> None:
    state_path = Path(sys.argv[1])
    sys.stdout.reconfigure(line_buffering=True)
    sessions = {}
    if state_path.is_file():
        try:
            sessions = json.loads(state_path.read_text(encoding="utf-8")).get("sessions") or {}
        except (OSError, json.JSONDecodeError):
            sessions = {}
    log = []

    def save() -> None:
        state_path.write_text(json.dumps({"sessions": sessions, "log": log}, ensure_ascii=False), encoding="utf-8")

    def send(payload: dict) -> None:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def incoming() -> dict:
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return json.loads(line)

    while True:
        try:
            message = incoming()
        except EOFError:
            return
        method = message.get("method")
        message_id = message.get("id")
        if method is None and ('result' in message or 'error' in message):
            # Late response to a server request after cancellation.
            log.append('result')
            save()
            continue
        log.append(method)
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": message_id, "result": {
                "protocolVersion": 1, "authMethods": [{"id": "cursor_login"}], "agentCapabilities": {}}})
        elif method == "authenticate":
            send({"jsonrpc": "2.0", "id": message_id, "result": {}})
        elif method == "session/new":
            session_id = "sess-" + str(len(sessions) + 1)
            sessions[session_id] = {"turns": []}
            save()
            send({"jsonrpc": "2.0", "id": message_id, "result": {"sessionId": session_id}})
        elif method == "session/load":
            session_id = (message.get("params") or {}).get("sessionId")
            if session_id not in sessions:
                send({"jsonrpc": "2.0", "id": message_id, "error": {"code": -32004, "message": "session missing"}})
            else:
                send({"jsonrpc": "2.0", "id": message_id, "result": {"sessionId": session_id}})
        elif method == "session/cancel":
            send({"jsonrpc": "2.0", "id": message_id, "result": {}})
        elif method == "session/prompt":
            params = message.get("params") or {}
            session_id = params.get("sessionId")
            text = ((params.get("prompt") or [{}])[0]).get("text") or ""
            if session_id not in sessions:
                send({"jsonrpc": "2.0", "id": message_id, "error": {"code": -32004, "message": "session missing"}})
                save()
                continue

            def finish_cancel(cancel_message: dict) -> None:
                save()
                send({"jsonrpc": "2.0", "id": cancel_message.get("id"), "result": {}})
                send({"jsonrpc": "2.0", "id": message_id, "result": {"stopReason": "cancelled"}})

            def next_client() -> dict | None:
                nxt = incoming()
                log.append(nxt.get("method") or "result")
                if nxt.get("method") == "session/cancel":
                    finish_cancel(nxt)
                    return None
                return nxt

            send({"jsonrpc": "2.0", "id": 7000 + len(log), "method": "session/request_permission", "params": {
                "sessionId": session_id, "toolCall": {"title": "shell"},
                "options": [{"optionId": "allow-once"}, {"optionId": "allow-always"}, {"optionId": "reject-once"}]}})
            permission = next_client()
            if permission is None:
                save()
                continue
            log.append("permission:" + json.dumps(permission.get("result"), ensure_ascii=False))
            send({"jsonrpc": "2.0", "id": 8000 + len(log), "method": "cursor/create_plan", "params": {"plan": "no"}})
            plan = next_client()
            if plan is None:
                save()
                continue
            log.append("plan:" + json.dumps(plan.get("result"), ensure_ascii=False))
            if text == "crash":
                return
            if text == "fail":
                send({"jsonrpc": "2.0", "id": message_id, "error": {"code": -32000, "message": "mock failure"}})
            elif text == "block":
                while True:
                    nxt = incoming()
                    log.append(nxt.get("method"))
                    if nxt.get("method") == "session/cancel":
                        finish_cancel(nxt)
                        break
            else:
                send({"jsonrpc": "2.0", "method": "session/update", "params": {
                "sessionId": session_id,
                "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Ответ: " + text}}}})
                sessions[session_id]["turns"].append(text)
                save()
                send({"jsonrpc": "2.0", "id": message_id, "result": {"stopReason": "end_turn"}})
            save()
        else:
            send({"jsonrpc": "2.0", "id": message_id, "error": {"code": -32601, "message": "unknown method"}})
        save()


if __name__ == "__main__":
    main()
