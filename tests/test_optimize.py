"""Optimize a part for printing: measuring, the recommendation checks, the rules, and applying changes."""

import base64
import io
import json

import numpy as np
import pytest
import trimesh
from build123d import Align, Box, Cylinder, Pos, Rot, export_step, import_step
from fastapi.testclient import TestClient

from enclosure import optimize as O
from enclosure.web import app

client = TestClient(app)


def stl(mesh) -> bytes:
    return mesh.export(file_type="stl")


def mushroom():
    """A 40 mm cap on a 10 mm stem: its cap overhangs the bed if it stands on the stem."""
    stem = trimesh.creation.box((10, 10, 20))
    stem.apply_translation((0, 0, 10))
    cap = trimesh.creation.box((40, 40, 5))
    cap.apply_translation((0, 0, 22.5))
    return trimesh.boolean.union([stem, cap], engine="manifold")


def bracket_step(tmp_path, upside_down=True) -> bytes:
    """An L bracket with two upright and two sideways 5 mm holes."""
    part = Box(60, 30, 5, align=(Align.CENTER, Align.MIN, Align.MIN)) + Box(60, 5, 40, align=(Align.CENTER, Align.MIN, Align.MIN))
    for x in (-20, 20):
        part -= Pos(x, 20, 0) * Cylinder(2.5, 20)
        part -= Pos(x, 0, 25) * Rot(90, 0, 0) * Cylinder(2.5, 30)
    if upside_down:
        part = Rot(180, 0, 0) * part
    p = tmp_path / "bracket.step"
    export_step(part, str(p))
    return p.read_bytes()


# ---------------------------------------------------------------- measuring

def test_cube_measures():
    p = O.load(stl(trimesh.creation.box((20, 20, 20))), "cube.stl")
    m = O.measure(p.mesh, "bambu-h3c")
    assert m["size_mm"] == [20, 20, 20]
    assert m["overhang_area_mm2"] == 0
    assert m["bed_contact_mm2"] == pytest.approx(400, abs=1)
    assert m["fits_bed"]


def test_mushroom_overhang_and_best_pose_turns_it_over():
    p = O.load(stl(mushroom()), "mushroom.stl")
    m = O.measure(p.mesh)
    assert m["support_footprint_mm2"] == pytest.approx(40 * 40 - 10 * 10, abs=2)   # the cap's underside, less the stem
    poses = O.poses(p.mesh, "bambu-h3c", "support")
    best = poses[0]
    assert best["label"] == "upside down"
    assert best["metrics"]["support_footprint_mm2"] < 1


def test_too_big_for_the_printer():
    p = O.load(stl(trimesh.creation.box((400, 30, 20))), "rail.stl")
    assert not O.measure(p.mesh, "bambu-h3c")["fits_bed"]
    assert all(not q["metrics"]["fits_bed"] for q in O.poses(p.mesh, "bambu-h3c"))


def test_thin_walls_found():
    outer = trimesh.creation.box((30, 30, 20))
    inner = trimesh.creation.box((29, 29, 30))
    tube = trimesh.boolean.difference([outer, inner], engine="manifold")   # 0.5 mm walls
    w = O.thickness(tube)
    assert w["min_mm"] == pytest.approx(0.5, abs=0.1)
    assert w["thin_share"] > 0.3
    solid = O.thickness(trimesh.creation.box((20, 20, 20)))
    assert solid["thin_share"] == 0


def test_units_and_bad_files():
    with pytest.raises(ValueError, match="metres or inches"):
        O.load(stl(trimesh.creation.box((0.02, 0.02, 0.02))), "tiny.stl")
    with pytest.raises(ValueError, match="STL, OBJ, 3MF or STEP"):
        O.load(b"hello", "part.dwg")
    with pytest.raises(ValueError):
        O.load(b"", "part.stl")


def test_step_holes_by_pose(tmp_path):
    p = O.load(bracket_step(tmp_path, upside_down=False), "bracket.step")
    hs = O.holes(p.shape)
    assert sorted(h["way"] for h in hs) == ["sideways", "sideways", "upright", "upright"]
    assert all(h["d"] == pytest.approx(5) for h in hs)
    flipped = O.holes(p.shape, O.rot_to_down((0, 1, 0)))     # on its back: the two kinds swap
    assert sorted(h["way"] for h in flipped) == ["sideways", "sideways", "upright", "upright"]


def test_render_is_a_png():
    png = O.render(mushroom())
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000


# ---------------------------------------------------------------- recommendations

def _info(mesh_or_step=None, name="mushroom.stl", goal="balanced"):
    p = O.load(mesh_or_step if isinstance(mesh_or_step, bytes) else stl(mushroom()), name)
    return p, O.analyze(p, "bambu-h3c", goal)


def test_clean_drops_unknown_ops_and_clamps_values():
    p, info = _info()
    recs = O.clean([
        {"op": "orient", "params": {"pose": "P99"}, "title": "Turn it", "why": "Less support — much less.", "impact": "high"},
        {"op": "orient", "params": {"pose": info["poses"][1]["id"]}},           # second orient: dropped
        {"op": "teardrop", "params": {"max_d": 8}},                             # STEP only: not for an STL
        {"op": "launch_rockets", "params": {}},
        {"op": "walls", "params": {"value": 99}},
        {"op": "infill", "params": {"value": "lots", "pattern": "spiral"}},
        {"op": "flatten", "params": {"depth": -4}},
        {"op": "split", "params": {"axis": "q", "at": 9999}},
        "nonsense",
    ], info, O.ops_for(p))
    by = {r["op"]: r for r in recs}
    assert list(by) == ["orient", "walls", "infill", "flatten", "split"]
    assert by["orient"]["params"]["pose"] == info["best_pose"]
    assert "—" not in by["orient"]["why"]
    assert by["walls"]["params"]["value"] == 8
    assert by["infill"]["params"] == {"value": 15, "pattern": "grid"}
    assert by["flatten"]["params"]["depth"] == 0.1
    assert by["split"]["params"]["axis"] == "z" and 0 < by["split"]["params"]["at"] < 50
    assert by["walls"]["impact"] == "medium"


def test_ai_answer_is_used_and_checked():
    p, info = _info()
    seen = {}

    def fake(system, user, png):
        seen["user"], seen["png"] = user, png
        return "Here you go:\n```json\n" + json.dumps({"summary": "A mushroom.", "recommendations": [
            {"op": "orient", "params": {"pose": info["best_pose"]}, "title": "Flip it", "why": "Cap down: no support.", "tradeoff": "None.", "impact": "high"},
            {"op": "brim", "params": {"width": 50}, "title": "Brim", "why": "Narrow stem.", "impact": "low"}]}) + "\n```"
    got = O.recommend(p, info, material="PLA", purpose="a mushroom", ask_=fake)
    assert got["source"] == "ai"
    assert [r["op"] for r in got["recommendations"]] == ["orient", "brim"]
    assert got["recommendations"][1]["params"]["width"] == 15
    assert "OPERATIONS" in seen["user"] and "a mushroom" in seen["user"] and "teardrop" not in seen["user"]
    assert seen["png"][:4] == b"\x89PNG"


def test_ai_failure_falls_back_to_rules():
    p, info = _info()

    def broken(system, user, png):
        raise RuntimeError("the AI service is busy")
    got = O.recommend(p, info, ask_=broken)
    assert got["source"] == "rules" and "busy" in got["note"]
    assert got["recommendations"][0]["op"] == "orient"


def test_rules_without_ai(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p, info = _info(bracket_step(tmp_path), "bracket.step", goal="strength")
    got = O.recommend(p, info)
    ops = [r["op"] for r in got["recommendations"]]
    assert got["source"] == "rules"
    assert ops[0] == "orient"
    assert {"teardrop", "hole_comp", "chamfer_bottom", "walls", "infill"} <= set(ops)
    assert all(r["why"] for r in got["recommendations"])


# ---------------------------------------------------------------- applying

def test_apply_mesh_turn_flatten_split():
    p, info = _info()
    best = info["poses"][0]
    res = O.apply(p, [{"op": "orient", "params": {"pose": best["id"], "rot": best["rot"]}},
                      {"op": "flatten", "params": {"depth": 1}},
                      {"op": "split", "params": {"axis": "x", "at": 20}},
                      {"op": "walls", "params": {"value": 3}},
                      {"op": "teardrop", "params": {"max_d": 5}}], slice_=False)
    assert res["after"]["support_footprint_mm2"] < 1
    assert res["after"]["height_mm"] == pytest.approx(24, abs=0.01)     # 25 tall, 1 mm cut off
    assert res["pieces"] == 2
    assert res["settings"]["walls"] == 3
    assert any("needs a STEP file" in t for t in res["skipped"])
    out = trimesh.load(io.BytesIO(base64.b64decode(res["stl"])), file_type="stl")
    assert len(out.split()) == 2 and out.is_watertight


def test_apply_rejects_a_fake_rotation():
    p, _ = _info()
    with pytest.raises(ValueError, match="rotation"):
        O.apply(p, [{"op": "orient", "params": {"rot": [[2, 0, 0], [0, 1, 0], [0, 0, 1]]}}], slice_=False)


def test_repair_closes_a_mesh():
    m = trimesh.creation.box((20, 20, 20))
    m.update_faces(np.arange(len(m.faces)) != 0)      # knock a triangle out
    p = O.load(stl(m), "open.stl")
    assert not p.mesh.is_watertight
    res = O.apply(p, [{"op": "repair", "params": {}}], slice_=False)
    assert res["done"][0]["say"].startswith("Mesh repaired")


def test_apply_step_edits(tmp_path):
    p = O.load(bracket_step(tmp_path, upside_down=False), "bracket.step")
    v0 = p.shape.volume
    res = O.apply(p, [{"op": "teardrop", "params": {"max_d": 12}}, {"op": "hole_comp", "params": {"extra": 0.4, "max_d": 12}},
                      {"op": "chamfer_bottom", "params": {"size": 0.5}}, {"op": "fillet_vertical", "params": {"radius": 1}}], slice_=False)
    said = {d["op"]: d for d in res["done"]}
    assert said["teardrop"]["say"] == "Teardropped 2 sideways hole(s)."
    assert said["hole_comp"]["say"] == "Opened up 2 upright hole(s) by 0.4 mm."
    assert said["chamfer_bottom"]["ok"] and said["fillet_vertical"]["ok"]
    f = tmp_path / "out.step"
    f.write_bytes(base64.b64decode(res["step"]))
    out = import_step(str(f))
    # Teardrops and bigger holes take material away; so do the chamfer and the rounding.
    assert out.volume < v0 - 5
    holes = O.holes(out)
    assert sorted(round(h["d"], 2) for h in holes if h["way"] == "upright") == [5.4, 5.4]
    assert not [h for h in holes if h["way"] == "sideways"]     # the teardropped holes aren't round any more


# ---------------------------------------------------------------- web

def test_web_analyze_and_apply(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert client.get("/api/optimize").json()["ai"] is False
    files = {"file": ("mushroom.stl", stl(mushroom()), "model/stl")}
    r = client.post("/api/optimize/analyze", files=files, data={"goal": "support", "printer": "bambu-h3c"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] == "rules" and j["preview"] and "orient" in j["ops"] and "teardrop" not in j["ops"]
    orient = next(x for x in j["recommendations"] if x["op"] == "orient")
    rot = next(q["rot"] for q in j["info"]["poses"] if q["id"] == orient["params"]["pose"])
    r = client.post("/api/optimize/apply", files=files,
                    data={"ops": json.dumps([{"op": "orient", "params": {**orient["params"], "rot": rot}}]), "slice": "0"})
    assert r.status_code == 200, r.text
    assert r.json()["after"]["support_footprint_mm2"] < 1


def test_web_bad_input():
    r = client.post("/api/optimize/analyze", files={"file": ("a.dwg", b"x", "application/octet-stream")})
    assert r.status_code == 400
    r = client.post("/api/optimize/analyze", files={"file": ("a.stl", b"x", "model/stl")}, data={"goal": "magic"})
    assert r.status_code == 400
    r = client.post("/api/optimize/apply", files={"file": ("a.stl", stl(mushroom()), "model/stl")}, data={"ops": "not json"})
    assert r.status_code == 400
