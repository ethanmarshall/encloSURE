"""v2.13: ammo boxes sized to the cartridge."""

import pytest
from build123d import Pos, Rot

from enclosure import hardware as hw
from enclosure import more

HINGED = more.AMMO_LIDS[1]


def test_cells_follow_the_cartridge():
    nine = hw.make("ammo_box")
    assert nine["info"]["rounds"] == 50 and nine["info"]["cell"] == pytest.approx(9.96 + 0.6)
    twelve = hw.make("ammo_box", cartridge="12 gauge 2.75 in", rows=5, cols=5)
    assert twelve["info"]["cell"] == pytest.approx(23.05) and twelve["info"]["outside"][2] > nine["info"]["outside"][2]
    assert nine["info"]["grams"] < 70                       # thin walls and dividers, not a solid block
    for p in (nine, twelve):
        assert all(c.is_valid and len(c.solids()) == 1 for c in p["shape"].children)


def test_every_cartridge_has_a_size_and_custom_needs_one():
    assert all(d > 4 and ln > 20 for n, (d, ln) in more.CARTRIDGES.items() if not n.startswith("custom"))
    with pytest.raises(ValueError, match="custom cartridge"):
        hw.make("ammo_box", cartridge="custom (type the size)")
    p = hw.make("ammo_box", cartridge="custom (type the size)", custom_d=10, custom_length=30, rows=1, cols=3)
    assert p["info"]["cell"] == pytest.approx(10.6)
    with pytest.raises(ValueError):
        hw.make("ammo_box", cartridge="9mm Makarov")


def test_the_hinged_lid_closes_on_the_tray_without_clashing():
    b = hw.make("ammo_box", lid=HINGED, piece="base", label=False)["shape"]
    lid = hw.make("ammo_box", lid=HINGED, piece="lid", label=False)["shape"]
    assert b.is_valid and lid.is_valid
    OY, reach = 58.4, 6.7                                    # the tray's width, and how far the knuckles stand off it
    bb, lb = b.bounding_box(), lid.bounding_box()
    b0 = Pos(-bb.size.X / 2, (reach - 0.8) / 2, 0) * b       # the tray's body back on the origin (a 0.8 ridge at the front, knuckles behind)
    l0 = Pos(-lb.size.X / 2, (2.4 - reach) / 2, 0) * lid
    shut = Pos(0, 0, 33.2) * (Rot(180, 0, 0) * l0)
    both = b0 & shut
    assert both is None or both.volume < 0.5
    assert lb.size.Y == pytest.approx(OY + reach + 2.4, abs=0.05)


@pytest.mark.parametrize("params", [{}, {"lid": HINGED}, {"lid": HINGED, "cartridge": ".308 Win / 7.62 NATO", "rows": 4, "cols": 5}])
def test_it_goes_on_a_print_plate(params, tmp_path):
    from enclosure import plate
    shape = hw.make("ammo_box", **params)["shape"]
    plate.export_3mf([("ammo_box", shape)], tmp_path / "p.3mf")          # a mesh that isn't watertight is refused here
    assert (tmp_path / "p.3mf").stat().st_size > 10000


def test_the_lids_knuckle_sits_between_the_trays():
    lid = hw.make("ammo_box", lid=HINGED, piece="lid", label=False)["shape"]
    back = lid & (Pos(57.6, -33.4 + 2, 0) * __import__("build123d").Box(200, 4.0, 60))     # a slice through the hinge side
    assert back.bounding_box().size.X < 40                                # only the middle third: no stray gusset to one side
