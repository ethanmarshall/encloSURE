"""Stencils from text, pictures and documents: bridges, cleanup, outputs and the web endpoints."""

import base64
import io
import json
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from enclosure import stencil as S
from enclosure.web import app

client = TestClient(app)


def mesh(r):
    return trimesh.load(io.BytesIO(base64.b64decode(r["stl"])), file_type="stl")


def png(draw, size=(600, 400), bg=255) -> bytes:
    im = Image.new("L", size, bg)
    draw(ImageDraw.Draw(im))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_letters_with_middles_get_bridges():
    r = S.make(S.options({"text": "OAB", "font": "sans", "width": 100}))
    assert r["islands"] == 4                     # O, A and B (two)
    assert r["bridges"] == 8                     # a pair each
    m = mesh(r)
    assert m.is_watertight
    assert m.extents[2] == pytest.approx(1.2)
    assert m.extents[0] == pytest.approx(120, abs=0.5)        # 100 mm of letters plus two 10 mm borders
    assert len(m.split()) == 1                   # one piece: nothing falls out


def test_stencil_font_needs_no_bridges():
    r = S.make(S.options({"text": "OAB", "font": "stencil", "width": 100}))
    assert r["bridges"] == 0
    assert len(mesh(r).split()) == 1


def test_bridge_options():
    one = S.make(S.options({"text": "O", "width": 60, "bridges": "one"}))
    assert one["islands"] == 1 and one["bridges"] == 1
    side = S.make(S.options({"text": "O", "width": 60, "direction": "horizontal", "bridge": 3}))
    assert side["bridges"] == 2
    # Bigger loose pieces than the limit are bridged; smaller ones are cut away.
    away = S.make(S.options({"text": "O", "width": 20, "min_island": 500}))
    assert away["bridges"] == 0 and away["dropped_islands"] == 1


def test_picture_ring_and_invert():
    data = png(lambda d: d.ellipse((100, 50, 400, 350), outline=0, width=40))
    r = S.make(S.options({"mode": "picture", "width": 80}), data, "ring.png")
    assert r["islands"] == 1 and r["bridges"] == 2
    assert len(mesh(r).split()) == 1
    inv = S.make(S.options({"mode": "picture", "width": 80, "invert": True}), data, "ring.png")
    # Inverted: the light inside and outside of the ring are cut, so the ring itself is the loose piece.
    assert inv["islands"] >= 1 and len(mesh(inv).split()) == 1


def test_specks_threshold_and_nothing_to_cut():
    def draw(d):
        d.rectangle((100, 100, 300, 200), fill=0)
        d.rectangle((500, 300, 501, 301), fill=0)      # 0.5 x 0.5 mm at this scale
    r = S.make(S.options({"mode": "picture", "width": 100}), png(draw), "a.png")
    assert r["dropped_specks"] == 1
    assert 100 <= r["threshold"] <= 155                # black and white: halfway
    assert S.otsu(np.array([[0, 255]], np.uint8)) == 127
    with pytest.raises(ValueError, match="nothing to cut"):
        S.make(S.options({"mode": "picture"}), png(lambda d: None), "blank.png")
    with pytest.raises(ValueError, match="choose a picture"):
        S.make(S.options({"mode": "picture"}), None, "")
    with pytest.raises(ValueError, match="type some text"):
        S.make(S.options({"text": "   "}))


def test_hang_hole_mirror_and_corners():
    plain = S.make(S.options({"text": "HI", "width": 50}))
    hung = S.make(S.options({"text": "HI", "width": 50, "hang": True, "mirror": True, "corner": 8}))
    assert hung["size_mm"][1] == pytest.approx(plain["size_mm"][1] + 10, abs=0.3)
    assert len(mesh(hung).split()) == 1


def test_size_warnings():
    small = S.make(S.options({"text": "TINY LETTERS HERE", "width": 40}))
    assert any("tall" in w for w in small["warnings"])
    big = S.make(S.options({"text": "BIG", "width": 400, "printer": "prusa-mini"}))
    assert any("bigger than the printer" in w for w in big["warnings"])


def test_svg_output():
    r = S.make(S.options({"text": "O", "width": 40}))
    assert r["svg"].startswith("<svg") and 'fill-rule="evenodd"' in r["svg"]
    assert 'width="60.' in r["svg"]


def test_options_are_checked():
    s = S.options({"width": 99999, "thickness": -1, "bridge": "2", "invert": "true", "unknown": 3})
    assert s.width == 1000 and s.thickness == 0.4 and s.bridge == 2.0 and s.invert is True
    with pytest.raises(ValueError, match="font"):
        S.options({"font": "comic"})
    with pytest.raises(ValueError, match="width"):
        S.options({"width": "wide"})


def test_documents(tmp_path):
    doc = ('<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>KEEP</w:t></w:r><w:r><w:t xml:space="preserve"> OUT &amp; </w:t></w:r></w:p>'
           '<w:p><w:r><w:t>Line 2</w:t></w:r></w:p></w:body></w:document>')
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("word/document.xml", doc)
    assert S.read_document(z.getvalue(), "sign.docx") == {"kind": "text", "text": "KEEP OUT &\nLine 2", "pages": 1}
    assert S.read_document("Hi\r\nthere\n\n\n\nend".encode(), "a.txt")["text"] == "Hi\nthere\n\nend"
    with pytest.raises(ValueError, match=".docx"):
        S.read_document(b"not a zip", "old.docx")
    with pytest.raises(ValueError, match="PNG"):
        S.read_document(b"<svg/>", "logo.svg")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(6, 2))
    fig.text(0.05, 0.3, "DANGER 480V", fontsize=40, weight="bold")
    p = tmp_path / "sign.pdf"
    fig.savefig(p)
    plt.close(fig)
    info = S.read_document(p.read_bytes(), "sign.pdf")
    assert info["kind"] == "picture" and "DANGER" in info["text"] and info["pages"] == 1
    r = S.make(S.options({"mode": "picture", "width": 150}), p.read_bytes(), "sign.pdf")
    assert r["islands"] >= 4 and len(mesh(r).split()) == 1      # A, R, 4, 8 (two), 0
    with pytest.raises(ValueError, match="page"):
        S.make(S.options({"mode": "picture", "page": 3}), p.read_bytes(), "sign.pdf")


def test_web():
    j = client.get("/api/stencil").json()
    assert any(f["key"] == "stencil" for f in j["fonts"]) and j["defaults"]["bridge"] == 1.5
    r = client.post("/api/stencil", data={"opts": json.dumps({"text": "B8", "width": 60})})
    assert r.status_code == 200, r.text
    assert r.json()["bridges"] == 8                # two loose middles each in B and 8
    data = png(lambda d: d.ellipse((100, 50, 400, 350), outline=0, width=40))
    r = client.post("/api/stencil", data={"opts": json.dumps({"mode": "picture", "width": 60})}, files={"file": ("ring.png", data, "image/png")})
    assert r.status_code == 200 and r.json()["bridges"] == 2
    r = client.post("/api/stencil/read", files={"file": ("ring.png", data, "image/png")})
    assert r.json()["kind"] == "picture"
    assert client.post("/api/stencil", data={"opts": "[1]"}).status_code == 400
    assert client.post("/api/stencil", data={"opts": json.dumps({"font": "nope"})}).status_code == 400
    assert client.post("/api/stencil/read", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400


# ---------------------------------------------------------------- fonts

def test_every_bundled_font_is_listed_and_loads():
    assert len(S.FONTS) >= 70
    assert {f["category"] for f in S.FONTS.values()} == set(S.CATEGORIES)
    for key, meta in S.FONTS.items():
        assert meta["path"]().exists(), key
        assert meta["license"], key
    # Variable fonts are set to a bold weight: Montserrat's default is hairline thin.
    thin = S.make(S.options({"text": "H", "font": "montserrat", "width": 40}))
    assert thin["grams"] > 0.6 * S.make(S.options({"text": "H", "font": "archivo-black", "width": 40}))["grams"]


def test_licenses_are_shipped():
    from pathlib import Path
    lic = Path(S.FONT_DIR) / "licenses"
    assert len(list(lic.iterdir())) >= 70


def test_uploaded_fonts():
    from fontTools.ttLib import TTFont
    ttf = (S.FONT_DIR / "lobster.ttf").read_bytes()
    f = TTFont(io.BytesIO(ttf))
    f.flavor = "woff2"
    buf = io.BytesIO()
    f.save(buf)
    woff2 = buf.getvalue()
    info = S.font_info(woff2)
    assert info["name"] == "Lobster" and info["has_letters"] and info["characters"] > 100
    a = S.make(S.options({"text": "Bob 8", "font": "upload", "width": 80}), font_data=ttf)
    b = S.make(S.options({"text": "Bob 8", "font": "upload", "width": 80}), font_data=woff2)
    assert a["size_mm"] == b["size_mm"] and a["bridges"] == b["bridges"] > 0
    with pytest.raises(ValueError, match="upload a font"):
        S.make(S.options({"text": "x", "font": "upload"}))
    with pytest.raises(ValueError, match="isn't a font"):
        S.font_info(b"not a font at all")


def test_missing_characters_are_flagged():
    r = S.make(S.options({"text": "AB →", "font": "bebas", "width": 60}))
    assert any("has no →" in w for w in r["warnings"])


def test_web_fonts():
    j = client.get("/api/stencil").json()
    keys = [f["key"] for f in j["fonts"]]
    assert "stencil" in keys and "lobster" in keys and len(keys) >= 70
    r = client.get("/api/stencil/font/lobster")
    assert r.status_code == 200 and r.content[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true")
    assert client.get("/api/stencil/font/../../web.py").status_code == 404
    ttf = (S.FONT_DIR / "pacifico.ttf").read_bytes()
    assert client.post("/api/stencil/font", files={"file": ("p.ttf", ttf, "font/ttf")}).json()["name"] == "Pacifico"
    r = client.post("/api/stencil", data={"opts": json.dumps({"text": "Bob", "font": "upload", "width": 60})},
                    files={"font_file": ("p.ttf", ttf, "font/ttf")})
    assert r.status_code == 200, r.text
    assert client.post("/api/stencil/font", files={"file": ("x.ttf", b"nope", "font/ttf")}).status_code == 400


# ---------------------------------------------------------------- plate shapes and reading stencils back

def test_outline_uses_less_plastic_and_stays_one_piece():
    text = "GRANDMA\nand\nGRANDPA"
    rect = S.make(S.options({"text": text, "width": 80, "border": 5}))
    hug = S.make(S.options({"text": text, "width": 80, "border": 5, "shape": "outline"}))
    round_ = S.make(S.options({"text": text, "width": 80, "border": 5, "shape": "rounded"}))
    assert hug["grams"] < round_["grams"] < rect["grams"]
    assert hug["grams"] < 0.85 * rect["grams"]
    assert hug["rect_grams"] == pytest.approx(rect["grams"], rel=0.06)
    for r in (hug, round_):
        assert len(mesh(r).split()) == 1 and mesh(r).is_watertight


def test_outline_joins_far_apart_lines_with_bars():
    r = S.make(S.options({"text": "BOB\n\n\n\nTHE BUILDER", "width": 120, "border": 3, "shape": "outline", "tie": 6}))
    assert r["ties"] >= 1
    assert len(mesh(r).split()) == 1


def test_outline_hanging_tab():
    plain = S.make(S.options({"text": "HELLO", "width": 80, "border": 4, "shape": "outline"}))
    hung = S.make(S.options({"text": "HELLO", "width": 80, "border": 4, "shape": "outline", "hang": True}))
    assert hung["size_mm"][1] > plain["size_mm"][1] + 5
    assert len(mesh(hung).split()) == 1


def test_a_stencil_model_reads_back_at_its_own_size():
    made = S.make(S.options({"text": "GRANDMA", "font": "stencil", "width": 90, "thickness": 0.8}))
    stl = base64.b64decode(made["stl"])
    info = S.read_document(stl, "old.stl")
    assert info["stencil"] and info["thickness_mm"] == pytest.approx(0.8)
    assert info["width_mm"] == pytest.approx(90, abs=0.5)
    assert info["holes"] >= 7
    again = S.make(S.options({"mode": "picture", "width": info["width_mm"], "thickness": 0.8}), stl, "old.stl")
    assert again["size_mm"][0] == pytest.approx(made["size_mm"][0], abs=0.6)      # same cuts, same border: same plate
    lean = S.make(S.options({"mode": "picture", "width": info["width_mm"], "thickness": 0.8, "shape": "outline", "border": 4}), stl, "old.stl")
    assert lean["grams"] < 0.8 * again["grams"]
    import json as _json
    _json.dumps(info)                                                                 # plain numbers for the web


def test_a_model_that_isnt_a_stencil():
    box = trimesh.creation.box((30, 30, 30)).export(file_type="stl")
    with pytest.raises(ValueError, match="flat stencil"):
        S.read_document(box, "cube.stl")
    plate = trimesh.creation.box((30, 30, 1)).export(file_type="stl")
    with pytest.raises(ValueError, match="no holes"):
        S.read_document(plate, "plate.stl")


def test_web_reads_a_stencil_model():
    made = S.make(S.options({"text": "HI", "width": 40}))
    stl = base64.b64decode(made["stl"])
    r = client.post("/api/stencil/read", files={"file": ("hi.stl", stl, "model/stl")})
    assert r.status_code == 200, r.text
    assert r.json()["stencil"] is True
    r = client.post("/api/stencil", data={"opts": json.dumps({"mode": "picture", "width": r.json()["width_mm"], "shape": "outline", "border": 3})},
                    files={"file": ("hi.stl", stl, "model/stl")})
    assert r.status_code == 200, r.text
    assert r.json()["grams"] < r.json()["rect_grams"]


# ---------------------------------------------------------------- layout

def _rows(**kw):
    s = S.options(kw)
    from PIL import Image, ImageDraw
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))

    def measure(t, key, size, ls):
        f, _ = S._load_font(key, round(size * S.LAYOUT_PX), None)
        return probe.textlength(t, font=f) / S.LAYOUT_PX + (ls * size * (len(t) - 1) if ls else 0)
    return S.layout(s, measure)


def test_layout_stacks_lines_by_size():
    rows = _rows(text="AAAA\nbb\nAAAA", lines=[{}, {"size": 50}, {}])
    assert [r["size"] for r in rows] == [100, 50, 100]
    # Baseline to baseline: (previous descent + this ascent) x 1.2.
    assert rows[1]["baseline"] == pytest.approx(1.2 * (0.2 * 100 + 0.8 * 50))
    assert rows[2]["baseline"] - rows[1]["baseline"] == pytest.approx(1.2 * (0.2 * 50 + 0.8 * 100))
    # Centred in the widest line.
    wide = max(r["width"] for r in rows)
    assert rows[1]["x"] + rows[1]["width"] / 2 == pytest.approx(wide / 2)


def test_layout_alignment_justify_and_moves():
    left = _rows(text="WIDE LINE\nhi", align="left")
    assert left[1]["x"] == 0
    right = _rows(text="WIDE LINE\nhi", align="right")
    assert right[1]["x"] + right[1]["width"] == pytest.approx(right[0]["width"])
    same = _rows(text="WIDE LINE\nHELLO", align="justify")
    assert same[1]["width"] == pytest.approx(same[0]["width"], rel=0.03) and same[1]["size"] > 100
    per_line = _rows(text="WIDE LINE\nhi", align="left", lines=[{}, {"align": "right"}])
    assert per_line[1]["x"] + per_line[1]["width"] == pytest.approx(per_line[0]["width"])
    moved = _rows(text="WIDE LINE\nhi", lines=[{}, {"dx": 25, "dy": -10}])
    plain = _rows(text="WIDE LINE\nhi")
    assert moved[1]["x"] == pytest.approx(plain[1]["x"] + 25) and moved[1]["baseline"] == pytest.approx(plain[1]["baseline"] - 10)


def test_layout_changes_the_stencil():
    base = S.make(S.options({"text": "AB\nCD", "width": 60}))
    spaced = S.make(S.options({"text": "AB\nCD", "width": 60, "line_spacing": 2.0}))
    assert spaced["size_mm"][1] > base["size_mm"][1] + 10
    loose = S.make(S.options({"text": "AB\nCD", "width": 60, "height": 0, "letter_spacing": 0.5}))
    assert loose["size_mm"][1] < base["size_mm"][1]          # wider letters at the same width means shorter
    mixed = S.make(S.options({"text": "AB\nCD", "width": 60, "lines": [{}, {"size": 50, "font": "lobster"}]}))
    assert mixed["size_mm"][1] < base["size_mm"][1]
    assert mixed["letter_mm"] < base["letter_mm"]             # the smaller line is reported


def test_line_settings_are_checked():
    s = S.options({"lines": [{"size": 9999, "align": "diagonal", "font": "comic", "dx": "3"}, "junk", {"dy": 1e9}]})
    assert s.lines == [{"size": 400, "dx": 3.0}, {}, {"dy": 5000}]
    with pytest.raises(ValueError, match="lines"):
        S.options({"lines": "everything big"})
    with pytest.raises(ValueError, match="size"):
        S.options({"lines": [{"size": "big"}]})
