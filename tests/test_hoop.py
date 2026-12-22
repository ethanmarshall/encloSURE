"""Embroidery hoop discs: sizes for each kind, the design, a drawing's circle, copies and the downloads."""

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image, ImageDraw

from enclosure import hoop


def _drawing(circles=((60, 60, 460, 460), (520, 40, 820, 340))) -> bytes:
    """Dark rings with a mark inside each, like a hand-drawn template with two hoops on one page."""
    im = Image.new("L", (900, 520), 255)
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in circles:
        d.ellipse((x0, y0, x1, y1), outline=0, width=6)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d.rectangle((cx - 40, cy - 10, cx + 40, cy + 10), fill=0)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_sizes_per_kind():
    assert hoop.diameter(hoop.options({"hoop": 4})) == pytest.approx(101.6)
    assert hoop.diameter(hoop.options({"kind": "backing", "hoop": 4, "backing_gap": 3})) == pytest.approx(98.6)
    assert hoop.diameter(hoop.options({"kind": "fabric", "hoop": 4, "allowance": 25})) == pytest.approx(151.6)
    assert hoop.diameter(hoop.options({"custom_mm": 120})) == pytest.approx(120)


def test_options_checked():
    with pytest.raises(ValueError):
        hoop.options({"kind": "square"})
    with pytest.raises(ValueError):
        hoop.options({"line_color": "black"})
    assert hoop.options({"layers": 99}).layers == 20


def test_blank_disc_size_and_thickness():
    r = hoop.make(hoop.options({"kind": "blank", "hoop": 4, "layers": 4}))
    assert r["filaments"] == 1 and r["thickness_mm"] == pytest.approx(0.8)
    assert r["diameter_mm"] == pytest.approx(101.6, abs=0.01)


def test_text_template_two_colours_flat():
    r = hoop.make(hoop.options({"hoop": 4, "text": "Grandma\nand\nGrandpa\n2027", "font": "dancing-script"}))
    assert r["filaments"] == 2 and r["thickness_mm"] == pytest.approx(0.6)
    assert not r["warnings"]
    assert r["letter_mm"] and r["letter_mm"] > 4


def test_raised_lines_add_a_layer():
    r = hoop.make(hoop.options({"style": "raised", "layers": 3}))
    assert r["thickness_mm"] == pytest.approx(0.8) and r["swap_layer"] == 4


def test_drawing_circle_becomes_the_hoop():
    data = _drawing()
    r = hoop.make(hoop.options({"design": "picture", "picture_fit": "drawing", "hoop": 4}), data, "d.png")
    assert r["found_drawing"]
    assert any("2 circles" in w for w in r["warnings"])
    assert r["diameter_mm"] == pytest.approx(101.6, abs=0.01)
    r2 = hoop.make(hoop.options({"design": "picture", "picture_circle": 2, "hoop": 3}), data, "d.png")
    assert r2["found_drawing"] and r2["diameter_mm"] == pytest.approx(76.2, abs=0.01)


def test_picture_without_circle_fits_inside():
    im = Image.new("L", (300, 100), 255)
    ImageDraw.Draw(im).rectangle((20, 30, 280, 70), fill=0)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    r = hoop.make(hoop.options({"design": "picture"}), buf.getvalue(), "p.png")
    assert not r["found_drawing"]
    assert any("No circle" in w for w in r["warnings"])


def test_copies_in_the_files():
    r = hoop.make(hoop.options({"kind": "blank", "copies": 2}), files=True)
    with zipfile.ZipFile(io.BytesIO(r["files"]["3mf"])) as z:
        model = z.read("3D/3dmodel.model").decode()
        assert model.count("<object ") == 2
        assert "Slic3r_PE_model.config" in " ".join(z.namelist())
    import trimesh
    m = trimesh.load(io.BytesIO(r["files"]["stl"]), file_type="stl")
    assert len(m.split()) == 2 and m.is_watertight
    assert r["grams"] == pytest.approx(2 * r["grams_each"], abs=0.11)


def test_two_colour_parts_fill_the_disc():
    import trimesh
    r = hoop.make(hoop.options({"hoop": 4, "text": "Hi"}), files=True)
    with zipfile.ZipFile(io.BytesIO(r["files"]["zip"])) as z:
        stls = [n for n in z.namelist() if n.endswith(".stl")]
        assert len(stls) == 2
        vol = sum(trimesh.load(io.BytesIO(z.read(n)), file_type="stl").volume for n in stls)
    assert vol == pytest.approx(np.pi * 50.8 ** 2 * 0.6, rel=0.01)


def test_web_endpoints():
    from fastapi.testclient import TestClient

    from enclosure.web import app
    c = TestClient(app)
    assert c.get("/api/hoop").json()["defaults"]["kind"] == "template"
    r = c.post("/api/hoop", data={"opts": json.dumps({"kind": "backing", "hoop": 5})})
    assert r.status_code == 200 and r.json()["diameter_mm"] == pytest.approx(124.0, abs=0.01)
    r = c.post("/api/hoop/file", data={"opts": json.dumps({"design": "picture"}), "format": "3mf"},
               files={"picture": ("d.png", _drawing(), "image/png")})
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert c.post("/api/hoop", data={"opts": json.dumps({"design": "picture"})}).status_code == 400
