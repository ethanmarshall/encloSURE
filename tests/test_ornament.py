"""Christmas ornaments: every shape, the text styles, the two-colour outputs and the web endpoint."""

import base64
import io
import json
import zipfile

import pytest
import trimesh
from fastapi.testclient import TestClient

from enclosure import ornament as O
from enclosure.web import app

client = TestClient(app)


def mesh(b64):
    return trimesh.load(io.BytesIO(base64.b64decode(b64)), file_type="stl")


@pytest.mark.parametrize("shape", list(O.SHAPES))
def test_every_shape_is_one_solid_piece(shape):
    r = O.make(O.options({"shape": shape, "text": "Noel", "size": 70}))
    m = mesh(r["stl"])
    assert m.is_watertight and len(m.split()) == 1
    assert r["size_mm"][0] == pytest.approx(70, abs=6)
    assert r["size_mm"][2] == pytest.approx(2.4 + 1.2)
    assert mesh(r["base_stl"]).bounds[1][2] == pytest.approx(2.4)
    raised = mesh(r["raised_stl"])
    assert raised.bounds[0][2] == pytest.approx(2.4) and raised.bounds[1][2] == pytest.approx(3.6)


def test_text_styles():
    raised = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans"}))
    flat = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans", "text_style": "none", "rim": False}))
    cut = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans", "text_style": "cut", "rim": False}))
    assert flat["raised_stl"] is None and flat["size_mm"][2] == pytest.approx(2.4)
    assert cut["raised_stl"] is None and cut["grams"] < flat["grams"]
    assert len(mesh(cut["stl"]).split()) == 1                 # the middles of B, O and 8 are bridged
    assert raised["grams"] > flat["grams"]
    assert raised["swap_mm"] == 2.4 and raised["swap_layer"] == 13


def test_snowflakes_differ_by_seed_and_skip_the_rim():
    a = O.make(O.options({"shape": "snowflake", "seed": 1, "text": ""}))
    b = O.make(O.options({"shape": "snowflake", "seed": 2, "text": ""}))
    assert a["grams"] != b["grams"]
    assert a["raised_stl"] is None                            # no text, and no rim on thin lines
    thin = O.make(O.options({"shape": "snowflake", "stroke": 1.2, "text": ""}))
    assert any("fragile" in w for w in thin["warnings"])
    none = O.make(O.options({"shape": "snowflake", "center": 0, "text": "2026"}))
    assert any("centre plate" in w for w in none["warnings"])


def test_hanging():
    tab = O.make(O.options({"shape": "circle", "text": "", "hang": "tab"}))
    hole = O.make(O.options({"shape": "circle", "text": "", "hang": "hole", "rim": False}))
    nothing = O.make(O.options({"shape": "circle", "text": "", "hang": "none", "rim": False}))
    assert tab["size_mm"][1] > nothing["size_mm"][1] + 5      # (the rim also rings the hole, when it's on)
    assert hole["size_mm"][1] == pytest.approx(nothing["size_mm"][1], abs=0.2)
    assert mesh(hole["stl"]).volume < mesh(nothing["stl"]).volume - 30          # a 4 mm hole through 3.6 mm
    star = O.make(O.options({"shape": "star", "text": "", "hang": "hole"}))
    assert any("too narrow" in w for w in star["warnings"])  # a star's point has no room: a tab instead


def test_text_that_doesnt_fit_is_flagged():
    r = O.make(O.options({"shape": "star", "text": "MERRY", "text_size": 100, "text_y": 25}))
    assert any("runs off" in w for w in r["warnings"])


def test_two_colour_3mf_is_one_object_with_two_parts():
    r = O.make(O.options({"shape": "ball", "text": "Joy"}))
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["threemf"])))
    model = z.read("3D/3dmodel.model").decode()
    assert model.count("<object ") == 1 and "<build><item objectid=\"1\"/></build>" in model
    config = z.read("Metadata/Slic3r_PE_model.config").decode()
    assert config.count("<volume ") == 2 and 'value="raised"' in config and 'key="extruder" value="2"' in config
    ntri = model.count("<triangle ")
    last = int(config.split('lastid="')[-1].split('"')[0])
    assert last == ntri - 1


def test_options_are_checked():
    o = O.options({"size": 9999, "base": 0, "color": "#ABCDEF", "seed": "12", "lines": [{"size": 50}]})
    assert o.size == 250 and o.base == 0.8 and o.color == "#ABCDEF" and o.seed == 12 and o.lines == [{"size": 50}]
    with pytest.raises(ValueError, match="shape"):
        O.options({"shape": "reindeer"})
    with pytest.raises(ValueError, match="colour"):
        O.options({"color": "red"})


def test_web():
    j = client.get("/api/ornament").json()
    assert "snowflake" in j["shapes"] and str(__import__("datetime").date.today().year) in j["defaults"]["text"]
    r = client.post("/api/ornament", data={"opts": json.dumps({"shape": "heart", "text": "Our First\nChristmas"})})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["threemf"] and d["raised_stl"] and d["preview"]
    assert client.post("/api/ornament", data={"opts": "[]"}).status_code == 400
    assert client.post("/api/ornament", data={"opts": json.dumps({"shape": "moose"})}).status_code == 400
