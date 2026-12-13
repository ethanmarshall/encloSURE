"""Ledges for label tape in compartments."""
import pytest

from enclosure import case


def test_label_ledges_build_and_say_so():
    sec = {"kind": "cells", "name": "inserts", "count": 4, "x": 25, "y": 25, "scoop": 10}
    plain = case.build(case.Case(size=(80, 60, 30), sections=[sec]))
    m = case.build(case.Case(size=(80, 60, 30), sections=[dict(sec, tape=12)]))
    said = [n for n in m["notes"] if "label ledge" in n]
    assert said and "12 mm label tape" in said[0] and "9.2 mm into the compartment" in said[0]
    assert m["base"].volume > plain["base"].volume + 4 * 25 * 40       # four ledges of about 42 mm² section, 25 mm long
    assert m["base"].is_valid and len(m["base"].solids()) == 1


def test_label_ledges_need_room_and_a_sane_tape():
    with pytest.raises(ValueError, match="label tape 6 to 24"):
        case.plan_sections([{"kind": "cells", "name": "x", "count": 2, "x": 25, "y": 25, "tape": 3}])
    m = case.build(case.Case(size=(60, 40, 30), sections=[{"kind": "cells", "name": "bits", "count": 2, "x": 10, "y": 10, "tape": 18}]))
    assert any("too small" in c for c in m["checks"])
