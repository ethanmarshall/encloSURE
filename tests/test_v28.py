"""v2.8: cut a test piece out of anything on screen."""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from enclosure import web

I = 25.4


def _cut(client, **body):
    r = client.post("/api/cut", json=body)
    if r.status_code != 200:
        return r.status_code, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    return sorted(z.namelist()), z.read("notes.txt").decode(), z.read("test_piece.stl")


def _stl_size(data: bytes):
    import struct
    n = struct.unpack("<I", data[80:84])[0]
    pts = [struct.unpack("<fff", data[84 + i * 50 + 12 + k * 12: 84 + i * 50 + 24 + k * 12]) for i in range(n) for k in range(3)]
    return [round(max(p[a] for p in pts) - min(p[a] for p in pts), 1) for a in range(3)] + [round(min(p[2] for p in pts), 2)]


def test_cut_a_piece_of_a_part_a_box_a_case_and_a_round_box():
    c = TestClient(web.app)
    names, notes, stl = _cut(c, api="part", request={"kind": "flat_plate", "params": {}}, region=[-10, -10, 0, 10, 10, 3])
    assert names == ["notes.txt", "test_piece.step", "test_piece.stl"] and "20.0 x 20.0 x 3.0 mm" in notes
    assert _stl_size(stl) == [20.0, 20.0, 3.0, 0.0]                                      # set down on the bed
    _, notes, stl = _cut(c, api="box", request={"size": [80, 60, 30]}, target="base", region=[20, 10, 0, 60, 50, 12])
    assert "cut from the base" in notes and _stl_size(stl)[2] == 12.0
    # The corner of a hinged case's lid, turned over as a lid prints.
    _, notes, stl = _cut(c, api="case", request={"case": {}}, target="lid", region=[40, 20, 0, 100, 80, 60])
    assert "cut from the lid" in notes and "turned over" in notes and _stl_size(stl)[3] == 0.0
    _, notes, _ = _cut(c, api="round", request={"round": {}}, target="base", region=[-60, -60, 0, 60, 60, 8])
    assert "8.0 mm, cut from the base" in notes
    # Just the block of holes of a sectioned case, the top of it.
    secs = [{"kind": "holes", "name": "tips", "ds": [8, 10], "depth": 15, "slot_l": 30, "slot_w": 8}, {"kind": "cells", "count": 4, "x": I, "y": I}]
    from enclosure import case
    m = case.build(case.Case(sections=secs))
    L, W = m["inner"][0], m["inner"][1]
    _, notes, stl = _cut(c, api="case", request={"case": {"sections": secs}}, target="base", region=[-L / 2, -W / 2, 10, -L / 2 + 20, W / 2, 40])
    assert _stl_size(stl)[0] == 20.0 and 15 < _stl_size(stl)[2] < 20


def test_cut_says_what_is_wrong():
    c = TestClient(web.app)
    part = {"kind": "flat_plate", "params": {}}
    for body, word in ((dict(api="part", request=part, region=[500, 500, 0, 510, 510, 3]), "nothing of the part inside"),
                       (dict(api="part", request=part, region=[0, 0, 0, 0.2, 10, 3]), "under 1 mm"),
                       (dict(api="part", request=part, region=[0, 0, 0]), "six numbers"),
                       (dict(api="outline", request={}, region=[0, 0, 0, 5, 5, 5]), "can be cut from"),
                       (dict(api="part", request=part, target="handle", region=[0, 0, 0, 5, 5, 5]), "base or the lid"),
                       (dict(api="part", request={"kind": "nope"}, region=[0, 0, 0, 5, 5, 5]), "")):
        code, text = _cut(c, **body)[:2]
        assert code >= 400 and word in text
    page = (web.STATIC / "index.html").read_text() if hasattr(web, "STATIC") else open("enclosure/static/index.html").read()
    assert 'id="cutopen"' in page and "api/cut" in page


def test_vacuum_adapters_straight_and_elbow():
    from build123d import Pos, Sphere
    from enclosure import hardware as hw
    from enclosure import more
    plain = hw.make("hose_adapter")
    assert plain["shape"].is_valid and plain["size"][2] == pytest.approx(73.225) and "vacuum adapter, straight" in plain["notes"][0]
    # A usual size sets the diameter, whatever is typed in the box.
    r = hw.make("hose_adapter", a_size="shop vac 2-1/2 in (57.2 mm)", b_size="tool port 35 mm", b_fits="over the port", end_a=10, end_b=10)
    assert r["info"]["end_a"] == 57.2 and r["info"]["end_b"] == 35.0 and "over the port" in r["notes"][0]
    for bend, turn in (("45° elbow", 45), ("90° elbow", 90)):
        e = hw.make("hose_adapter", bend=bend)
        s = e["shape"]
        assert s.is_valid and len(s.solids()) == 1 and e["size"][0] > plain["size"][0] and "supports" in e["notes"][1]
    # The 90 degree elbow is open right round the bend, and its far end points sideways.
    z2 = 30 + (29.2 - 17.7) * 1.15
    rb = max(17.7 * 1.4, 27.7)
    for at in ((0, 0, 5), (0, 0, z2), (rb - rb * 0.707, 0, z2 + rb * 0.707), (rb + 15, 0, z2 + rb)):
        hit = s & (Pos(*at) * Sphere(12))
        assert hit is None or hit.volume < 1e-3
    assert s.bounding_box().max.X > rb + 25 and s.bounding_box().max.Z == pytest.approx(z2 + rb + 17.9, abs=0.5)
    # Same-size ends, no taper, sockets: the awkward ones still come out as one sound solid.
    for kw in (dict(bend="45° elbow", taper=0, end_a=35, end_b=35, a_fits="over the port", b_fits="over the port"),
               dict(bend="45° elbow", end_a=35, end_b=35), dict(bend="90° elbow", taper=0, end_a=100, end_b=35)):
        q = hw.make("hose_adapter", **kw)["shape"]
        assert q.is_valid and len(q.solids()) == 1
    for bad in ({"bend": "u-turn"}, {"a_size": "garden hose"}, {"taper": 5}, {"end_a": 4}):
        with pytest.raises(ValueError):
            hw.make("hose_adapter", **bad)
    f = {x["name"]: x for x in hw.catalog()["kinds"]["hose_adapter"]["fields"]}
    assert f["bend"]["options"] == list(more.VAC_BENDS) and len(f["a_size"]["options"]) == len(more.VAC_SIZES)
    assert hw.catalog()["kinds"]["hose_adapter"]["label"] == "Vacuum or hose adapter"


def test_vacuum_adapter_threads_onto_the_hose():
    from build123d import Align, Cylinder, Pos, mirror, Plane
    from enclosure import hardware as hw
    T = "threads onto the hose"
    plain = hw.make("hose_adapter", b_fits="over the port", end_b=50.6, taper=0)
    left = hw.make("hose_adapter", b_fits=T)
    s = left["shape"]
    assert s.is_valid and len(s.solids()) == 1 and left["info"]["end_a"] == 50.6            # the hose's 50 mm plus a little, and it is the bigger end
    assert any("left-hand thread, 6 mm from ridge to ridge and 2.5 mm deep" in n and "anticlockwise" in n for n in left["notes"])
    assert any("Cut a test piece" in c for c in left["checks"])
    # The ridge stands 2.5 mm into the socket: a rod of the hose's valley size passes, one of its ridge size does not.
    rod = lambda d: Pos(0, 0, 2) * Cylinder(d / 2, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))   # noqa: E731
    clear = s & rod(45.4)
    assert clear is None or clear.volume < 1e-3
    assert (s & rod(50.0)).volume > 500
    # A right-hand one is its mirror image, not the same thing.
    right = hw.make("hose_adapter", b_fits=T, thread_hand="right")["shape"]
    assert right.volume == pytest.approx(s.volume, rel=1e-3)
    both = s & right
    assert both.volume < s.volume - 300
    assert (mirror(s, Plane.XZ) & right).volume == pytest.approx(s.volume, rel=2e-3)
    for kw in (dict(a_fits=T, end_b=35), dict(b_fits=T, bend="90° elbow"), dict(a_fits=T, bend="45° elbow", end_b=32, b_fits="over the port"),
               dict(b_fits=T, thread_d=38, thread_pitch=4.5, thread_depth=1.8, end_a=57.2), dict(a_fits=T, b_fits=T)):
        q = hw.make("hose_adapter", **kw)["shape"]
        assert q.is_valid and len(q.solids()) == 1, kw
    for bad in ({"b_fits": T, "thread_depth": 6}, {"b_fits": T, "thread_pitch": 1}, {"b_fits": T, "thread_hand": "up"}, {"b_fits": T, "thread_d": 5}):
        with pytest.raises(ValueError):
            hw.make("hose_adapter", **bad)
    f = {x["name"]: x for x in hw.catalog()["kinds"]["hose_adapter"]["fields"]}
    assert T in f["b_fits"]["options"] and f["thread_hand"]["options"] == ["left", "right"]
    assert plain["shape"].is_valid
