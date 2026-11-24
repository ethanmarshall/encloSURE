"""v2.12: a Gridfinity baseplate that carries on with part cells to fill a drawer."""

import pytest

from enclosure import hardware as hw


def test_part_cells_widen_the_plate_and_leave_the_grid_alone():
    plain = hw.make("gridfinity_baseplate", units_x=2, units_y=2)
    more = hw.make("gridfinity_baseplate", units_x=2, units_y=2, extra_x=18, extra_y=30)
    assert more["size"][:2] == [102.0, 114.0] and more["shape"].is_valid and len(more["shape"].solids()) == 1
    bb = more["shape"].bounding_box()
    assert bb.min.X == pytest.approx(-42) and bb.max.X == pytest.approx(60)      # the whole units stay put; the extra is to one side
    assert more["shape"].volume > plain["shape"].volume and "part cells" in " ".join(more["notes"])
    split = hw.make("gridfinity_baseplate", units_x=2, units_y=2, extra_x=18, extra_split=True)["shape"].bounding_box()
    assert split.min.X == pytest.approx(-51) and split.max.X == pytest.approx(51)


def test_a_sliver_is_left_solid_and_magnets_still_work():
    thin = hw.make("gridfinity_baseplate", units_x=1, units_y=1, extra_x=4)
    assert thin["shape"].is_valid and "left solid" in " ".join(thin["notes"])
    assert hw.make("gridfinity_baseplate", units_x=2, units_y=1, magnets=True, extra_x=25)["shape"].is_valid


def test_a_drawer_size_works_out_the_extra():
    p = hw.make("gridfinity_baseplate", units_x=5, units_y=4, drawer_x=230, drawer_y=180)
    assert p["size"][:2] == [229.5, 179.5]
    with pytest.raises(ValueError, match="4 fit"):
        hw.make("gridfinity_baseplate", units_x=5, units_y=2, drawer_x=200)
    assert hw.make("gridfinity_baseplate", units_x=2, units_y=2, drawer_x=230)["checks"]
    with pytest.raises(ValueError, match="under 42"):
        hw.make("gridfinity_baseplate", extra_x=42)
