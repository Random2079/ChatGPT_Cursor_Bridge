from bridge.markers import SEND_MARKER, STOP_MARKER, parse_response


def test_send_strips_marker():
    r = parse_response(f"hello world\n{SEND_MARKER}")
    assert r.send is True
    assert r.stop is False
    assert SEND_MARKER not in r.payload
    assert r.payload == "hello world"


def test_stop_wins():
    r = parse_response(f"bye {SEND_MARKER} {STOP_MARKER}")
    assert r.stop is True
    assert r.send is False
    assert STOP_MARKER not in r.payload
    assert SEND_MARKER not in r.payload


def test_no_marker():
    r = parse_response("just text")
    assert r.send is False
    assert r.stop is False
    assert r.payload == "just text"
