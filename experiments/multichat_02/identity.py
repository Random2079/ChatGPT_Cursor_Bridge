"""Conversation identity helpers for the isolated MULTICHAT.02 probe.

Mirrors the live pin parser in experiments/chrome_handoff/extension/core.js.
Does not read cookies, tokens, account pages or conversation text.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

PIN_RE = re.compile(
    r'^(?:/g/g-p-[A-Za-z0-9_-]+)?/c/'
    r'([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/?$'
)
PROJECT_RE = re.compile(r'^/g/(g-p-[A-Za-z0-9_-]+)/c/[0-9a-fA-F-]{36}/?$')
GPT_ORIGIN = 'https://chatgpt.com'


def pin_of(url: str) -> str | None:
    """Return the conversation UUID from a ChatGPT URL, or None."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme != 'https' or parsed.hostname != 'chatgpt.com':
        return None
    if parsed.username or parsed.password:
        return None
    match = PIN_RE.fullmatch(parsed.path)
    return match.group(1).lower() if match else None


def project_container_of(url: str) -> str | None:
    """Return the GPT project container id when the path is /g/g-p-.../c/UUID."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme != 'https' or parsed.hostname != 'chatgpt.com':
        return None
    match = PROJECT_RE.fullmatch(parsed.path)
    return match.group(1) if match else None


def account_from_url(_url: str) -> None:
    """Account and workspace login identity are not present in the public URL."""
    return None
