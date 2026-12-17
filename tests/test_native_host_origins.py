"""B-IMG.5: native host accepts the ids Chrome already allows, and nothing else."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.chrome_handoff.native_host import _allowed_origins

PROD_ID = "onmcilbboaceckohhpdkmhjlhndcdjea"
TEST_ID = "ldcimgpdmdkkcdbgjhpenbedlblegieb"
FOREIGN_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _manifest(tmp_path: Path, origins: list[str]) -> Path:
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"extension_id": PROD_ID}), encoding="utf-8")
    (tmp_path / "native-host.json").write_text(
        json.dumps({"allowed_origins": origins}), encoding="utf-8")
    return cfg


def test_production_origin_always_allowed(tmp_path: Path):
    cfg = _manifest(tmp_path, [f"chrome-extension://{PROD_ID}/"])
    allowed = _allowed_origins({"extension_id": PROD_ID}, cfg)
    assert f"chrome-extension://{PROD_ID}/" in allowed


def test_test_build_origin_allowed_when_listed(tmp_path: Path):
    cfg = _manifest(tmp_path, [f"chrome-extension://{PROD_ID}/",
                               f"chrome-extension://{TEST_ID}/"])
    allowed = _allowed_origins({"extension_id": PROD_ID}, cfg)
    assert f"chrome-extension://{TEST_ID}/" in allowed


def test_unlisted_origin_rejected(tmp_path: Path):
    cfg = _manifest(tmp_path, [f"chrome-extension://{PROD_ID}/"])
    allowed = _allowed_origins({"extension_id": PROD_ID}, cfg)
    assert f"chrome-extension://{FOREIGN_ID}/" not in allowed


def test_malformed_origins_ignored(tmp_path: Path):
    cfg = _manifest(tmp_path, [
        f"chrome-extension://{PROD_ID}/",
        "https://evil.example/",
        "chrome-extension://short/",
        f"chrome-extension://{TEST_ID}",   # missing trailing slash
    ])
    allowed = _allowed_origins({"extension_id": PROD_ID}, cfg)
    assert allowed == {f"chrome-extension://{PROD_ID}/"}


def test_config_fallback_without_path(tmp_path: Path):
    allowed = _allowed_origins(
        {"extension_id": PROD_ID, "additional_extension_ids": [TEST_ID]}, None)
    assert f"chrome-extension://{TEST_ID}/" in allowed
    assert f"chrome-extension://{PROD_ID}/" in allowed


def test_bad_extra_ids_ignored(tmp_path: Path):
    allowed = _allowed_origins(
        {"extension_id": PROD_ID, "additional_extension_ids": ["nope", "../../etc", TEST_ID]}, None)
    assert f"chrome-extension://{TEST_ID}/" in allowed
