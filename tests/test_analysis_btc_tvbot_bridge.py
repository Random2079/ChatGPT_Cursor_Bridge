"""TV_Bot → Bridge GPT Analysis prep: synthetic + controlled + local no-finality."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_analysis import AnalysisBlocked, GptAnalysisOffline, load_synthetic_snapshot
from cli_dispatcher.analysis_btc_snapshot import require_verified_for_send, validate_btc_snapshot

FIX = Path(__file__).parent / 'fixtures' / 'gpt_analysis'
SYN = FIX / 'btc_snapshot_synthetic.example.json'
CTRL = FIX / 'btc_snapshot_tvbot_controlled.example.json'
PIN = '00000000-0000-4000-8000-000000000001'
# Path to a local TV_Bot checkout, used only by optional integration tests.
# Supply it via TV_BOT_ROOT; when unset, those tests skip.
TV_ROOT = Path(os.environ['TV_BOT_ROOT']).expanduser() if os.environ.get('TV_BOT_ROOT') else None


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.desktop_r2.LEGACY_SESSIONS', tmp_path / 'unused-legacy.json')
    project = tmp_path / 'projects' / 'demo'
    project.mkdir(parents=True)
    s = DesktopService(
        tmp_path / 'state', [project],
        lambda *a, **k: (_ for _ in ()).throw(AssertionError('no factory')),
        'python check.py', sandbox_root=tmp_path, is_fixture=False,
        chrome_session_id=PIN,
        readiness_probe=lambda: dict(status='disarmed', blockers=['live_send_disarmed'], cursor_available=False),
        analysis_probe=lambda pin=PIN: dict(
            pin=pin, backend_ok=True, cdp={'cdp_ok': True}, pin_open=True,
            chat=dict(authorized=True, has_composer=True, draft_chars=0), blockers=[]),
    )
    yield s
    s.close()


def test_synthetic_bytes_match_exporter_and_offline_preview_without_grant(service, tmp_path):
    raw = SYN.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == 'cd32ad48978c045bb2509d19fa5fa86fc9ab9031eeb4a06d3ca323f6d42cd5c2'
    shot = load_synthetic_snapshot(SYN, SYN.parent)
    assert shot['snapshot_id'].startswith('synthetic-')
    assert shot['metadata']['verified_total'] == 1
    src = tmp_path / 'chosen.json'
    src.write_bytes(raw)
    Path(str(src) + '.sha256').write_text(shot['sha256'] + '\n', encoding='ascii')
    state = service.prepare_analysis(str(src), PIN)
    preview = state['preview']
    assert preview['sha256'] == shot['sha256']
    assert preview['source_file'] == str(src.resolve())
    assert state['readiness']['can_confirm'] is True
    assert state['readiness'].get('send_authorized') is not True
    assert service.analysis.provider.calls == []
    assert service.analysis_authorization is None
    imported = Path(preview['path']).read_bytes()
    assert imported == raw == src.read_bytes()


def test_byte_change_after_preview_blocks_request(service, tmp_path):
    src = tmp_path / 'chosen.json'
    src.write_bytes(SYN.read_bytes())
    op = service.prepare_analysis(str(src), PIN)['preview']['operation_id']
    # Mutate the owner-selected file after exact preview.
    src.write_bytes(src.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='изменилось'):
        service.request_analysis(op, 'req-mut', PIN, True)
    assert service.analysis.provider.calls == []
    assert service.analysis_authorization is None


def test_controlled_tvbot_fixture_loads_and_prepares(service, tmp_path):
    raw = CTRL.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == Path(str(CTRL) + '.sha256').read_text(encoding='ascii').strip()
    shot = load_synthetic_snapshot(CTRL, CTRL.parent)
    assert shot['metadata']['source'] == 'tvbot_controlled'
    assert shot['snapshot_id'] == 'tvbot-' + digest
    assert shot['metadata']['verified_total'] == 1
    src = tmp_path / 'controlled.json'
    src.write_bytes(raw)
    state = service.prepare_analysis(str(src), PIN)
    assert state['preview']['sha256'] == digest
    assert 'unconfirmed are NOT verified' in service.analysis.previews[state['preview']['operation_id']]['payload']
    assert service.analysis.provider.calls == []


def test_operation_reuse_of_same_sha_blocked(tmp_path):
    root = tmp_path / 'offline'
    snaps = root / 'inputs'
    snaps.mkdir(parents=True)
    p = snaps / 'btc.json'
    p.write_bytes(CTRL.read_bytes())
    s = GptAnalysisOffline(root / 'state', snaps)
    try:
        first = s.prepare(p, PIN)
        grant = s.approve_offline(first['operation_id'], PIN, confirm=True)
        s.run_offline(first['operation_id'], grant, PIN)
        with pytest.raises(AnalysisBlocked, match='уже использован'):
            s.prepare(p, PIN)
    finally:
        s.close()


def test_unconfirmed_only_local_export_validates_but_blocks_send(tmp_path):
    if TV_ROOT is None or not TV_ROOT.exists():
        pytest.skip('TV_Bot checkout missing (set TV_BOT_ROOT)')
    sys.path.insert(0, str(TV_ROOT))
    import btc_snapshot_export as exp
    import btc_snapshot_from_local as local

    data = tmp_path / 'data'
    data.mkdir()
    # Clock-closed candles without final/sealed — as in real BTCUSDT_240.json.
    base = 1699992000
    step = 14400
    (data / 'BTCUSDT_240.json').write_text(json.dumps({
        'symbol': 'BTCUSDT', 'interval': '240', 'candles': [
            {'time': base, 'open': 1.0, 'high': 2.0, 'low': 0.5, 'close': 1.5, 'volume': 1.0, 'turnover': 9.0},
            {'time': base + step, 'open': 1.5, 'high': 2.5, 'low': 1.0, 'close': 2.0, 'volume': 1.0},
        ]}, ensure_ascii=False), encoding='utf-8')
    cut = base + 2 * step
    out = tmp_path / 'local.json'
    result = local.export_local_btc_snapshot(cut, out, data_dir=data, timeframes=('4h',), source='tvbot_local')
    raw = out.read_bytes()
    assert result.sha256 == hashlib.sha256(raw).hexdigest()
    assert b'turnover' not in raw
    value = json.loads(raw.decode('utf-8'))
    meta = validate_btc_snapshot(value)
    assert meta['source'] == 'tvbot_local'
    assert meta['verified_total'] == 0
    shot = load_synthetic_snapshot(out, tmp_path)
    with pytest.raises(AnalysisBlocked, match='нет verified'):
        require_verified_for_send(shot['metadata'])
    snaps = tmp_path / 'inputs'
    snaps.mkdir()
    target = snaps / 'x.json'
    target.write_bytes(raw)
    s = GptAnalysisOffline(tmp_path / 'state', snaps)
    try:
        with pytest.raises(AnalysisBlocked, match='нет verified'):
            s.prepare(target, PIN)
    finally:
        s.close()


def test_real_tvbot_file_adapter_fail_closed_without_inventing_sealed():
    if TV_ROOT is None or not (TV_ROOT / 'data' / 'BTCUSDT_240.json').is_file():
        pytest.skip('local BTCUSDT_240.json missing (set TV_BOT_ROOT)')
    sys.path.insert(0, str(TV_ROOT))
    import btc_snapshot_from_local as local
    series = local.load_local_btc_series(TV_ROOT / 'data', timeframes=('4h',))
    cut = local.default_safe_cut_unix(series)
    # Build in-memory only — do not write into TV_Bot exports during unit test.
    import btc_snapshot_export as exp
    doc = exp.build_snapshot(series, cut, 'tvbot_local')
    meta = validate_btc_snapshot(doc)
    assert meta['verified_total'] == 0
    assert meta['frames'][0]['unconfirmed'] > 0
    with pytest.raises(AnalysisBlocked, match='нет verified'):
        require_verified_for_send(meta)
