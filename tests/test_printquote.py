"""PrintQuote at /quote/ and the slicing endpoint it calls."""

import struct

import pytest
from fastapi.testclient import TestClient

from enclosure import plate, quoteslice
from enclosure.web import app

client = TestClient(app)


def box_stl(sx=20.0, sy=20.0, sz=20.0, ox=-10.0, oy=-10.0) -> bytes:
    v = [(0, 0, 0), (sx, 0, 0), (sx, sy, 0), (0, sy, 0), (0, 0, sz), (sx, 0, sz), (sx, sy, sz), (0, sy, sz)]
    v = [(x + ox, y + oy, z) for x, y, z in v]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7)]
    out = bytearray(b"PrintQuote test".ljust(80, b" ") + struct.pack("<I", len(f)))
    for t in f:
        out += struct.pack("<3f", 0, 0, 0)
        for i in t:
            out += struct.pack("<3f", *v[i])
        out += b"\0\0"
    return bytes(out)


def test_info_lists_printers_and_materials():
    r = client.get("/api/slice/info")
    assert r.status_code == 200
    j = r.json()
    assert any(p["id"] == "bambu-h3c" and p["bed"] == [330, 320] for p in j["printers"])
    assert "PLA" in j["materials"]


def test_part_is_centred_on_the_bed():
    out = quoteslice.centered_stl(box_stl(), (330, 320))
    xs = [struct.unpack_from("<f", out, 84 + t * 50 + 12 + k * 12)[0] for t in range(12) for k in range(3)]
    assert min(xs) == pytest.approx(155) and max(xs) == pytest.approx(175)


def test_rejects_bad_input():
    assert client.post("/api/slice?printer=bambu-h3c", content=b"solid x\nendsolid x\n").status_code == 400
    assert client.post("/api/slice?printer=nope", content=box_stl()).status_code == 400
    assert client.post("/api/slice?bed=200x200", content=box_stl(sx=300)).status_code == 400
    assert client.post("/api/slice?printer=bambu-h3c&material=unobtainium", content=box_stl()).status_code == 400


@pytest.mark.skipif(not plate.slicer(), reason="PrusaSlicer is not installed")
def test_slices_a_cube_with_prusaslicer():
    r = client.post("/api/slice?printer=bambu-h3c&material=PLA&layer=0.2&infill=15&perimeters=2", content=box_stl())
    assert r.status_code == 200, r.text
    j = r.json()
    # A 20 mm cube is a few grams and a few minutes on a fast printer.
    assert 1 < j["grams"] < 8
    assert 0 < j["hours"] < 1
    assert j["filament_m"] > 0
    # A 40 mm cube near the bed's middle once produced an STL PrusaSlicer read as ASCII.
    big = client.post("/api/slice?printer=bambu-h3c&material=PLA", content=box_stl(40, 40, 40, -20, -20))
    assert big.status_code == 200, big.text
    more = client.post("/api/slice?printer=bambu-h3c&material=PLA&layer=0.2&infill=80&perimeters=2", content=box_stl()).json()
    assert more["grams"] > j["grams"]


def test_quote_path_redirects_to_the_app():
    r = client.get("/quote", follow_redirects=False)
    assert r.status_code in (301, 302, 307) and r.headers["location"] == "/quote/"
    assert client.get("/quote/").status_code == 200
