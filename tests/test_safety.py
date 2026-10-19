from bridge.safety import DedupStore


def test_dedup_normalizes_whitespace():
    d = DedupStore()
    assert not d.already_sent("Hello  world")
    d.remember("Hello  world")
    assert d.already_sent("hello world")
    assert d.already_sent("  Hello   world  ")
