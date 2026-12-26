"""The hinged case's latch: big where it fits, and its pull is what's left after the play in its balls."""
import pytest
from enclosure import case as C


def _said(m):
    return next(n for n in m["notes"] if "latch tab" in n and "sprung arms" in n)


def test_big_latch_where_the_tray_is_deep_enough():
    m = C.build(C.Case(size=(160, 100, 32)))
    assert "32 x 32 x 6 mm" in _said(m) and "1 mm catch" in _said(m)
    assert "25 x 26 x 6 mm" in _said(C.build(C.Case(size=(160, 100, 26))))


def test_the_pull_is_past_the_play():
    play = C.ball_play(C.PIVOT_BALL, C.SOCKET_EXTRA) + C.ball_play(C.CATCH_BALL, C.CATCH_EXTRA)
    assert 0.3 < play < 0.45        # nearly all of the 0.45 mm the small latch used to have
    assert f"{0.3 + play:.2f}" in _said(C.build(C.Case(size=(160, 100, 32), latch_size="small", latch_pull=0.3)))
    with pytest.raises(ValueError):
        C.Case(latch_pull=2).check()
