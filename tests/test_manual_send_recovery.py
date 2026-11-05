import pytest
from cli_dispatcher.desktop_service import DesktopService, DesktopApi
from cli_dispatcher.desktop_fixture import create_fixture, fixture_command

def test_review_keeps_old_digest_blocked_and_never_calls_provider(tmp_path):
    project=create_fixture(tmp_path/"projects")
    s=DesktopService(tmp_path/"state",[project],lambda _:pytest.fail("NO sends"),fixture_command(),chrome_session_id="pin")
    try:
        digest=s.sessions.chrome_begin("pin","old prompt")
        s.sessions.chrome_finish("pin",confirmed=False,detail="TXT attach timeout")
        for consent in (False,None):
            with pytest.raises(ValueError):s.finish_checked_send(digest,consent)
        with pytest.raises(ValueError):s.finish_checked_send("stale",True)
        s.busy=True
        with pytest.raises(ValueError):s.finish_checked_send(digest,True)
        s.busy=False
        assert DesktopApi(s).finish_checked_send(digest,True)["ok"]
        op=s.sessions._data["chrome_operations"]["pin"]
        assert op["state"]=="manually_checked"
        assert op["detail"]=="TXT attach timeout" and digest in op["blocked"]
        with pytest.raises(RuntimeError):s.sessions.chrome_begin("pin","old prompt")
        assert s.sessions.chrome_begin("pin","different new prompt")
        assert not s.busy and s.preview is None
    finally:s.close()
