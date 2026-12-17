"""The Printer tab: slicing with Bambu Studio (a stand-in here) and sending to the printer (a stand-in too)."""

import json
import os
import struct
import sys
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from enclosure import bambu_slice, printer, web
from enclosure.web import app

client = TestClient(app)
MACHINE = "Bambu Lab H3C 0.4 nozzle"

FAKE_STUDIO = r'''#!PYTHON
import json, sys, zipfile
from pathlib import Path
a = sys.argv[1:]
Path(__file__).with_name("last_args.json").write_text(json.dumps(a))
out = Path(a[a.index("--outputdir") + 1]) / a[a.index("--export-3mf") + 1]
if "FAIL" in Path(a[-1]).read_bytes()[:200].decode("latin-1"):
    print("could not slice: model is broken"); sys.exit(3)
info = """<?xml version="1.0" encoding="UTF-8"?><config><plate>
<metadata key="index" value="1"/><metadata key="prediction" value="3720"/><metadata key="weight" value="12.34"/>
<filament id="1" type="PLA" color="#FF0000" used_m="4.1" used_g="12.34"/></plate></config>"""
with zipfile.ZipFile(out, "w") as z:
    z.writestr("Metadata/plate_1.gcode", "; fake gcode\nG28\n")
    z.writestr("Metadata/plate_1.gcode.md5", "abc123")
    z.writestr("Metadata/plate_1.png", b"\x89PNG fake")
    z.writestr("Metadata/slice_info.config", info)
    z.writestr("Metadata/project_settings.config", json.dumps({"filament_colour": ["#FF0000", "#00FF00"]}))
'''


def cube_stl(s=20.0, text=b"") -> bytes:
    v = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7)]
    out = bytearray((text or b"test cube").ljust(80, b" ") + struct.pack("<I", len(f)))
    for t in f:
        out += struct.pack("<3f", 0, 0, 0)
        for i in t:
            out += struct.pack("<3f", *v[i])
        out += b"\0\0"
    return bytes(out)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A stand-in Bambu Studio with a few presets, and a fresh jobs folder."""
    prof = tmp_path / "profiles"
    for kind in ("machine", "process", "filament"):
        (prof / kind).mkdir(parents=True)
    (prof / "machine" / "fdm_machine_common.json").write_text(json.dumps({"name": "fdm_machine_common", "instantiation": "false",
                                                                         "printable_area": ["0x0", "330x0", "330x320", "0x320"]}))
    (prof / "machine" / f"{MACHINE}.json").write_text(json.dumps({"name": MACHINE, "inherits": "fdm_machine_common", "instantiation": "true"}))
    (prof / "process" / "0.20mm Standard @BBL H3C.json").write_text(json.dumps({"name": "0.20mm Standard @BBL H3C", "instantiation": "true",
                                                                               "compatible_printers": [MACHINE], "layer_height": "0.2"}))
    (prof / "process" / "0.20mm Standard @BBL X1C.json").write_text(json.dumps({"name": "0.20mm Standard @BBL X1C", "instantiation": "true",
                                                                               "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"]}))
    (prof / "filament" / "Bambu PLA Basic @BBL H3C.json").write_text(json.dumps({"name": "Bambu PLA Basic @BBL H3C", "instantiation": "true",
                                                                                "compatible_printers": [MACHINE]}))
    user = tmp_path / "user" / "12345" / "process"
    user.mkdir(parents=True)
    (user / "mine.json").write_text(json.dumps({"name": "My fine 0.12", "inherits": "0.20mm Standard @BBL H3C", "layer_height": "0.12"}))
    exe = tmp_path / "bin" / "BambuStudio"
    exe.parent.mkdir()
    exe.write_text(FAKE_STUDIO.replace("#!PYTHON", "#!" + sys.executable))
    exe.chmod(0o755)
    monkeypatch.setattr(bambu_slice, "find_studio", lambda: (exe, prof))
    monkeypatch.setenv("BAMBU_USER_PRESETS", str(tmp_path / "user"))
    monkeypatch.setenv("ENCLOSURE_PRINT_DIR", str(tmp_path / "jobs"))
    for k in ("BAMBU_HOST", "BAMBU_SERIAL", "BAMBU_ACCESS_CODE", "BAMBU_PRINT_PIN", "BAMBU_MODEL", "BAMBU_MACHINE", "BAMBU_DEVELOPER_MODE"):
        monkeypatch.delenv(k, raising=False)
    return exe


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def wait_for(job_id, states=("sliced", "failed")):
    for _ in range(300):
        j = client.get(f"/api/printer/jobs/{job_id}").json()
        if j["state"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job stuck at {j['state']}")


def slice_form(**extra):
    return {"machine": MACHINE, "process": "0.20mm Standard @BBL H3C", "filament": "Bambu PLA Basic @BBL H3C", **extra}


def test_env_file_fills_in_missing_settings(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("# printer\nBAMBU_HOST=192.168.1.50\nexport BAMBU_SERIAL='0AB12C'\nENCLOSURE_TEST_KEEP=file\n")
    monkeypatch.delenv("BAMBU_HOST", raising=False)
    monkeypatch.delenv("BAMBU_SERIAL", raising=False)
    monkeypatch.setenv("ENCLOSURE_TEST_KEEP", "real")
    web._load_env_file(f)
    assert os.environ["BAMBU_HOST"] == "192.168.1.50" and os.environ["BAMBU_SERIAL"] == "0AB12C"
    assert os.environ["ENCLOSURE_TEST_KEEP"] == "real"  # a real environment variable wins
    web._load_env_file(tmp_path / "missing.env")  # no file is fine


def test_info_without_bambu_studio(monkeypatch):
    monkeypatch.setattr(bambu_slice, "find_studio", lambda: (None, None))
    j = client.get("/api/printer/info").json()
    assert j["slicer"] is False and "presets" not in j
    assert j["printer"]["model"] == "h3c"


def test_presets_suit_the_machine_and_include_your_own(studio):
    j = client.get("/api/printer/info").json()
    p = j["presets"]
    assert [m["name"] for m in p["machines"]] == [MACHINE]  # the template isn't offered
    names = [x["name"] for x in p["processes"]]
    assert "0.20mm Standard @BBL H3C" in names and "0.20mm Standard @BBL X1C" not in names
    assert {"name": "My fine 0.12", "mine": True} in p["processes"]
    assert p["default_process"] == "0.20mm Standard @BBL H3C" and p["default_filament"] == "Bambu PLA Basic @BBL H3C"
    whole = printer.complete("process", "My fine 0.12")
    assert whole["layer_height"] == "0.12" and whole["compatible_printers"] == [MACHINE] and whole["inherits"] == ""
    assert printer.machine_bed(MACHINE) == (330, 320)


def test_slice_an_upload(studio):
    r = client.post("/api/printer/slice", data=slice_form(name="my bracket!"), files={"file": ("bracket.stl", cube_stl(), "model/stl")})
    assert r.status_code == 200, r.text
    job = wait_for(r.json()["job"]["id"])
    assert job["state"] == "sliced", job
    res = job["result"]
    assert res["seconds"] == 3720 and res["grams"] == 12.3 and res["md5"] == "ABC123"
    assert res["project_filaments"] == 2 and res["filaments"][0]["type"] == "PLA"
    assert job["name"] == "my_bracket"
    args = json.loads((studio.parent / "last_args.json").read_text())
    assert args[args.index("--arrange") + 1] == "1" and "--orient" not in args
    machine_json, process_json = args[args.index("--load-settings") + 1].split(";")
    assert args[-1].endswith("model.stl")
    f = client.get(f"/api/printer/jobs/{job['id']}/file")
    assert f.status_code == 200 and zipfile.ZipFile(__import__("io").BytesIO(f.content)).namelist()
    assert client.get(f"/api/printer/jobs/{job['id']}/thumb").content == b"\x89PNG fake"
    assert any(j["id"] == job["id"] for j in client.get("/api/printer/jobs").json()["jobs"])


def test_slice_a_step_as_separate_bodies(studio, tmp_path):
    from build123d import Box, Compound, Pos, export_step
    step = tmp_path / "two.step"
    export_step(Compound(children=[Box(20, 20, 10), Pos(40, 0, 0) * Box(10, 10, 30)]), str(step))
    r = client.post("/api/printer/slice", data=slice_form(orient="1"), files={"file": ("two.step", step.read_bytes(), "model/step")})
    job = wait_for(r.json()["job"]["id"])
    assert job["state"] == "sliced", job
    args = json.loads((studio.parent / "last_args.json").read_text())
    assert args[-1].endswith("model.3mf") and "--orient" in args
    with zipfile.ZipFile(args[-1]) as z:
        model = z.read("3D/3dmodel.model").decode()
    assert model.count("<object ") >= 2


def test_a_failed_slice_keeps_the_log(studio):
    r = client.post("/api/printer/slice", data=slice_form(), files={"file": ("bad.stl", cube_stl(text=b"FAIL"), "model/stl")})
    job = wait_for(r.json()["job"]["id"])
    assert job["state"] == "failed" and "returned 3" in job["message"] and "model is broken" in job["log"]


def test_slice_needs_exactly_one_model(studio):
    assert client.post("/api/printer/slice", data=slice_form()).status_code == 400
    r = client.post("/api/printer/slice", data=slice_form(onshape_url="https://cad.onshape.com/documents/nope"))
    assert r.status_code == 400
    r = client.post("/api/printer/slice", data=slice_form(), files={"file": ("notes.txt", b"hello", "text/plain")})
    job = wait_for(r.json()["job"]["id"])
    assert job["state"] == "failed" and "STL, 3MF, OBJ or STEP" in job["message"]


def test_unknown_jobs_are_404(studio):
    assert client.get("/api/printer/jobs/../../etc").status_code == 404
    assert client.get("/api/printer/jobs/abcdef1234").status_code == 404


def test_print_command_for_the_h3c():
    result = {"plate": 1, "md5": "ABC", "project_filaments": 2, "filaments": [{"id": 1}]}
    name = "bracket_abc123.gcode.3mf"
    remote, url = printer.remote_layout(name)
    assert (remote, url) == (f"/{name}", f"ftp://{name}")
    cmd = printer.print_command(name, url, result, {1: 3}, {"bed_leveling": True})["print"]
    assert cmd["command"] == "project_file" and cmd["param"] == "Metadata/plate_1.gcode" and cmd["md5"] == "ABC"
    assert cmd["ams_mapping"] == [30, -1]  # dock 3 is tray 30; the project's unused second filament is -1
    assert cmd["ams_mapping2"] == [{"ams_id": 32, "slot_id": 2}, {"ams_id": 255, "slot_id": 255}]
    assert cmd["use_ams"] is True and cmd["bed_leveling"] == 1 and cmd["timelapse"] == 0
    with pytest.raises(ValueError):
        printer.print_command(name, url, result, {1: 0}, {})  # the H3C has no external spool here
    with pytest.raises(ValueError):
        printer.print_command(name, url, result, {}, {})


def test_other_models_take_files_their_own_way(monkeypatch):
    monkeypatch.setenv("BAMBU_MODEL", "x1")
    assert printer.remote_layout("a.gcode.3mf") == ("/cache/a.gcode.3mf", "file:///sdcard/cache/a.gcode.3mf")
    result = {"plate": 1, "md5": "", "project_filaments": 1, "filaments": [{"id": 1}]}
    cmd = printer.print_command("a.gcode.3mf", "u", result, {1: 0}, {})["print"]
    assert cmd["ams_mapping"] == [254] and cmd["use_ams"] is False and "ams_mapping2" not in cmd
    monkeypatch.setenv("BAMBU_MODEL", "h2")
    assert printer.remote_layout("a.gcode.3mf") == ("/a.gcode.3mf", "ftp:///a.gcode.3mf")
    cmd = printer.print_command("a.gcode.3mf", "u", result, {1: 6}, {})["print"]
    assert cmd["ams_mapping"] == [5] and cmd["ams_mapping2"] == [{"ams_id": 1, "slot_id": 1}]


def test_printer_calls_need_the_printer_set_up_and_the_pin(studio, monkeypatch, no_wait):
    assert client.get("/api/printer/status").status_code == 403
    for k, v in {"BAMBU_HOST": "10.0.0.9", "BAMBU_SERIAL": "31B00A", "BAMBU_ACCESS_CODE": "12345678"}.items():
        monkeypatch.setenv(k, v)
    assert client.get("/api/printer/status").status_code == 403  # no PIN set: the page never touches the printer
    monkeypatch.setenv("BAMBU_PRINT_PIN", "246810")
    r = client.get("/api/printer/status", headers={"X-Printer-Pin": "246810"})
    assert r.status_code == 403 and "Developer Mode" in r.json()["error"]  # on the cloud: copying only
    monkeypatch.setenv("BAMBU_DEVELOPER_MODE", "1")
    assert client.get("/api/printer/status", headers={"X-Printer-Pin": "nope"}).status_code == 401
    assert client.post("/api/printer/pin", headers={"X-Printer-Pin": "246810"}).json() == {"ok": True}
    monkeypatch.setattr(printer, "_session", lambda **kw: {"gcode_state": "RUNNING", "mc_percent": 40, "mc_remaining_time": 75,
                                                            "subtask_name": "bracket", "layer_num": 20, "total_layer_num": 90})
    s = client.get("/api/printer/status", headers={"X-Printer-Pin": "246810"}).json()
    assert s["state"] == "RUNNING" and s["percent"] == 40 and s["can_print"] is False


def test_send_a_sliced_job(studio, monkeypatch, no_wait):
    for k, v in {"BAMBU_HOST": "10.0.0.9", "BAMBU_SERIAL": "31B00A", "BAMBU_ACCESS_CODE": "12345678", "BAMBU_PRINT_PIN": "2468",
                 "BAMBU_DEVELOPER_MODE": "1"}.items():
        monkeypatch.setenv(k, v)
    r = client.post("/api/printer/slice", data=slice_form(name="bracket"), files={"file": ("b.stl", cube_stl(), "model/stl")})
    job = wait_for(r.json()["job"]["id"])
    sent, uploads, state = [], [], {"gcode_state": "IDLE"}

    def fake_session(publish=None, want_report=True, wait=10.0):
        sent.extend(publish or [])
        if publish:
            state["gcode_state"] = "PREPARE"
        return dict(state)
    monkeypatch.setattr(printer, "_session", fake_session)
    monkeypatch.setattr(printer, "upload", lambda remote, data: uploads.append((remote, len(data))))
    pin = {"X-Printer-Pin": "2468"}
    url = f"/api/printer/jobs/{job['id']}/print"
    r = client.post(url, json={"slots": {"1": 2}}, headers=pin)
    assert r.status_code == 400 and "clear" in r.json()["error"] and not uploads
    r = client.post(url, json={"slots": {"1": 2}, "plate_clear": True}, headers=pin)
    assert r.status_code == 200, r.text
    assert uploads[0][0].startswith("/bracket_") and uploads[0][0].endswith(".gcode.3mf")
    assert sent[0]["print"]["ams_mapping"] == [29, -1] and sent[0]["print"]["url"] == "ftp://" + uploads[0][0][1:]
    assert r.json()["printer"]["state"] == "PREPARE"
    assert client.get(f"/api/printer/jobs/{job['id']}").json()["state"] == "sent"
    # Busy now: a second send is refused before anything is copied.
    r = client.post(url, json={"slots": {"1": 2}, "plate_clear": True}, headers=pin)
    assert r.status_code == 502 and "prepare" in r.json()["error"] and len(uploads) == 1


def test_control_commands(studio, monkeypatch, no_wait):
    for k, v in {"BAMBU_HOST": "10.0.0.9", "BAMBU_SERIAL": "31B00A", "BAMBU_ACCESS_CODE": "12345678", "BAMBU_PRINT_PIN": "2468",
                 "BAMBU_DEVELOPER_MODE": "1"}.items():
        monkeypatch.setenv(k, v)
    sent = []
    monkeypatch.setattr(printer, "_session", lambda publish=None, **kw: sent.extend(publish or []) or {"gcode_state": "PAUSE"})
    pin = {"X-Printer-Pin": "2468"}
    assert client.post("/api/printer/control", json={"action": "pause"}, headers=pin).json()["state"] == "PAUSE"
    assert sent == [{"print": {"sequence_id": "0", "command": "pause", "param": ""}}]
    assert client.post("/api/printer/control", json={"action": "explode"}, headers=pin).status_code == 400


def test_read_sliced_without_slice_info(tmp_path):
    p = tmp_path / "x.gcode.3mf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Metadata/plate_2.gcode", "G28\n")
    r = printer.read_sliced(p)
    assert r["plate"] == 2 and len(r["md5"]) == 32 and r["filaments"][0]["id"] == 1 and not r["thumbnail"]


def test_safe_names():
    assert printer.safe_name("My Part (v2).gcode.3mf") == "My_Part_v2"
    assert printer.safe_name("../../etc/passwd") == "etc_passwd"
    assert printer.safe_name("") == "print"


def test_an_already_sliced_file_skips_slicing(studio, tmp_path):
    p = tmp_path / "two_colour.gcode.3mf"
    info = ('<config><plate><metadata key="index" value="1"/><metadata key="prediction" value="600"/><metadata key="weight" value="5"/>'
            '<filament id="1" type="PLA" color="#FFFFFF" used_g="3"/><filament id="3" type="PLA" color="#000000" used_g="2"/></plate></config>')
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Metadata/plate_1.gcode", "G28\n")
        z.writestr("Metadata/slice_info.config", info)
    (studio.parent / "last_args.json").unlink(missing_ok=True)
    r = client.post("/api/printer/slice", data=slice_form(), files={"file": (p.name, p.read_bytes(), "application/octet-stream")})
    job = wait_for(r.json()["job"]["id"])
    assert job["state"] == "sliced" and job["message"] == "Already sliced"
    assert not (studio.parent / "last_args.json").exists()
    assert [f["id"] for f in job["result"]["filaments"]] == [1, 3]
    cmd = printer.print_command("x.gcode.3mf", "ftp://x.gcode.3mf", job["result"], {1: 1, 3: 9}, {})["print"]
    assert cmd["ams_mapping"] == [28, -1, 36]


def test_copy_only_on_the_cloud(studio, monkeypatch, no_wait):
    """Without Developer Mode the page copies the sliced file to the printer and touches nothing else."""
    for k, v in {"BAMBU_HOST": "10.0.0.9", "BAMBU_ACCESS_CODE": "12345678", "BAMBU_PRINT_PIN": "2468"}.items():
        monkeypatch.setenv(k, v)
    info = client.get("/api/printer/info").json()["printer"]
    assert info["copy"] is True and info["control"] is False and info["developer_mode"] is False
    r = client.post("/api/printer/slice", data=slice_form(name="hook"), files={"file": ("h.stl", cube_stl(), "model/stl")})
    job = wait_for(r.json()["job"]["id"])
    uploads = []
    monkeypatch.setattr(printer, "upload", lambda remote, data: uploads.append(remote))
    monkeypatch.setattr(printer, "_session", lambda **kw: pytest.fail("no MQTT on the cloud"))
    url = f"/api/printer/jobs/{job['id']}/copy"
    assert client.post(url, headers={"X-Printer-Pin": "nope"}).status_code == 401
    r = client.post(url, headers={"X-Printer-Pin": "2468"})
    assert r.status_code == 200, r.text
    assert uploads == [r.json()["where"]] and r.json()["where"].startswith("/hook_")
    assert client.get(f"/api/printer/jobs/{job['id']}").json()["copied"]["file"] == r.json()["copied"]
    r = client.post(f"/api/printer/jobs/{job['id']}/print", json={"slots": {"1": 1}, "plate_clear": True}, headers={"X-Printer-Pin": "2468"})
    assert r.status_code == 403 and not uploads[1:]


def test_a_refused_copy_says_why(studio, monkeypatch):
    monkeypatch.setenv("BAMBU_HOST", "127.0.0.1")
    monkeypatch.setenv("BAMBU_ACCESS_CODE", "x")

    class Refusing(printer._ImplicitFTPS):
        def connect(self, *a, **kw):
            raise ConnectionRefusedError("refused")
    monkeypatch.setattr(printer, "_ImplicitFTPS", Refusing)
    with pytest.raises(printer.PrinterError, match="Developer Mode is the way"):
        printer.upload("/a.gcode.3mf", b"x")
