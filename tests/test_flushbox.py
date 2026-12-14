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
    assert vol(t & m["base"]) < 2.0 and vol(t & m["lid"]) < 0.05                # the catch sits snug, 0.1 mm into its socket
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
    assert F.fit_rounds("9mm", 50) == {"size": "single", "tier": 1, "layers": 1, "holds": 50}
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


def test_wide_trays_are_held_up_down_the_middle():
    """A double's tray gets posts in the gaps between the rings where they fit (no rounds lost), else a wall."""
    import numpy as np
    from scipy.spatial.distance import cdist
    pts, bore, od, pat, sup = F.ammo_layout(145.5, 140.5, 10.0, "square", center=True, posts=True)
    assert len(pts) == len(F.ammo_layout(145.5, 140.5, 10.0, "square")[0]) == 110
    assert sup != "wall" and len(sup) >= 4
    P, S = np.array(pts), np.array([(x, y) for x, y, r in sup])
    assert cdist(S, P).min() >= od / 2 + sup[0][2] + 0.3 - 1e-6           # posts clear every ring
    ys = sorted(S[:, 1])
    assert max(np.diff([-140.5 / 2] + ys + [140.5 / 2])) <= 36 + F.END_WALL
    pts, bore, od, pat, sup = F.ammo_layout(145.5, 140.5, 10.0, "max", center=True, posts=True)
    assert sup == "wall" and len(pts) >= 120
    assert np.abs(np.array(pts)[:, 0]).min() >= F.CENTER_W / 2 + 0.8 + od / 2 - 1e-6   # the rings clear the wall
    assert F.ammo_layout(69.5, 140.5, 10.0, "square", center=False, posts=True)[4] is None


def test_wide_tray_builds_with_its_support():
    tray = F.ammo_tray(145.5, 140.5, 23.0, 10.0, 29.7, 4.0, "square")[0]
    assert tray.is_valid and len(tray.solids()) == 1
    assert F.tray_support[0] and F.tray_support[0] != "wall"
    x, y, r = F.tray_support[0][0]
    from build123d import Cylinder
    probe = Pos(x, y, 23.0 / 2) * Cylinder(r * 0.8, 20)                    # the post runs plate to floor
    assert vol(probe & tray) == pytest.approx(probe.volume, rel=1e-3)
    tray = F.ammo_tray(145.5, 140.5, 23.0, 10.0, 29.7, 4.0, "max")[0]
    assert tray.is_valid and len(tray.solids()) == 1 and F.tray_support[0] == "wall"


def test_stacked_layers_grow_the_box_and_clear_each_other():
    b = F.FlushBox(size="single", tier=1, bins="ammo", caliber="9mm", layers=2)
    m = F.build(b)
    assert tuple(m["outer"]) == (76, 165, 70) and b.tier == 4                   # tier 4 is the first deep enough
    assert [(i["name"], i["count"]) for i in m["bins"]] == [("ammo_tray", 2), ("spacer_frame", 1)]
    for t in m["bins_placed"]:
        assert vol(t & m["base"]) == 0
    for a in range(len(m["bins_placed"])):
        for c_ in range(a + 1, len(m["bins_placed"])):
            assert vol(m["bins_placed"][a] & m["bins_placed"][c_]) < 1e-3
    lo, hi = (m["bins_placed"][k].bounding_box() for k in (0, 1))
    assert lo.min.Z == pytest.approx(F.FLOOR + 0.05, abs=0.01)
    assert hi.max.Z <= F.TIERS[4] + 0.06                                       # nothing above the rim
    name, d, ln, seat = F.cartridge(b)
    h0, c = F.stack_layer(ln, seat)
    stand = F.ring_fit(ln, seat, h0)[1]
    assert c >= stand + F.STACK_GAP - 1e-6                                     # the next tray clears the heads
    assert hi.min.Z - lo.max.Z == pytest.approx(c, abs=0.06)                    # standing on the spacer frame
    assert any("2 layers, 88 rounds" in n for n in m["notes"])


def test_layers_past_tier_4_and_too_shallow_custom():
    m = F.build(F.FlushBox(size="double", tier=1, bins="ammo", caliber="45acp", layers=3))
    assert m["outer"][2] > 70 and sum(1 for k in m["bins_layer"] if k == int(k)) == 3
    with pytest.raises(ValueError, match="need"):
        F.FlushBox(size="custom", inside=(146, 141, 40), bins="ammo", caliber="45acp", layers=2).dims()
    with pytest.raises(ValueError, match="layers"):
        F.FlushBox(layers=F.MAX_LAYERS + 1).dims()


def test_fit_rounds_stacks_layers():
    f = F.fit_rounds("9mm", 200, swap=False)
    assert f["layers"] >= 2 and f["holds"] >= 200 and f["size"] != "custom"
    f = F.fit_rounds("9mm", 200)
    assert f["layers"] >= 2 and f["holds"] >= 200
    f = F.fit_rounds("556", 200)
    assert f["holds"] >= 200


def test_rimmed_rounds_sit_in_cups():
    """A .22 rimfire would slide through a ring: its ring is closed at the bottom."""
    from build123d import Cylinder
    name, d, ln, seat = F.CALIBERS["22lr"]
    tray, n, pat, hr, stand = F.ammo_tray(69.5, 140.5, 23.0, d, ln, seat)
    x, y = F.ammo_layout(69.5, 140.5, d)[0][0]
    bottom = Pos(x, y, hr - 0.5) * Cylinder(d / 2 - 1.0, 0.6)
    assert vol(bottom & tray) == pytest.approx(bottom.volume, rel=1e-2)
    assert stand <= F.LID_H - F.FLOOR - 0.5 and hr + 1.5 <= 23.0 + 1e-6


def test_compartment_trays_stack():
    m = F.build(F.FlushBox(size="single", tier=4, bins="cells", layers=2))
    assert m["bins"][0]["count"] == 2 and len(m["bins_placed"]) == 2
    assert vol(m["bins_placed"][0] & m["bins_placed"][1]) == 0


def test_swappable_layers_are_all_the_same_tray():
    """Every tray alike, so the empties can go to the bottom and the full ones on top."""
    b = F.FlushBox(size="half30", bins="ammo", caliber="9mm", layers=0, pattern="max")
    m = F.build(b)
    assert b.n_layers() == 3
    assert [(i["name"], i["count"]) for i in m["bins"]] == [("ammo_tray", 3), ("spacer_frame", 2)]
    assert m["bins_layer"] == [0, 1, 2, 0.5, 1.5]
    zs = [m["bins_placed"][k].bounding_box() for k in range(3)]
    assert zs[2].min.Z - zs[1].min.Z == pytest.approx(zs[1].min.Z - zs[0].min.Z, abs=0.01)
    assert zs[2].max.Z == pytest.approx(b.dims()[2] + 0.05, abs=0.01)           # the top plate flush with the rim
    for t in m["bins_placed"]:
        assert vol(t & m["base"]) == 0
    assert any("303 rounds" in n and "any tray goes on any layer" in n for n in m["notes"])


def test_finger_holes_and_click_stops():
    import numpy as np
    from build123d import Box, Sphere
    pts, bore, od, pat = F.ammo_layout(69.5, 140.5, 10.0, "square", grips=True)
    assert len(pts) == 44
    assert all(F._clear_of(p, F.grip_rects(140.5), od / 2 + 1.0 - 1e-6) for p in pts)
    tray = F.ammo_tray(69.5, 140.5, 31.0, 10.0, 29.7, 4.0, "square", grips=True)[0]
    assert tray.is_valid and len(tray.solids()) == 1 and F.tray_grips[0]
    yc = 140.5 / 2 - F.GRIP_EDGE - F.GRIP_D / 2
    hole = Pos(0, yc, -1) * Box(F.GRIP_W - 4, F.GRIP_D - 4, 31 + 2, align=(F.Align.CENTER, F.Align.CENTER, F.Align.MIN))
    assert vol(hole & tray) == 0                                               # a clear way through for a finger
    # The click stops: a bump in each end wall by each corner, 3 mm above each layer's feet.
    b = F.FlushBox(size="single", tier=1, bins="ammo", caliber="9mm", layers=2)
    m = F.build(b)
    W, L, Hb = b.dims()
    cy = (F.FRONT + L - F.HINGE_OUT - F.BACK) / 2
    cl = m["inner"][1]
    for z in (t.bounding_box().min.Z + 3.0 for t, k in zip(m["bins_placed"], m["bins_layer"]) if k == int(k)):
        probe = Pos(69.5 / 2 - 5.5, cy + cl / 2 - 0.25, z) * Box(0.4, 0.4, 0.4)   # just inside the cavity wall
        assert vol(probe & m["base"]) == pytest.approx(probe.volume, rel=1e-3)
    assert vol(m["bins_placed"][0] & m["base"]) == 0                           # the bump sits in the feet's groove
    assert any("click stop" in n for n in m["notes"])


@pytest.mark.parametrize("size,outer", [("half30", (82.55, 260.35, 92.08 + F.LID_H)), ("m19a1", (98.4, 276.2, 163.8 + F.LID_H)),
                                        ("m2a1", (152.4, 298.5, 167.0 + F.LID_H))])
def test_ammo_can_sizes(size, outer):
    b = F.FlushBox(size=size, bins="ammo", caliber="9mm", layers=0)
    W, L, Hb = b.dims()
    assert (W, L, Hb + F.LID_H) == pytest.approx(outer)
    n = b.n_layers()
    name, d, ln, seat = F.cartridge(b)
    assert F.stack_depth(ln, seat, n) <= Hb - F.FLOOR + 1e-6 and (n == F.MAX_LAYERS or F.stack_depth(ln, seat, n + 1) > Hb - F.FLOOR)


def test_no_handles_for_now():
    b = F.FlushBox(size="half30", bins="ammo", caliber="9mm", layers=0, handles="ends")
    m = F.build(b)
    assert m["handles"] == [] and not any("handle" in n for n in m["notes"])


@pytest.mark.parametrize("bolt", ["M4", "M5", "M6"])
def test_handle_mounts_at_the_ends(bolt):
    """A long bolt across each end, no extra length, the lid still going on and opening."""
    from build123d import Box
    b = F.FlushBox(size="half30", bins="ammo", caliber="9mm", layers=0, pattern="max", mounts=bolt)
    m = F.build(b)
    W, L, Hb = b.dims()
    assert m["base"].is_valid and len(m["base"].solids()) == 1
    bb = m["base"].bounding_box()
    assert bb.max.Y - bb.min.Y == pytest.approx(L, abs=0.01) and bb.max.X - bb.min.X == pytest.approx(W, abs=0.01)
    hole, af, nt = F.BOLTS[bolt]
    add, cut, zb, (x0, x1), blen = F.end_mounts(W, L, L - F.HINGE_OUT, Hb, bolt)
    for _, yb, z in m["mounts_at"]:
        for x in (-W / 2 + 1, -(x0 + x1) / 2, 0.0, (x0 + x1) / 2, W / 2 - 1):     # the bolt's way across is clear
            assert vol(Pos(x, yb, z) * Box(0.8, hole * 0.5, hole * 0.5) & m["base"]) == 0
        nut = Pos(W / 2 - nt / 2, yb, z + af * 0.3) * Box(nt * 0.6, 1.0, 1.0)
        assert vol(nut & m["base"]) == 0                                          # the hex pocket
    lug = Pos((x0 + x1) / 2, (L - F.HINGE_OUT + L) / 2, zb - 15) * Box(x1 - x0 - 0.5, 4, 10)
    assert vol(lug & m["base"]) == 0                                              # room for the handle's lug at the back
    lug = Pos((x0 + x1) / 2, 3.0, zb - 15) * Box(x1 - x0 - 0.5, 4, 10)
    assert vol(lug & m["base"]) == 0                                              # and at the front
    yh = L - F.HINGE_OUT + F.AXIS_IN
    for a in (90, 130, 170):
        lid = Pos(0, yh, Hb) * (Rot(-a, 0, 0) * (Pos(0, -yh, -Hb) * m["lid"]))
        assert vol(lid & m["base"]) < 1e-3
    for dz in (-30.0, -60.0):                                                      # sliding the lid on, held open flat
        lid = Pos(0, yh, Hb + dz) * (Rot(-178, 0, 0) * (Pos(0, -yh, -Hb) * m["lid"]))
        assert vol(lid & m["base"]) < 20.0                                         # only the hinge balls in their grooves
    assert any("handle mounts at both ends" in n for n in m["notes"])
