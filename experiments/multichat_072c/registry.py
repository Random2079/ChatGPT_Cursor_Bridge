"""HKCU helpers for a separate test Native Messaging host.

The Production host name is never written. A test registration is removed only
when the current value still points at the manifest this stand created.
"""
from __future__ import annotations

import os
from pathlib import Path

PRODUCTION_HOST = 'com.bridge.experimental_handoff'
TEST_HOST = 'com.bridge.multichat_test'
CHROME_HOSTS = r'Software\Google\Chrome\NativeMessagingHosts'


class RegistryError(ValueError):
    """Safe refusal before or after a test-host registry change."""


def _key_path(host_name: str) -> str:
    return CHROME_HOSTS + '\\' + host_name


def read_host(host_name: str) -> str | None:
    if os.name != 'nt':
        raise RegistryError('registry_requires_windows')
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key_path(host_name)) as key:
            value, kind = winreg.QueryValueEx(key, '')
    except FileNotFoundError:
        return None
    if kind != winreg.REG_SZ or not isinstance(value, str) or not value:
        raise RegistryError('unsupported_registration_type')
    return value


def production_snapshot() -> dict:
    return dict(host=PRODUCTION_HOST, manifest=read_host(PRODUCTION_HOST))


def register_test_host(manifest: Path, *, host_name: str = TEST_HOST) -> str:
    if host_name == PRODUCTION_HOST or host_name != TEST_HOST:
        raise RegistryError('production_host_forbidden')
    path = str(Path(manifest).resolve())
    if not Path(path).is_file():
        raise RegistryError('test_manifest_missing')
    current = read_host(host_name)
    if current is not None:
        raise RegistryError('test_host_already_registered')
    production = production_snapshot()
    if not production['manifest']:
        raise RegistryError('production_host_missing')
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _key_path(host_name)) as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, path)
    if read_host(host_name) != path:
        raise RegistryError('test_host_readback_mismatch')
    if production_snapshot() != production:
        raise RegistryError('production_host_changed')
    return path


def unregister_test_host(manifest: Path, *, host_name: str = TEST_HOST) -> None:
    if host_name == PRODUCTION_HOST or host_name != TEST_HOST:
        raise RegistryError('production_host_forbidden')
    expected = str(Path(manifest).resolve())
    current = read_host(host_name)
    if current is None:
        return
    if current != expected:
        raise RegistryError('test_host_owner_mismatch')
    import winreg
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _key_path(host_name))
    if read_host(host_name) is not None:
        raise RegistryError('test_host_unregister_failed')
