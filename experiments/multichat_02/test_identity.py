"""Identity inventory checks against the live pin grammar and URL facts."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.multichat_02.identity import account_from_url, pin_of, project_container_of

PIN = '0000c003-1234-4abc-8def-0123456789ab'


def test_personal_and_project_urls_share_conversation_uuid():
    personal = f'https://chatgpt.com/c/{PIN}'
    project = f'https://chatgpt.com/g/g-p-WORKSPACE99/c/{PIN}'
    assert pin_of(personal) == PIN
    assert pin_of(project) == PIN
    assert project_container_of(personal) is None
    assert project_container_of(project) == 'g-p-WORKSPACE99'


def test_account_is_not_in_url():
    assert account_from_url(f'https://chatgpt.com/c/{PIN}') is None
    assert pin_of('https://chatgpt.com/') is None
    assert pin_of('https://chat.openai.com/c/' + PIN) is None
    assert pin_of('http://chatgpt.com/c/' + PIN) is None


def test_query_and_fragment_do_not_change_pin():
    assert pin_of(f'https://chatgpt.com/c/{PIN}?model=gpt-4o') == PIN
    assert pin_of(f'https://chatgpt.com/c/{PIN}#footer') == PIN
