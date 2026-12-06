import json
from pathlib import Path
import re

import pytest

from cli_dispatcher.auto_transfer import parse_addressed_command
from experiments.chrome_handoff.command_format import parse_command
from experiments.chrome_handoff.native_store import _command_text_ok


CASES = json.loads(
    (Path(__file__).resolve().parents[1] / 'experiments/chrome_handoff/command_cases.json')
    .read_text(encoding='utf-8')
)


@pytest.mark.parametrize('case', CASES, ids=[case['name'] for case in CASES])
def test_command_grammar(case):
    text = case['text']
    if 'error' in case:
        for parse in (parse_command, parse_addressed_command):
            with pytest.raises(ValueError, match=re.escape(case['error'])):
                parse(text)
        assert not _command_text_ok(text)
    elif 'body' in case:
        parsed = parse_addressed_command(text)
        assert parse_command(text).body == parsed.body == case['body']
        if case.get('control'):
            from cli_dispatcher.gpt_agent_commands import parse_control
            assert parsed.target is None
            assert parse_control(parsed) is not None
        elif parsed.from_bridge:
            assert parsed.target == 'Codex'
        if case['name'] == 'middle':
            assert parsed.model == 'fast'
        assert _command_text_ok(text)
    else:
        assert parse_command(text) is None
        assert parse_addressed_command(text) is None
        assert not _command_text_ok(text)
