"""
Parse ChatGPT transcript turns from page body text.

Current ChatGPT DOM often omits data-message-author-role / data-turn attributes.
Assistant reading already uses «Вы сказали:» / «ChatGPT сказал:» labels; user-turn
counts for confirm_chatgpt_reply must use the same approach.
"""

from __future__ import annotations

import re

_SPLIT = re.compile(
    r"\n(?=Вы сказали:|You said:|ChatGPT сказал:|ChatGPT said:)",
    re.IGNORECASE,
)
_USER_HEAD = re.compile(r"^(Вы сказали:|You said:)\s*", re.IGNORECASE)
_ASSIST_HEAD = re.compile(r"^(ChatGPT сказал:|ChatGPT said:)\s*", re.IGNORECASE)


def _strip_chrome(text: str) -> str:
    out = text.strip()
    for cut in (
        "\nПерейти к контенту",
        "\nНравится стиль",
        "\nChatGPT может допускать",
        "\nВаш ответ готов",
    ):
        out = out.split(cut)[0]
    out = re.split(r"\n(?=ChatGPT сказал:|ChatGPT said:)", out, maxsplit=1)[0]
    return out.strip()


def _strip_assist_chrome(text: str) -> str:
    out = text.strip()
    for cut in (
        "\nПерейти к контенту",
        "\nНравится стиль",
        "\nChatGPT может допускать",
        "\nВаш ответ готов",
    ):
        out = out.split(cut)[0]
    out = re.split(r"\n(?=Вы сказали:|You said:)", out, maxsplit=1)[0]
    return out.strip()


def parse_chatgpt_user_turns(body: str) -> list[str]:
    """Return user-turn payloads in order (labels stripped)."""
    if not (body or "").strip():
        return []
    parts = _SPLIT.split(body)
    users: list[str] = []
    for p in parts:
        chunk = p.strip()
        if not chunk or not _USER_HEAD.match(chunk):
            continue
        text = _strip_chrome(_USER_HEAD.sub("", chunk, count=1))
        if text:
            users.append(text)
    return users


def parse_chatgpt_assistant_turns(body: str) -> list[str]:
    """Return assistant-turn payloads in order (labels stripped)."""
    if not (body or "").strip():
        return []
    parts = _SPLIT.split(body)
    assistants: list[str] = []
    for p in parts:
        chunk = p.strip()
        if not chunk or not _ASSIST_HEAD.match(chunk):
            continue
        text = _strip_assist_chrome(_ASSIST_HEAD.sub("", chunk, count=1))
        if text:
            assistants.append(text)
    return assistants


def count_chatgpt_user_turns(body: str) -> int:
    return len(parse_chatgpt_user_turns(body))


def last_chatgpt_assistant_turn(body: str) -> str:
    """Last assistant payload only. Earlier turns are not a bootstrap seed."""
    turns = parse_chatgpt_assistant_turns(body)
    return (turns[-1] if turns else "").strip()


def last_assistant_has_marker(body: str, marker: str) -> bool:
    last = last_chatgpt_assistant_turn(body)
    return bool(last) and bool(marker) and marker in last


# CDP evaluate: same label strategy; attr selectors only as fallback.
USER_TURNS_JS = r"""
(() => {
  const body = (document.body && document.body.innerText) || '';
  const parts = body.split(/\n(?=Вы сказали:|You said:|ChatGPT сказал:|ChatGPT said:)/);
  const users = [];
  for (const p of parts) {
    const chunk = p.trim();
    if (!/^(Вы сказали:|You said:)/i.test(chunk)) continue;
    let t = chunk.replace(/^(Вы сказали:|You said:)\s*/i, '').trim();
    t = t.split(/\nПерейти к контенту/)[0]
         .split(/\nНравится стиль/)[0]
         .split(/\nChatGPT может допускать/)[0]
         .split(/\nВаш ответ готов/)[0]
         .split(/\n(?=ChatGPT сказал:|ChatGPT said:)/)[0]
         .trim();
    if (t) users.push(t);
  }
  if (users.length === 0) {
    for (const el of document.querySelectorAll(
      '[data-message-author-role="user"], [data-turn="user"]'
    )) {
      const t = (el.innerText || '').trim();
      if (t) users.push(t);
    }
  }
  return users;
})()
"""
