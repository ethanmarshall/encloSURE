"""Magnetic dust connectors: every starting point builds, halves mate, and the form knows what to show."""
import math

import pytest
from build123d import Pos

from enclosure import dust as D
from enclosure import hardware as hw


def _vol(s):
    return sum(q.volume for q in s.solids()) if s else 0.0


@pytest.mark.parametrize("name", list(D.PRESETS))
def test_starting_points(name, tmp_path):
    import trimesh
    r = hw.write("dust_connector", tmp_path, **D.PRESETS[name])
    assert trimesh.load(r["files"]["stl"]).is_watertight
    assert r["shape"].is_valid and len(r["shape"].solids()) == 1
    assert abs(r["shape"].bounding_box().min.Z) < 1e-6


def test_halves_mate():
    hose = hw.make("dust_connector", **D.PRESETS["Hose half (threads onto the hose)"])["shape"]        # its face on z = 0
    for n in ("Belt sander", "Planer (4 in)", "Router table, shop-made hood or box"):
        t = hw.make("dust_connector", **D.PRESETS[n])["shape"]
        face = t.bounding_box().max.Z - D.SPIGOT_L - D.TIP_L
        assert _vol(Pos(0, 0, -face) * t & hose) < 1e-3, n


def test_magnets_are_sealed_at_the_pause():
    r = hw.make("dust_connector", **D.PRESETS["Belt sander"])
    pause = float(next(n for n in r["notes"] if "pause at" in n).split("pause at ")[1].split(" mm")[0])
    x, y = 0, D.MAG_R
    probe = lambda z: r["shape"].is_inside((x, y, z))       # noqa: E731
    assert not probe(pause - 0.1) and probe(pause + 0.2) and not probe(pause - 6.1) and probe(pause - 6.4)


@pytest.mark.parametrize("kw", [{"end": D.R_INSIDE, "size": 80, "size2": 20}, {"end": D.R_OVER, "size": 120, "size2": 15, "bend": "45° elbow"}, {"end": D.BARB, "size": 38},
                                {"end": D.OVER, "size": 27, "clamp": False}, {"end": D.OVER, "size": 46}, {"end": D.OVER, "size": 100, "bend": "90° elbow"},
                                {"half": D.HALVES[1], "end": D.BARB, "size": 57}, {"half": D.HALVES[1], "end": D.OVER, "size": 48},
                                {"joint_bore": 70, "size": 100}, {"mag_d": 6, "mag_t": 3}])
def test_other_shapes(kw):
    r = hw.make("dust_connector", **{"magnets": D.MAGNETS[1], **kw})
    assert r["shape"].is_valid and len(r["shape"].solids()) == 1


def test_a_port_stops_before_the_joint():
    s = hw.make("dust_connector", end=D.OVER, size=35, clamp=False)["shape"]
    assert not s.is_inside((17.4, 0, 20)) and s.is_inside((17.2, 0, 27.2))


def test_fit_test_and_bad_sizes():
    r = hw.make("dust_connector", size=61.3, fit_test=True)
    assert len(r["shape"].solids()) == 3 and r["size"][2] <= 7.01
    assert len(hw.make("dust_connector", **D.PRESETS["Hose half (threads onto the hose)"], fit_test=True)["shape"].solids()) == 3
    for bad in ({"end": "sideways"}, {"end": D.PLATE, "plate_d": 60}, {"size": 5}, {"end": D.BLANK, "fit_test": True}):
        with pytest.raises(ValueError):
            hw.make("dust_connector", **bad)


def test_the_form():
    k = hw.catalog()["kinds"]["dust_connector"]
    f = {x["name"]: x for x in k["fields"]}
    assert f["thread_d"]["when"] == {"end": [D.THREAD]} and "when" not in f["half"]
    assert set(k["presets"]) == set(D.PRESETS) and all(set(p) <= set(f) for p in k["presets"].values())
