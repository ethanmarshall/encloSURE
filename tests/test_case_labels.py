"""Ledges for label tape in compartments."""
import pytest

from enclosure import case


def test_label_ledges_build_and_say_so():
    sec = {"kind": "cells", "name": "inserts", "count": 4, "x": 25, "y": 25, "scoop": 10}
    plain = case.build(case.Case(size=(80, 60, 30), sections=[sec]))
    m = case.build(case.Case(size=(80, 60, 30), sections=[dict(sec, tape=12)]))
    said = [n for n in m["notes"] if "label shelf" in n]
    assert said and "12 mm label tape" in said[0] and "13.0 mm into the compartment" in said[0]
    assert m["base"].volume > plain["base"].volume + 4 * 25 * 40       # four ledges of about 42 mm² section, 25 mm long
    assert m["base"].is_valid and len(m["base"].solids()) == 1


def test_label_ledges_need_room_and_a_sane_tape():
    with pytest.raises(ValueError, match="label tape 6 to 24"):
        case.plan_sections([{"kind": "cells", "name": "x", "count": 2, "x": 25, "y": 25, "tape": 3}])
    m = case.build(case.Case(size=(60, 40, 30), sections=[{"kind": "cells", "name": "bits", "count": 2, "x": 10, "y": 10, "tape": 18}]))
    assert any("too small" in c for c in m["checks"])


def test_lid_text_inlay_and_engraved(tmp_path):
    import zipfile
    sec = [{"kind": "cells", "name": "bits", "count": 4, "x": 25, "y": 25}]
    plain = case.build(case.Case(size=(80, 60, 30), sections=sec))
    inl = case.write(case.Case(size=(80, 60, 30), sections=sec, lid_text="M3\nINSERTS", lid_font="poppins"), tmp_path / "a")
    eng = case.build(case.Case(size=(80, 60, 30), sections=sec, lid_text="M3", lid_text_style="engraved", lid_font="montserrat"))
    assert inl["lid_text"] is not None and eng["lid_text"] is None
    assert inl["lid"].volume < plain["lid"].volume and eng["lid"].volume < plain["lid"].volume
    t = inl["lid_text"].bounding_box()
    assert t.max.Z == pytest.approx(inl["top"], abs=0.01) and t.size.Z == pytest.approx(0.6, abs=0.01)     # flush, 0.6 deep
    assert abs(inl["lid"].volume + inl["lid_text"].volume - plain["lid"].volume) < 1.0                        # the letters fill their pocket
    assert (tmp_path / "a" / "case_lid_text.stl").exists()
    with zipfile.ZipFile(tmp_path / "a" / "case_lid_with_text.3mf") as z:
        cfg = z.read("Metadata/Slic3r_PE_model.config").decode()
    assert 'value="Lid text"' in cfg and 'key="extruder" value="2"' in cfg
    assert any("Montserrat" in n and "engraved" in n for n in eng["notes"])


def test_lid_text_checks():
    sec = [{"kind": "cells", "name": "bits", "count": 4, "x": 25, "y": 25}]
    with pytest.raises(ValueError, match="no font"):
        case.build(case.Case(size=(80, 60, 30), sections=sec, lid_text="A", lid_font="nope"))
    with pytest.raises(ValueError, match="more than the lid"):
        case.build(case.Case(size=(80, 60, 30), sections=sec, lid_text="A VERY LONG LINE OF TEXT", lid_text_size=20))


@pytest.mark.parametrize("font", ["montserrat", "orbitron", "playfair", "vt323"])
def test_lid_text_works_in_fonts_with_overlapping_outlines(font):
    """Variable fonts keep overlapping contours; the letters must still come out as valid solids."""
    shape, cap = case.lid_text("HEAT-SET\nM2.5 @8", font, 0, (150, 80), 0.6)
    assert shape.is_valid and shape.volume > 50 and 5 < cap <= 16


def test_label_text_on_the_ledges():
    """Text for each compartment's label ledge, back row first, left to right, as a separate part."""
    from enclosure import case as C
    secs = [{"kind": "cells", "name": "inserts", "count": 6, "x": 25, "y": 30, "scoop": 0, "tape": 9,
             "labels": "M2x3, M2x4, , M3x5\nM4x6, M5x8"}]
    m = C.build(C.Case(size=[100, 80, 30], sections=secs))
    lab = m["tray_labels"]
    assert lab is not None and lab.is_valid and len(lab.solids()) >= 5
    i = lab & m["base"]
    assert (sum(q.volume for q in i.solids()) if i is not None else 0) < 0.5     # sits on the ledges, not in them
    assert any("text on 5 of the label ledges" in n for n in m["notes"])
    secs[0]["tape"] = 0                                                           # text alone gives a ledge
    assert C.build(C.Case(size=[100, 80, 30], sections=secs))["tray_labels"] is not None


def test_label_text_is_one_size():
    from enclosure import case as C
    secs = [{"kind": "cells", "name": "inserts", "count": 4, "x": 25, "y": 30, "scoop": 0, "tape": 9,
             "labels": "M2, M3x10 5.5, M4, M5x8"}]
    m = C.build(C.Case(size=[100, 80, 30], sections=secs))
    heights = sorted(round(s_.bounding_box().size.Z, 1) for s_ in m["tray_labels"].solids())
    assert any("label text all at one size" in n for n in m["notes"])
    m2 = C.build(C.Case(size=[100, 80, 30], sections=secs, label_size=3.0))
    assert any("3.0 mm capitals" in n for n in m2["notes"])
