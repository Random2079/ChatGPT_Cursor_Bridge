"""Actual DesktopApi, artificial mode only. Project provider factory must stay unused."""
import time

import pytest

from cli_dispatcher.desktop_service import DesktopApi, DesktopService
from cli_dispatcher.live_send_auth import is_live_send_armed


@pytest.fixture
def setup(tmp_path):
    def forbidden(*args,**kwargs):
        raise AssertionError('Project/model provider must not be created')
    service=DesktopService(tmp_path/'state',[],forbidden,'',is_fixture=True)
    yield service,DesktopApi(service)
    service.close()


def test_ui_rpc_one_pair_no_project_or_model_permission(setup):
    s,api=setup
    before=is_live_send_armed()
    result=api.prepare_auto_transfer('@Cursor\nУчебное сообщение','offline:gpt','offline:cursor')
    assert result['ok'], result
    p=result['data']['preview']
    assert not api.start_auto_transfer(p['operation_id'],False,'offline:gpt','offline:cursor')['ok']
    assert api.start_auto_transfer(p['operation_id'],True,'offline:gpt','offline:cursor')['ok']
    end=time.monotonic()+5
    while time.monotonic()<end:
        state=api.get_auto_transfer_state()['data']
        if state['state']=='complete':break
        time.sleep(.03)
    assert state['state']=='complete',state
    assert state['transport']=='offline' and state['live_available'] is False
    assert 'Учебный отчёт' in state['return_text']
    assert is_live_send_armed()==before and s.task_authorization is None
    assert len(s.auto_transfer_demo.gpt.deliveries)==len(s.auto_transfer_demo.cursor.deliveries)==1
    assert not api.start_auto_transfer(p['operation_id'],True,'offline:gpt','offline:cursor')['ok']


def test_stop_and_real_pin_rejected_via_rpc(setup):
    s,api=setup
    assert not api.prepare_auto_transfer('@Cursor\nX','real-pin','offline:cursor')['ok']
    p=api.prepare_auto_transfer('@Cursor\nX','offline:gpt','offline:cursor')['data']['preview']
    api.start_auto_transfer(p['operation_id'],True,'offline:gpt','offline:cursor')
    assert not api.stop_auto_transfer('another-operation')['ok']
    assert api.stop_auto_transfer(p['operation_id'])['ok']
    time.sleep(.25)
    assert api.get_auto_transfer_state()['data']['state']=='stopped'
    assert not s.auto_transfer_demo.gpt.deliveries


def test_other_mode_busy_does_not_allow_start(setup):
    s,api=setup;s.busy=True
    try:
        assert not api.prepare_auto_transfer('@Cursor\nX','offline:gpt','offline:cursor')['ok']
    finally:s.busy=False
