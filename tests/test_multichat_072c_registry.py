"""MULTICHAT.07.2-C — isolated Native Messaging registration helpers."""
from __future__ import annotations

from pathlib import Path

import pytest

from experiments.multichat_072c.registry import (
    PRODUCTION_HOST,
    TEST_HOST,
    RegistryError,
    production_snapshot,
    read_host,
    register_test_host,
    unregister_test_host,
)


def test_register_refuses_production_host_name(tmp_path):
    manifest = tmp_path / 'native-host.json'
    manifest.write_text('{}', encoding='utf-8')
    with pytest.raises(RegistryError, match='production_host_forbidden'):
        register_test_host(manifest, host_name=PRODUCTION_HOST)


def test_register_and_unregister_leave_production_untouched(tmp_path):
    before = production_snapshot()
    assert before['host'] == PRODUCTION_HOST
    assert before['manifest']
    manifest = tmp_path / 'native-host.json'
    manifest.write_text('{"name":"%s"}' % TEST_HOST, encoding='utf-8')
    registered = None
    try:
        registered = register_test_host(manifest)
        assert registered == str(manifest.resolve())
        assert read_host(TEST_HOST) == registered
        after_register = production_snapshot()
        assert after_register == before
    finally:
        if registered:
            unregister_test_host(manifest)
    assert read_host(TEST_HOST) is None
    assert production_snapshot() == before


def test_unregister_does_not_delete_foreign_test_key(tmp_path):
    foreign = tmp_path / 'foreign.json'
    foreign.write_text('{"foreign":true}', encoding='utf-8')
    ours = tmp_path / 'ours.json'
    ours.write_text('{"ours":true}', encoding='utf-8')
    register_test_host(foreign)
    try:
        with pytest.raises(RegistryError, match='test_host_owner_mismatch'):
            unregister_test_host(ours)
        assert read_host(TEST_HOST) == str(foreign.resolve())
    finally:
        unregister_test_host(foreign)
