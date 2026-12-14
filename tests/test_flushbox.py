"""Flush hinged boxes (ammo-box style) and their bins."""
import pytest
from build123d import Pos, Rot

from enclosure import case as C
from enclosure import flushbox as F


def vol(x):
    return sum(s.volume for s in x.solids()) if x is not None else 0.0


@pytest.mark.parametrize("size,tier,outer", [("single", 1, (76, 165, 40)), ("double", 4, (152, 165, 70)), ("mini", 2, (76, 94, 50))])
def test_standard_sizes_match_the_modular_ammo_box(size, tier, outer):
    m = F.build(F.FlushBox(size=size, tier=tier))
    assert tuple(m["outer"]) == outer
    cw, cl, ch = m["inner"]
    assert (cw, cl) == (outer[0] - 6, 141 if outer[1] == 165 else 70)      # 70 x 141 cavity per single module
    for k in ("base", "lid"):
        assert m[k].is_valid and len(m[k].solids()) == 1
    bb = m["base"].bounding_box()
    assert bb.size.X == pytest.approx(outer[0], abs=0.01) and bb.size.Y == pytest.approx(outer[1], abs=0.01)   # nothing outside the outline
    assert len(m["tabs"]) == (2 if size == "double" else 1)


def test_the_lid_swings_open_and_the_latch_clears():
    b = F.FlushBox(size="single", tier=1)
    m = F.build(b)
    W, L, Hb = b.dims()
    yh = L - F.HINGE_OUT + F.AXIS_IN
    for a in (0, 45, 90, 135, 170):
        lid = Pos(0, yh, Hb) * Rot(-a, 0, 0) * Pos(0, -yh, -Hb) * m["lid"]
        assert vol(lid & m["base"]) < 0.01
    zp = Hb + F.LID_H - C.TAB_E
    t = m["tabs"][0]
    assert vol(t & m["base"]) < 0.05 and vol(t & m["lid"]) < 0.05               # balls just touching their sockets
    for a in (40, 70, 100):                                                      # swung open, nothing in the way
        tt = Pos(0, C.TAB_T / 2, zp) * Rot(-a, 0, 0) * Pos(0, -C.TAB_T / 2, -zp) * t
        assert vol(tt & m["base"]) < 0.01 and vol(tt & m["lid"]) < 0.01


def test_ammo_tray_fits_the_cavity_and_the_lid_shuts():
    m = F.build(F.FlushBox(size="single", tier=1, bins="ammo", caliber="9mm"))
    tray = m["bins_placed"][0]
    assert vol(tray & m["base"]) < 0.01
    assert any("holding 50 9mm" in n and "square rows" in n and "plate up" in n for n in m["notes"])   # 5 x 10, like the original
    bb = tray.bounding_box()
    assert bb.max.Z == pytest.approx(26.05, abs=0.01) and bb.min.Z == pytest.approx(3.05, abs=0.01)   # plate flush with the rim, legs on the floor
    assert not [c for c in m["checks"] if "stand" in c]
    tall = F.build(F.FlushBox(size="single", tier=1, bins="ammo", caliber="556"))
    assert any("stand" in c for c in tall["checks"])                           # 5.56 needs a taller tier


def test_fit_rounds_picks_the_smallest_box():
    assert F.fit_rounds("9mm", 50) == {"size": "single", "tier": 1, "holds": 50}
    assert F.fit_rounds("556", 100)["size"] == "double"
    big = F.fit_rounds("308", 30)
    assert big["size"] == "custom" and big["holds"] >= 30


def test_compartment_and_open_bins():
    m = F.build(F.FlushBox(size="single", tier=2, bins="cells", cells=(3, 6)))
    assert any("3 x 6 compartments" in n for n in m["notes"])
    o = F.build(F.FlushBox(size="double", tier=2, bins="open", open_grid=(4, 6), open_bins="2x2:1, 2x1:2"))
    assert any("19 open bins" in n for n in o["notes"])
    assert sum(b["count"] for b in o["bins"]) == 19
    for placed in o["bins_placed"][:3]:
        assert vol(placed & o["base"]) < 0.01


def test_custom_size_and_lid_text(tmp_path):
    b = F.FlushBox(size="custom", inside=(120, 90, 40), lid_text="TOOLS")
    m = F.write(b, tmp_path)
    assert m["outer"] == [126, 114, 57]
    assert (tmp_path / "flushbox_lid_with_text.3mf").exists() and (tmp_path / "flushbox_latch.stl").exists()


def test_api_preview(tmp_path):
    from fastapi.testclient import TestClient
    from enclosure.web import app
    c = TestClient(app)
    info = c.get("/api/flushbox").json()
    assert "9mm" in [x["key"] for x in info["calibers"]] and info["sizes"]["single"] == [76.0, 165.0]
    r = c.post("/api/flushbox", json={"box": {"size": "mini", "tier": 1, "bins": "cells", "cells": [2, 2]}, "preview": True})
    assert r.status_code == 200 and r.json()["outer"] == [76.0, 94.0, 40.0]
    assert c.post("/api/flushbox/fit", json={"caliber": "9mm", "count": 50}).json()["size"] == "single"
    assert c.post("/api/flushbox", json={"box": {"size": "huge"}, "preview": True}).status_code == 400


def test_ammo_tray_is_rings_on_a_plate_with_holes_through():
    tray, n, pat, hr, stand = F.ammo_tray(69.5, 140.5, 23.0, 10.0, 29.7, 4.0)
    assert n == 50 and pat == "square" and hr == pytest.approx(15.7, abs=0.1) and stand == pytest.approx(10.0, abs=0.1)
    bb = tray.bounding_box()
    assert bb.size.Z == pytest.approx(23.0, abs=0.01)                         # the raised ends reach the rim
    # a hole goes right through the plate under each round, so it stands on the box's floor
    from build123d import Pos as P_, Cylinder
    pts = F.ammo_layout(69.5, 140.5, 10.0)[0]
    x, y = pts[0]
    probe = P_(x, y, -1) * Cylinder(4.5, 10, align=(F.Align.CENTER, F.Align.CENTER, F.Align.MIN))   # below the neck
    assert vol(probe & tray) < 0.01


@pytest.mark.parametrize("cal,tier,ok", [("9mm", 1, True), ("45acp", 1, True), ("556", 4, True), ("556", 3, False), ("12ga", 4, False)])
def test_rounds_clear_the_lid_only_in_a_tall_enough_box(cal, tier, ok):
    name, d, ln, seat = F.CALIBERS[cal]
    hr, stand = F.ring_fit(ln, seat, F.TIERS[tier] - F.FLOOR)
    assert (stand <= F.LID_H - F.FLOOR - 0.5) == ok
    if seat is not None:
        assert F.TIERS[tier] - F.FLOOR - hr - seat >= 0.49 or not ok          # the nose clears the floor


def test_latch_sockets_stay_in_the_pocket_side_walls():
    """The catch and pivot sockets mustn't dig into the solid wall behind the latch pocket."""
    from build123d import Box, Align
    b = F.FlushBox(size="single", tier=1)
    m = F.build(b)
    W, L, Hb = b.dims()
    behind = Pos(0, F.POCKET_D + 0.3, F.FLOOR + 1) * Box(C.TAB_W - 1, F.FRONT - F.POCKET_D - 0.6, Hb - F.FLOOR - 2, align=(Align.CENTER, Align.MIN, Align.MIN))
    assert vol(behind & m["base"]) == pytest.approx(behind.volume, rel=1e-3)
    lid_behind = Pos(0, F.POCKET_D + 0.3, Hb + 1) * Box(C.TAB_W - 1, F.FRONT - F.POCKET_D - 0.6, F.LID_H - F.FLOOR - 2, align=(Align.CENTER, Align.MIN, Align.MIN))
    assert vol(lid_behind & m["lid"]) == pytest.approx(lid_behind.volume, rel=1e-3)


def test_most_rounds_packs_more_without_overlap():
    import numpy as np
    from scipy.spatial.distance import pdist
    sq = F.ammo_layout(145.5, 140.5, 10.0, "square")
    mx = F.ammo_layout(145.5, 140.5, 10.0, "max")
    assert len(mx[0]) > len(sq[0]) * 1.1
    P = np.array(mx[0])
    assert pdist(P).min() >= mx[2] + 0.8 - 1e-6
    room_x, room_y = 145.5 - 6, 140.5 - 2 * (F.END_WALL + 1)
    assert (np.abs(P[:, 0]) <= room_x / 2 - mx[2] / 2 + 1e-6).all() and (np.abs(P[:, 1]) <= room_y / 2 - mx[2] / 2 + 1e-6).all()
    assert F.fit_rounds("9mm", 108, pattern="max")["holds"] >= 108
