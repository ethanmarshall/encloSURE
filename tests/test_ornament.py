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


def one_piece(r):
    return trimesh.load(io.BytesIO(r["files"]["stl"]), file_type="stl")


@pytest.mark.parametrize("shape", [s for s in O.SHAPES if s != "ball3d"])
def test_every_shape_is_one_solid_piece(shape):
    r = O.make(O.options({"shape": shape, "text": "Noel", "size": 70}), files=True)
    m = one_piece(r)
    assert m.is_watertight and len(m.split()) == 1
    assert 64 <= max(r["size_mm"][:2]) <= 84                # the size is the longer side; the tab adds a little
    assert r["size_mm"][2] == pytest.approx(2.4 + 1.2)
    body = mesh(r["bodies"][0]["stl"])                 # filament 1, the body's colour
    assert body.bounds[0][2] == pytest.approx(0)
    assert r["filaments"] == len(r["bodies"]) >= 2
    # Every body sits inside the one-piece outline, and together they make up its volume.
    assert sum(mesh(b["stl"]).volume for b in r["bodies"]) == pytest.approx(m.volume, rel=0.03)


def test_text_styles():
    raised = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans"}))
    flat = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans", "text_style": "none", "rim": False}))
    cut = O.make(O.options({"shape": "circle", "text": "BOB 8", "font": "sans", "text_style": "cut", "rim": False}), files=True)
    assert flat["filaments"] == 1 and flat["size_mm"][2] == pytest.approx(2.4)
    assert cut["filaments"] == 1 and cut["grams"] < flat["grams"]
    assert len(one_piece(cut).split()) == 1                  # the middles of B, O and 8 are bridged
    assert raised["grams"] > flat["grams"]
    assert raised["swap_mm"] == 2.4 and raised["swap_layer"] == 13    # one colour below, one on top


def test_snowflakes_differ_by_seed_and_skip_the_rim():
    a = O.make(O.options({"shape": "snowflake", "seed": 1, "text": ""}))
    b = O.make(O.options({"shape": "snowflake", "seed": 2, "text": ""}))
    assert a["grams"] != b["grams"]
    assert all(p["layer"] != "raised" for p in a["parts"])  # no text, and no rim on thin lines
    thin = O.make(O.options({"shape": "snowflake", "stroke": 1.2, "text": ""}))
    assert any("fragile" in w for w in thin["warnings"])
    none = O.make(O.options({"shape": "snowflake", "center": 0, "text": "2026"}))
    assert any("centre plate" in w for w in none["warnings"])


def test_hanging():
    tab = O.make(O.options({"shape": "circle", "text": "", "hang": "tab"}))
    hole = O.make(O.options({"shape": "circle", "text": "", "hang": "hole", "rim": False}), files=True)
    nothing = O.make(O.options({"shape": "circle", "text": "", "hang": "none", "rim": False}), files=True)
    assert tab["size_mm"][1] > nothing["size_mm"][1] + 5      # (the rim also rings the hole, when it's on)
    assert hole["size_mm"][1] == pytest.approx(nothing["size_mm"][1], abs=0.2)
    assert one_piece(hole).volume < one_piece(nothing).volume - 25          # a 4 mm hole through the plate
    star = O.make(O.options({"shape": "star", "text": "", "hang": "hole"}))
    assert any("too narrow" in w for w in star["warnings"])  # a star's point has no room: a tab instead


def test_text_that_doesnt_fit_is_flagged():
    r = O.make(O.options({"shape": "star", "text": "MERRY", "text_size": 100, "text_y": 25}))
    assert any("runs off" in w for w in r["warnings"])


def test_3mf_is_one_object_with_a_part_per_filament():
    r = O.make(O.options({"shape": "ball", "text": "Joy"}), files=True)
    z = zipfile.ZipFile(io.BytesIO(r["files"]["3mf"]))
    model = z.read("3D/3dmodel.model").decode()
    assert model.count("<object ") == 1 and "<build><item objectid=\"1\"/></build>" in model
    config = z.read("Metadata/Slic3r_PE_model.config").decode()
    assert config.count("<volume ") == r["filaments"] == 3              # body, cap, and the cream text, bands and rim
    assert 'key="extruder" value="3"' in config and "Filament 2 #d4af37 (Cap)" in config
    ntri = model.count("<triangle ")
    last = int(config.split('lastid="')[-1].split('"')[0])
    assert last == ntri - 1


def test_options_are_checked():
    o = O.options({"size": 9999, "base": 0, "color": "#ABCDEF", "seed": "12", "lines": [{"size": 50}],
                   "colors": {"cap": "#AABBCC"}, "decos": {"bands": 0}})
    assert o.size == 250 and o.base == 0.8 and o.color == "#ABCDEF" and o.seed == 12 and o.lines == [{"size": 50}]
    assert o.colors == {"cap": "#aabbcc"} and o.decos == {"bands": False}
    with pytest.raises(ValueError, match="cap"):
        O.options({"colors": {"cap": "gold"}})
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
    assert d["bodies"] and d["preview"] and "files" not in d
    for fmt, magic in (("3mf", b"PK"), ("zip", b"PK"), ("stl", b"")):
        f = client.post("/api/ornament/file", data={"opts": json.dumps({"shape": "heart"}), "format": fmt})
        assert f.status_code == 200 and f.content.startswith(magic) and len(f.content) > 1000
    assert client.post("/api/ornament/file", data={"opts": "{}", "format": "dwg"}).status_code == 400
    assert client.post("/api/ornament", data={"opts": "[]"}).status_code == 400
    assert client.post("/api/ornament", data={"opts": json.dumps({"shape": "moose"})}).status_code == 400



# ---------------------------------------------------------------- many colours

def test_every_part_can_have_its_own_colour():
    pal = {"ornament": "#111111", "cap": "#222222", "bands": "#333333", "rim": "#444444",
           "line 1": "#555555", "line 2": "#666666", "line 3": "#777777"}
    r = O.make(O.options({"shape": "ball", "text": "A\nB\nC", "colors": pal, "sprinkles": "dots", "sprinkle_count": 9,
                          "colors_extra": 1}), files=True)
    cols = [b["color"] for b in r["bodies"]]
    assert cols[:2] == ["#111111", "#222222"]                     # body first, then the inlaid cap
    assert {"#333333", "#444444", "#555555", "#666666", "#777777"} <= set(cols)
    assert r["filaments"] == len(set(cols)) >= 8                  # plus three sprinkle colours
    z = zipfile.ZipFile(io.BytesIO(r["files"]["zip"]))
    assert len([n for n in z.namelist() if n.endswith(".stl")]) == r["filaments"]
    assert "README.txt" in z.namelist()


def test_same_colours_merge_and_slots_warn():
    one = O.make(O.options({"shape": "tree", "text": "", "colors": {k: "#1f6f43" for k in
                 ["ornament", "trunk", "topper", "bauble 1", "bauble 2", "bauble 3", "rim"]}}))
    assert one["filaments"] == 1
    many = O.make(O.options({"shape": "tree", "text": "2026", "slots": 4, "decos": {"garland": True}}))
    assert many["filaments"] > 4 and any("holds 4" in w for w in many["warnings"])


def test_raised_parts_never_overlap():
    r = O.make(O.options({"shape": "circle", "text": "MERRY", "font": "anton", "decos": {"ring": True},
                          "sprinkles": "stars", "sprinkle_count": 40}))
    meshes = [mesh(b["stl"]) for b in r["bodies"]]
    total = sum(m.volume for m in meshes)
    joined = trimesh.boolean.union(meshes, engine="manifold")
    assert joined.volume == pytest.approx(total, rel=0.01)


def test_decorations_switch_off():
    on = O.make(O.options({"shape": "stocking", "text": "", "rim": False}))
    off = O.make(O.options({"shape": "stocking", "text": "", "rim": False, "decos": {"cuff": False, "heel": False}}))
    assert {p["key"] for p in on["parts"]} >= {"cuff", "heel"} and on["filaments"] == 2
    assert {p["key"] for p in off["parts"]} == {"ornament"} and off["filaments"] == 1


@pytest.mark.parametrize("fins", ["ribs", "twist", "lattice", "wave", "smooth"])
def test_3d_balls_stand_up_in_one_piece(fins):
    r = O.make(O.options({"shape": "ball3d", "fins": fins, "fin_count": 8, "size": 60}), files=True)
    m = one_piece(r)
    assert m.is_watertight and len(m.split()) == 1
    assert m.bounds[0][2] == pytest.approx(0, abs=1e-3)            # on its flat foot
    foot = m.section(plane_origin=[0, 0, 0.05], plane_normal=[0, 0, 1])
    assert foot is not None and foot.bounds[1][0] - foot.bounds[0][0] > 30   # a foot wide enough to stand on
    assert 59 <= r["size_mm"][0] <= 60 + 2 * 4.5
    keys = {p["key"] for p in r["parts"]}
    assert {"ornament", "cap", "loop"} <= keys and (("fins" in keys) == (fins != "smooth"))
    assert r["filaments"] == 2 and r["three_d"]                     # fins match the ball, the loop matches the cap
    assert sum(mesh(b["stl"]).volume for b in r["bodies"]) == pytest.approx(m.volume, rel=0.02)


def test_3d_ball_fins_in_another_colour_warn():
    r = O.make(O.options({"shape": "ball3d", "colors": {"fins": "#f8f4e8"}, "fin_count": 6}))
    assert r["filaments"] == 3 and any("every layer" in w for w in r["warnings"])


def test_sticker_outline_and_lines_between_colours():
    plain = O.make(O.options({"shape": "gift", "text": ""}))
    st = O.make(O.options({"shape": "gift", "text": "", "border": 1.5, "outlines": True}), files=True)
    keys = {p["key"] for p in st["parts"]}
    assert {"border", "outlines"} <= keys and not {"border", "outlines"} & {p["key"] for p in plain["parts"]}
    assert st["size_mm"][0] == pytest.approx(plain["size_mm"][0] + 3, abs=0.3)
    border = next(p for p in st["parts"] if p["key"] == "border")
    assert border["color"] == "#1a1a1a" and border["default"] == "#1a1a1a"
    # outline and lines share the dark filament
    dark = [b for b in st["bodies"] if b["color"] == "#1a1a1a"]
    assert len(dark) == 1 and {"Outline", "Lines between colours"} <= set(dark[0]["parts"])
    assert one_piece(st).is_watertight


def test_new_shapes_put_words_where_they_read():
    snow = O.make(O.options({"shape": "snowglobe", "text": "Emma"}))
    assert next(p for p in snow["parts"] if p["key"] == "line 1")["color"] == "#f8f4e8"     # cream on the red base
    hat = O.make(O.options({"shape": "santahat", "text": "Liam"}))
    assert next(p for p in hat["parts"] if p["key"] == "line 1")["color"] == "#c0262d"      # red on the white trim
    man = O.make(O.options({"shape": "snowman", "text": "Ava"}))
    assert next(p for p in man["parts"] if p["key"] == "line 1")["color"] == "#c0262d"      # a white body gets red words
    cane = O.make(O.options({"shape": "candycane", "text": "Hi"}))
    assert any("no room for words" in w for w in cane["warnings"])
    assert all(p["default"] for p in man["parts"])


@pytest.mark.parametrize("style", ["classic", "lacy", "petal"])
def test_snowflake_styles(style):
    r = O.make(O.options({"shape": "snowflake", "flake": style, "text": "", "seed": 5}), files=True)
    assert len(one_piece(r).split()) == 1


def test_patterns_and_dashes():
    r = O.make(O.options({"shape": "ball", "text": "", "decos": {"zigzag": True, "dotrows": True}, "sprinkles": "dashes", "sprinkle_count": 10}))
    keys = {p["key"] for p in r["parts"]}
    assert {"zigzag", "dotrows"} <= keys and any(k.startswith("sprinkle") for k in keys)
