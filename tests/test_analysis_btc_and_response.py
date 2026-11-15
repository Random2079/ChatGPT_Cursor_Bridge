"""Exact exporter fixture, hostile inputs, scoped consent and strict response JSON."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from cli_dispatcher.gpt_analysis import AnalysisBlocked, GptAnalysisOffline, load_synthetic_snapshot
from cli_dispatcher.analysis_authorization import AnalysisAuthorization
from cli_dispatcher.analysis_response import parse_analysis_response

FIXTURE=Path(__file__).parent/'fixtures/gpt_analysis/btc_snapshot_synthetic.example.json'
PIN='00000000-0000-4000-8000-000000000001'
P=dict(operation_id='00000000-0000-4000-8000-000000000002',snapshot_id='synthetic-demo-001',sha256='a'*64)


def answer():
    return dict(operation_id=P['operation_id'],snapshot_id=P['snapshot_id'],snapshot_sha256=P['sha256'],
                synthetic=True,analysis='Synthetic research only.')


def test_exact_exporter_bytes_sidecar_finality_and_stable_id():
    raw=FIXTURE.read_bytes();before=raw
    shot=load_synthetic_snapshot(FIXTURE,FIXTURE.parent)
    assert shot['sha256']=='cd32ad48978c045bb2509d19fa5fa86fc9ab9031eeb4a06d3ca323f6d42cd5c2'
    assert shot['sha256']==hashlib.sha256(raw).hexdigest()
    assert shot['snapshot_id']=='synthetic-'+shot['sha256']
    assert shot['metadata']['frames']==[dict(timeframe='4h',verified=1,unconfirmed=1)]
    assert shot['raw'].encode('utf-8')==raw==before
    assert json.loads(shot['raw'])['frames'][0]['unconfirmed'][0]['verified'] is False


@pytest.mark.parametrize('bad',[
    'source','symbol','schema','utc','cut_bool','timeframes','duplicate_frames','step','float_time','bool_time',
    'close_time','future','ohlc','negative_volume','off_grid','unverified_bar','promoted_unconfirmed','missing_note',
    'wrong_note','duplicate_bar','cross_duplicate','gaps','bool_gap','extra_trade','extra_bar','nan','infinity','empty_frames',
])
def test_bad_btc_data_is_rejected_without_normalizing_away_errors(tmp_path,bad):
    d=json.loads(FIXTURE.read_text(encoding='utf-8'));f=d['frames'][0];b=f['bars'][0];u=f['unconfirmed'][0]
    if bad=='source':d['source']='exchange'
    if bad=='symbol':d['symbol']='ETHUSDT'
    if bad=='schema':d['schema']='btc_market_snapshot.v2'
    if bad=='utc':d['cut_time_utc']='2023-11-15T09:00:00Z'
    if bad=='cut_bool':d['cut_time_unix']=True
    if bad=='timeframes':d['timeframes']=['2h']
    if bad=='duplicate_frames':d['frames'].append(copy.deepcopy(f));d['timeframes'].append('4h')
    if bad=='step':f['step_sec']=3600
    if bad=='float_time':b['time']=float(b['time'])
    if bad=='bool_time':b['time']=True
    if bad=='close_time':b['close_time']-=1
    if bad=='future':b['time']=d['cut_time_unix'];b['close_time']=b['time']+f['step_sec']
    if bad=='ohlc':b['high']=99
    if bad=='negative_volume':b['volume']=-1
    if bad=='off_grid':b['time']+=1;b['close_time']+=1
    if bad=='unverified_bar':b['verified']=False
    if bad=='promoted_unconfirmed':u['verified']=True
    if bad=='missing_note':del u['verify_note']
    if bad=='wrong_note':u['verify_note']='final'
    if bad=='duplicate_bar':f['bars'].append(copy.deepcopy(b))
    if bad=='cross_duplicate':u.update(time=b['time'],close_time=b['close_time'])
    if bad=='gaps':f['gaps'][0]['missing']=2
    if bad=='bool_gap':f['gaps'][0]['missing']=True
    if bad=='extra_trade':d['trades']=[{'profit':99}]
    if bad=='extra_bar':b['outcome']='winner'
    if bad=='nan':b['close']=float('nan')
    if bad=='infinity':b['volume']=float('inf')
    if bad=='empty_frames':d['frames']=[];d['timeframes']=[]
    p=tmp_path/'snapshot.json';p.write_text(json.dumps(d),encoding='utf-8')
    with pytest.raises(AnalysisBlocked):load_synthetic_snapshot(p,tmp_path)


def test_unconfirmed_remains_diagnostic_not_promoted_and_bad_sidecar_rejected(tmp_path):
    d=json.loads(FIXTURE.read_text(encoding='utf-8'));u=d['frames'][0]['unconfirmed'][0]
    u['volume']=-1;u['verify_note']='negative_volume'
    p=tmp_path/'snapshot.json';p.write_text(json.dumps(d),encoding='utf-8')
    shot=load_synthetic_snapshot(p,tmp_path)
    assert shot['metadata']['frames'][0]['verified']==1
    assert shot['metadata']['frames'][0]['unconfirmed']==1
    Path(str(p)+'.sha256').write_text('0'*64,encoding='ascii')
    with pytest.raises(AnalysisBlocked,match='sidecar'):load_synthetic_snapshot(p,tmp_path)


@pytest.mark.parametrize('wrapped',[False,True,'crlf'])
def test_bare_and_one_json_fence_are_equivalent(wrapped):
    raw=json.dumps(answer())
    if wrapped:raw='```json\n'+raw+'\n```'
    if wrapped=='crlf':raw=raw.replace('\n','\r\n')
    assert parse_analysis_response(' \n'+raw+'\n ',P)==answer()


@pytest.mark.parametrize('bad',[
    'prefix','suffix','two_json','two_fences','other_fence','unlabelled','broken','duplicate',
    'wrong_op','wrong_sha','wrong_snapshot','no_analysis','empty_analysis','extra_action','list','not_synthetic','surrogate',
])
def test_ambiguous_or_damaged_response_never_becomes_a_result(bad):
    a=answer();raw=json.dumps(a)
    if bad=='prefix':raw='Here is the answer: '+raw
    if bad=='suffix':raw+=' postscript'
    if bad=='two_json':raw+='\n'+raw
    if bad=='two_fences':raw='```json\n'+raw+'\n```\n```json\n'+raw+'\n```'
    if bad=='other_fence':raw='```python\n'+raw+'\n```'
    if bad=='unlabelled':raw='```\n'+raw+'\n```'
    if bad=='broken':raw=raw[:-1]
    if bad=='duplicate':raw=raw[:-1]+', "analysis":"duplicate"}'
    if bad=='wrong_op':a['operation_id']='other';raw=json.dumps(a)
    if bad=='wrong_sha':a['snapshot_sha256']='b'*64;raw=json.dumps(a)
    if bad=='wrong_snapshot':a['snapshot_id']='synthetic-other';raw=json.dumps(a)
    if bad=='no_analysis':del a['analysis'];raw=json.dumps(a)
    if bad=='empty_analysis':a['analysis']=' ';raw=json.dumps(a)
    if bad=='extra_action':a['action']='execute';raw=json.dumps(a)
    if bad=='list':raw=json.dumps([a])
    if bad=='not_synthetic':a['synthetic']=1;raw=json.dumps(a)
    if bad=='surrogate':a['analysis']='\ud800';raw=json.dumps(a)
    with pytest.raises(AnalysisBlocked):parse_analysis_response(raw,P)


def test_btc_offline_permission_exact_preview_and_result_survive_restart(tmp_path_factory):
    root=tmp_path_factory.mktemp('br');snap=root/'inputs';snap.mkdir();p=snap/'btc.json';p.write_bytes(FIXTURE.read_bytes())
    s=GptAnalysisOffline(root/'state',snap)
    try:
        preview=s.prepare(p,PIN);full=s.previews[preview['operation_id']]
        auth=AnalysisAuthorization(full,transport='offline')
        assert auth.request_bytes==full['payload'].encode('utf-8')
        auth.require_preview(full)
        for field in ['operation_id','pin','sha256','snapshot_id','payload_sha256','path','payload','raw']:
            changed=dict(full);changed[field]=str(changed[field])+'x'
            with pytest.raises(RuntimeError):auth.require_preview(changed)
        grant=s.approve_offline(preview['operation_id'],PIN,confirm=True)
        original=s.provider.send
        def fenced(request,**kwargs):
            result=original(request,**kwargs);result.text='```json\n'+result.text+'\n```';return result
        s.provider.send=fenced
        result=s.run_offline(preview['operation_id'],grant,PIN)
        assert result['snapshot_sha256']==preview['sha256']
        assert 'unconfirmed are NOT verified' in full['payload']
        with pytest.raises(AnalysisBlocked):s.run_offline(preview['operation_id'],grant,PIN)
    finally:s.close()
    again=GptAnalysisOffline(root/'state',snap)
    try:
        assert again.get_result(preview['operation_id'])==result
        with pytest.raises(AnalysisBlocked):again.prepare(p,PIN)
        assert not again.provider.calls
    finally:again.close()


def test_transient_atomic_replace_failure_never_repeats_provider(tmp_path_factory,monkeypatch):
    root=tmp_path_factory.mktemp('fs');snap=root/'inputs';snap.mkdir();p=snap/'btc.json';p.write_bytes(FIXTURE.read_bytes())
    s=GptAnalysisOffline(root/'state',snap)
    try:
        preview=s.prepare(p,PIN);grant=s.approve_offline(preview['operation_id'],PIN,confirm=True)
        original=Path.replace;attempts=[]
        def temporarily_locked(path,target):
            if path==s.path.with_suffix('.tmp'):
                attempts.append(path)
                if len(attempts)==2:raise PermissionError('Simulated Windows file sharing')
            return original(path,target)
        monkeypatch.setattr(Path,'replace',temporarily_locked)
        result=s.run_offline(preview['operation_id'],grant,PIN)
        assert result['snapshot_sha256']==preview['sha256'] and len(s.provider.calls)==1
        assert len(attempts)==3
    finally:s.close()


def test_permanent_result_write_failure_keeps_durable_pending_no_resend(tmp_path_factory,monkeypatch):
    root=tmp_path_factory.mktemp('ff');snap=root/'inputs';snap.mkdir();p=snap/'btc.json';p.write_bytes(FIXTURE.read_bytes())
    s=GptAnalysisOffline(root/'state',snap)
    preview=s.prepare(p,PIN);grant=s.approve_offline(preview['operation_id'],PIN,confirm=True)
    original=Path.replace;writes=[]
    def blocked_finish(path,target):
        if path==s.path.with_suffix('.tmp'):
            writes.append(path)
            if len(writes)>1:raise PermissionError('Permanent denial')
        return original(path,target)
    with monkeypatch.context() as m:
        m.setattr(Path,'replace',blocked_finish)
        with pytest.raises(PermissionError):s.run_offline(preview['operation_id'],grant,PIN)
    assert len(s.provider.calls)==1
    s.close()
    again=GptAnalysisOffline(root/'state',snap)
    try:
        assert again.get_state()['journal'][PIN]['state']=='pending'
        with pytest.raises(AnalysisBlocked):again.prepare(p,PIN)
        assert not again.provider.calls
    finally:again.close()


def test_exact_analysis_txt_preserves_crlf_bytes_and_operation_id(tmp_path):
    from bridge.adapters.chatgpt_file_attach import materialize_prompt_attachment
    payload='GPT Analysis\r\n{"synthetic":true}\r\n'
    exact=materialize_prompt_attachment(payload,dest_dir=tmp_path,threshold=0,preserve_bytes=True,
                                       operation_id=P['operation_id'])
    assert exact.path.read_bytes()==payload.encode('utf-8')
    assert exact.operation_id==P['operation_id'] and P['operation_id'] in exact.instruction
    normal=materialize_prompt_attachment(payload,dest_dir=tmp_path,threshold=0)
    assert normal.path.read_bytes()==payload.replace('\r\n','\n').encode('utf-8')
    with pytest.raises(ValueError):
        materialize_prompt_attachment(payload,dest_dir=tmp_path,threshold=0,operation_id='../outside')
