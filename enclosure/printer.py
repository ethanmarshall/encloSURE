"""Slice with the Bambu Studio on this computer and send the job to a Bambu Lab printer on the home network.

The page's Printer tab uses this: a model (an upload, an Onshape Part Studio or the print plate) is sliced
by Bambu Studio's command line into a .gcode.3mf and copied to the printer's storage over FTPS, to start
from Bambu Handy. With the printer in LAN Only mode with Developer Mode on (BAMBU_DEVELOPER_MODE=1) the page
also starts it with an MQTT command, and shows status, pause, resume, stop and a camera snapshot.

Settings (environment, or ~/EncloSURE/.env on the Mac):

  BAMBU_HOST          the printer's address on your network, e.g. 192.168.1.50
  BAMBU_ACCESS_CODE   its LAN access code (printer screen: Settings > Network / LAN Only)
  BAMBU_DEVELOPER_MODE  1 only if the printer is in LAN Only mode with Developer Mode on (no cloud, no
                      Bambu Handy). Then the page starts, pauses and stops prints itself. Left off, the
                      printer keeps the cloud and the page copies sliced files to it to start from Handy.
  BAMBU_SERIAL        its serial number (printer screen: Settings > Device), for Developer Mode
  BAMBU_MODEL         h3c (default), h2 (H2D, H2S, H2C), x1 (X1, P1), a1 or p2s: how it takes files
  BAMBU_PRINT_PIN     the PIN the page asks for before it starts, pauses, stops or watches a print.
                      Without it the page can still slice, but never touches the printer.
  BAMBU_STUDIO        Bambu Studio's program, if it is not in /Applications
  ENCLOSURE_PRINT_DIR where slice jobs are kept (a week, 30 at most)

Jobs are folders with a job.json, so every server worker sees the same jobs.
"""

from __future__ import annotations

import contextlib
import ftplib
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from . import bambu_slice

MODELS = {
    "h3c": "Bambu Lab H3C",
    "h2": "Bambu Lab H2D / H2S / H2C",
    "x1": "Bambu Lab X1 / P1",
    "a1": "Bambu Lab A1 / A1 mini",
    "p2s": "Bambu Lab P2S",
}
# The Bambu Studio machine preset each model slices with by default (its 0.4 mm nozzle).
DEFAULT_MACHINE = {"h3c": "Bambu Lab H3C 0.4 nozzle", "h2": "Bambu Lab H2D 0.4 nozzle", "x1": "Bambu Lab X1 Carbon 0.4 nozzle",
                   "a1": "Bambu Lab A1 0.4 nozzle", "p2s": "Bambu Lab P2S 0.4 nozzle"}
DEFAULT_PROCESS = "0.20mm Standard"
DEFAULT_FILAMENT = "Bambu PLA Basic"
H3C_FIRST_TRAY, H3C_DOCKS, H3C_RACK = 28, 9, 32  # the H3C's filament rack: docks 0-8 are trays 28-36 of unit 32
UPLOADS = {".stl", ".3mf", ".obj", ".step", ".stp"}
MAX_UPLOAD = 200 * 1024 * 1024
KEEP_DAYS, KEEP_JOBS = 7, 30
READY = {"IDLE", "FINISH", "FAILED"}  # states a new print may start from


class PrinterError(RuntimeError):
    """Something the printer, or the way to it, refused; the message says what."""


# ---------- settings ----------

def model() -> str:
    m = (os.environ.get("BAMBU_MODEL") or "h3c").strip().lower()
    return m if m in MODELS else "h3c"


def configured() -> bool:
    """Enough to copy files to the printer: its address and access code."""
    return all(os.environ.get(k) for k in ("BAMBU_HOST", "BAMBU_ACCESS_CODE"))


def developer_mode() -> bool:
    """BAMBU_DEVELOPER_MODE=1 says the printer is in LAN Only mode with Developer Mode on, so the page may
    start, pause and stop prints and read its status. Without it the printer stays on Bambu's cloud and the
    page only copies sliced files to it: you start them from Bambu Handy."""
    return (os.environ.get("BAMBU_DEVELOPER_MODE") or "").strip().lower() in ("1", "true", "yes", "on")


def copy_enabled() -> bool:
    """The page may copy a sliced file to the printer: printer set up and a PIN to guard it."""
    return configured() and bool(os.environ.get("BAMBU_PRINT_PIN"))


def control_enabled() -> bool:
    """The page may start, pause, stop and watch prints: all of the above, Developer Mode, and the serial."""
    return copy_enabled() and developer_mode() and bool(os.environ.get("BAMBU_SERIAL"))


def pin_ok(given: str | None) -> bool:
    want = os.environ.get("BAMBU_PRINT_PIN") or ""
    return bool(want) and secrets.compare_digest((given or "").encode(), want.encode())


def jobs_root() -> Path:
    default = Path.home() / "Library" / "Application Support" / "EncloSURE" / "printer" if Path.home().joinpath("Library").is_dir() \
        else Path(os.environ.get("TMPDIR", "/tmp")) / "enclosure-printer"
    root = Path(os.environ.get("ENCLOSURE_PRINT_DIR") or default)
    root.mkdir(parents=True, exist_ok=True)
    return root


# ---------- Bambu Studio presets ----------

def _user_dirs() -> list[Path]:
    """Bambu Studio's folders of your own presets (one per signed-in account, plus 'default')."""
    base = Path.home() / "Library" / "Application Support" / "BambuStudio" / "user"
    if os.environ.get("BAMBU_USER_PRESETS"):
        base = Path(os.environ["BAMBU_USER_PRESETS"])
    return [d for d in sorted(base.iterdir()) if d.is_dir()] if base.is_dir() else []


def _index(kind: str) -> dict[str, tuple[Path, str]]:
    """Every preset of a kind (machine, process, filament) by name: (its file, 'system' or 'user')."""
    _, profiles = bambu_slice.find_studio()
    out: dict[str, tuple[Path, str]] = {}
    if profiles:
        for f in (profiles / kind).glob("*.json"):
            out[f.stem] = (f, "system")
    for d in _user_dirs():
        for f in (d / kind).glob("*.json"):
            try:
                name = json.loads(f.read_text(encoding="utf-8")).get("name") or f.stem
            except (OSError, ValueError):
                continue
            out[name] = (f, "user")
    return out


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def flatten(kind: str, name: str, index: dict | None = None, _seen=None) -> dict:
    """One preset whole: what it inherits and includes, then its own values on top. Works for your own
    presets (which inherit from Bambu's) as well as Bambu's."""
    index = index if index is not None else _index(kind)
    _seen = _seen or set()
    if name in _seen:
        raise ValueError(f"the {kind} preset '{name}' inherits from itself")
    _seen.add(name)
    if name not in index:
        raise ValueError(f"Bambu Studio has no {kind} preset named '{name}'")
    own = _load(index[name][0])
    out: dict = {}
    if own.get("inherits"):
        out.update(flatten(kind, own["inherits"], index, _seen))
    for inc in own.get("include") or []:
        out.update(flatten(kind, inc, index, _seen))
    out.update(own)
    return out


def complete(kind: str, name: str) -> dict:
    full = flatten(kind, name)
    for k in ("include", "instantiation", "base_id", "setting_id", "updated_time", "user_id"):
        full.pop(k, None)
    full["inherits"] = ""
    full["name"] = name
    full["from"] = "system"
    return full


def _fits(preset: dict, machine: str) -> bool:
    printers = preset.get("compatible_printers")
    if isinstance(printers, str):
        printers = [p.strip().strip('"') for p in printers.split(";") if p.strip()]
    return not printers or machine in printers


def presets(machine: str | None = None) -> dict:
    """The machines, and the processes and filaments that suit the chosen machine, for the page."""
    machine = machine or os.environ.get("BAMBU_MACHINE") or DEFAULT_MACHINE[model()]
    out = {"machine": machine, "machines": [], "processes": [], "filaments": []}
    for kind, key in (("machine", "machines"), ("process", "processes"), ("filament", "filaments")):
        idx = _index(kind)
        for name, (path, src) in sorted(idx.items()):
            own = _load(path)
            if src == "system" and str(own.get("instantiation", "true")).lower() != "true":
                continue  # a template the app never shows
            if kind == "machine":
                out[key].append({"name": name, "mine": src == "user"})
                continue
            try:
                whole = flatten(kind, name, idx) if src == "user" else own
            except ValueError:
                continue
            if _fits(whole, machine):
                out[key].append({"name": name, "mine": src == "user"})
    proc = [p["name"] for p in out["processes"]]
    fil = [f["name"] for f in out["filaments"]]
    out["default_process"] = next((p for p in proc if p.startswith(DEFAULT_PROCESS)), proc[0] if proc else "")
    out["default_filament"] = next((f for f in fil if f.startswith(DEFAULT_FILAMENT)), fil[0] if fil else "")
    return out


# ---------- jobs ----------

def _job_dir(job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-z]{6,40}", job_id or ""):
        raise ValueError("no such job")
    d = jobs_root() / job_id
    if not (d / "job.json").exists():
        raise ValueError("no such job")
    return d


def read_job(job_id: str) -> dict:
    d = _job_dir(job_id)
    return json.loads((d / "job.json").read_text(encoding="utf-8"))


def _save(d: Path, job: dict) -> dict:
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, indent=1), encoding="utf-8")
    tmp.replace(d / "job.json")
    return job


def _update(d: Path, **fields) -> dict:
    job = json.loads((d / "job.json").read_text(encoding="utf-8"))
    job.update(fields)
    return _save(d, job)


def list_jobs() -> list[dict]:
    out = []
    for d in jobs_root().iterdir():
        try:
            out.append(json.loads((d / "job.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda j: -j.get("created", 0))


def _tidy() -> None:
    """Drop jobs over a week old, and all but the newest 30."""
    jobs = list_jobs()
    old = time.time() - KEEP_DAYS * 86400
    for n, j in enumerate(jobs):
        if n >= KEEP_JOBS or j.get("created", 0) < old:
            shutil.rmtree(jobs_root() / j["id"], ignore_errors=True)


def safe_name(name: str, fallback: str = "print") -> str:
    """A file name the printer's storage and the page both take: letters, digits, _ and -."""
    stem = re.sub(r"\.(gcode\.)?3mf$|\.(stl|obj|step|stp)$", "", str(name or ""), flags=re.I)
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")
    return s[:50] or fallback


def new_job(name: str, source: str, settings: dict) -> tuple[str, Path]:
    _tidy()
    job_id = time.strftime("%Y%m%d%H%M%S").lower() + secrets.token_hex(3)
    d = jobs_root() / job_id
    d.mkdir(parents=True)
    _save(d, {"id": job_id, "name": safe_name(name), "source": source, "settings": settings, "state": "preparing",
              "message": "Getting the model ready", "created": time.time(), "result": None, "log": ""})
    return job_id, d


@contextlib.contextmanager
def _file_lock(name: str):
    """One at a time across every server worker (they are separate processes)."""
    import fcntl
    with open(jobs_root() / f"{name}.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def start(job_id: str, d: Path, make_input) -> None:
    """Run a job in the background: make_input(folder) writes the model and returns its path; then it is sliced."""
    def run():
        try:
            src = make_input(d)
            if src.name.endswith(".gcode.3mf"):  # already sliced (in Bambu Studio): ready to send as it is
                result = read_sliced(src)
                result["file"] = src.name
                _update(d, state="sliced", message="Already sliced", result=result)
                return
            _update(d, state="queued", message="Waiting for Bambu Studio")
            with _file_lock("slice"):
                _update(d, state="slicing", message="Bambu Studio is slicing")
                result = slice_file(src, d, read_job(job_id)["settings"])
            _update(d, state="sliced", message="Sliced", result=result)
        except Exception as e:  # noqa: BLE001 the job records why, for the page
            log = getattr(e, "log", "")
            _update(d, state="failed", message=str(e) or e.__class__.__name__, log=log[-6000:])
    threading.Thread(target=run, daemon=True, name=f"slice-{job_id}").start()


# ---------- making the slicer's input ----------

def step_to_3mf(step_path: Path, out: Path, bed: tuple[float, float]) -> dict:
    """A STEP (from Onshape or an upload) as a 3MF with each body its own object, standing as modelled
    (Onshape's Z is up), laid out on the bed. Bambu Studio reads this the same everywhere."""
    from build123d import import_step

    from . import plate
    shape = import_step(str(step_path))
    solids = list(shape.solids())
    if not solids:
        raise ValueError("the model has no solid bodies to print")
    if len(solids) > 80:
        raise ValueError(f"the model has {len(solids)} bodies: 80 at most on one plate")
    laid = plate.make([(f"part_{n}", s) for n, s in enumerate(solids, 1)], bed)
    plate.export_3mf(laid["plates"][0], out)
    left = sum(len(p) for p in laid["plates"][1:])
    notes = list(laid["checks"])
    if left:
        notes.append(f"{left} bod{'y' if left == 1 else 'ies'} didn't fit on one plate and {'was' if left == 1 else 'were'} left off")
    return {"bodies": len(solids), "notes": notes}


def model_input(d: Path, filename: str, data: bytes, bed: tuple[float, float]) -> Path:
    """Save an uploaded model; a STEP is turned into a 3MF first."""
    ext = "".join(Path(filename.lower()).suffixes[-1:])
    if ext not in UPLOADS:
        raise ValueError("upload an STL, 3MF, OBJ or STEP file")
    if not data:
        raise ValueError("the file is empty")
    if len(data) > MAX_UPLOAD:
        raise ValueError("that file is over 200 MB")
    if filename.lower().endswith(".gcode.3mf"):
        out = d / f"{safe_name(read_job(d.name)['name'])}.gcode.3mf"
        out.write_bytes(data)
        try:
            read_sliced(out)
        except (zipfile.BadZipFile, KeyError, RuntimeError):
            raise ValueError("that .gcode.3mf has no sliced plate in it") from None
        return out
    if ext in (".step", ".stp"):
        src = d / "model.step"
        src.write_bytes(data)
        out = d / "model.3mf"
        info = step_to_3mf(src, out, bed)
        if info["notes"]:
            _update(d, notes=info["notes"])
        return out
    out = d / f"model{ext}"
    out.write_bytes(data)
    return out


# ---------- slicing ----------

def bed_of(machine: dict) -> tuple[float, float]:
    """The bed's size from a flattened machine preset's printable_area ('0x0', '330x0', ...)."""
    try:
        pts = [tuple(float(v) for v in p.split("x")) for p in machine.get("printable_area") or []]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (max(xs) - min(xs), max(ys) - min(ys))
    except (ValueError, AttributeError, IndexError):
        return (250.0, 250.0)


def machine_bed(name: str) -> tuple[float, float]:
    try:
        return bed_of(flatten("machine", name))
    except ValueError:
        return (250.0, 250.0)


def slice_file(src: Path, d: Path, settings: dict) -> dict:
    exe, _ = bambu_slice.find_studio()
    if not exe:
        raise RuntimeError("Bambu Studio isn't installed on this computer (or set BAMBU_STUDIO to its program)")
    work = d / "_presets"
    work.mkdir(exist_ok=True)
    files = {}
    for kind in ("machine", "process", "filament"):
        name = settings.get(kind)
        if not name:
            raise ValueError(f"pick a {kind} preset")
        files[kind] = work / f"{kind}.json"
        files[kind].write_text(json.dumps(complete(kind, name), indent=1), encoding="utf-8")
    out = d / f"{safe_name(read_job(d.name)['name'])}.gcode.3mf"
    cmd = [str(exe)]
    if settings.get("orient"):
        cmd.append("--orient")
    cmd += ["--arrange", "1", "--load-settings", f"{files['machine']};{files['process']}", "--load-filaments", str(files["filament"]),
            "--slice", "0", "--outputdir", str(d), "--export-3mf", out.name, str(src)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(d))
    except subprocess.TimeoutExpired:
        raise RuntimeError("Bambu Studio took over 30 minutes and was stopped") from None
    shutil.rmtree(work, ignore_errors=True)
    log = (r.stdout or "") + "\n" + (r.stderr or "")
    (d / "slice_log.txt").write_text(log, encoding="utf-8")
    if r.returncode != 0 or not out.exists():
        err = RuntimeError(f"Bambu Studio couldn't slice it (it returned {r.returncode}); its log is with the job")
        err.log = log  # type: ignore[attr-defined]
        raise err
    info = read_sliced(out)
    info["file"] = out.name
    return info


def read_sliced(path: Path) -> dict:
    """Time, grams, filaments and the plate picture from a sliced .gcode.3mf."""
    out = {"seconds": 0, "grams": 0.0, "filaments": [], "plate": 1, "project_filaments": 1, "thumbnail": False, "md5": ""}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        plates = sorted(int(m.group(1)) for n in names if (m := re.fullmatch(r"Metadata/plate_(\d+)\.gcode", n)))
        if not plates:
            raise RuntimeError("the sliced file has no G-code in it")
        out["plate"] = plates[0]
        if len(plates) > 1:
            out["note"] = f"{len(plates)} plates were sliced; plate {plates[0]} is the one sent to the printer"
        gpath = f"Metadata/plate_{out['plate']}.gcode"
        md5f = gpath + ".md5"
        out["md5"] = (z.read(md5f).decode().strip().upper() if md5f in names else hashlib.md5(z.read(gpath)).hexdigest().upper())
        out["thumbnail"] = f"Metadata/plate_{out['plate']}.png" in names
        if "Metadata/slice_info.config" in names:
            root = ET.fromstring(z.read("Metadata/slice_info.config"))
            for p in root.iter("plate"):
                meta = {m.get("key"): m.get("value") for m in p.findall("metadata")}
                if meta.get("index") and int(meta["index"]) != out["plate"]:
                    continue
                out["seconds"] = int(float(meta.get("prediction") or 0))
                out["grams"] = round(float(meta.get("weight") or 0), 1)
                for f in p.findall("filament"):
                    out["filaments"].append({"id": int(f.get("id") or 1), "type": f.get("type") or "", "color": f.get("color") or "",
                                             "grams": round(float(f.get("used_g") or 0), 1), "meters": round(float(f.get("used_m") or 0), 2)})
                break
        if "Metadata/project_settings.config" in names:
            try:
                ps = json.loads(z.read("Metadata/project_settings.config"))
                out["project_filaments"] = max(1, len(ps.get("filament_colour") or ps.get("filament_settings_id") or [1]))
            except ValueError:
                pass
    if not out["filaments"]:
        out["filaments"] = [{"id": 1, "type": "", "color": "", "grams": out["grams"], "meters": 0}]
    return out


def thumbnail(job: dict) -> bytes:
    d = _job_dir(job["id"])
    with zipfile.ZipFile(d / job["result"]["file"]) as z:
        return z.read(f"Metadata/plate_{job['result']['plate']}.png")


def sliced_path(job: dict) -> Path:
    if job.get("state") not in ("sliced", "sent") or not job.get("result"):
        raise ValueError("that job isn't sliced yet")
    return _job_dir(job["id"]) / job["result"]["file"]


# ---------- the printer: FTPS for the file ----------

def _tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # the printer's certificate is its own, signed by Bambu
    return ctx


class _ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS the way the printer speaks it: TLS from the first byte on port 990, and every data connection
    reusing the control connection's TLS session (it refuses one that doesn't)."""

    def __init__(self):
        super().__init__(context=_tls(), timeout=60)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size

    def put(self, remote: str, data: bytes) -> None:
        """STOR without the TLS shutdown handshake at the end, which the printer doesn't answer."""
        self.voidcmd("TYPE I")
        conn = self.transfercmd(f"STOR {remote}")
        try:
            view = memoryview(data)
            for i in range(0, len(view), 64 * 1024):
                conn.sendall(view[i:i + 64 * 1024])
        finally:
            conn.close()
        self.voidresp()


def upload(remote: str, data: bytes) -> None:
    ftp = _ImplicitFTPS()
    try:
        ftp.connect(os.environ["BAMBU_HOST"], 990)
        ftp.login("bblp", os.environ["BAMBU_ACCESS_CODE"])
        ftp.prot_p()
        ftp.put(remote, data)
    except (OSError, ftplib.Error, EOFError) as e:
        hint = "" if developer_mode() else (" With the printer on the cloud, its firmware may refuse outside file copies;"
                                            " if so, Developer Mode is the way")
        raise PrinterError(f"couldn't copy the file to the printer: {e}. Is it on, and are BAMBU_HOST and "
                           f"BAMBU_ACCESS_CODE right?{hint}") from None
    finally:
        with contextlib.suppress(Exception):
            ftp.close()


# ---------- the printer: MQTT for commands and status ----------

def _mqtt_client():
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        raise PrinterError("the server is missing paho-mqtt: run macmini/update.sh --force") from None
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"enclosure-{secrets.token_hex(4)}", protocol=mqtt.MQTTv311)
    c.username_pw_set("bblp", os.environ["BAMBU_ACCESS_CODE"])
    c.tls_set_context(_tls())
    c.tls_insecure_set(True)
    return c


def _session(publish: list[dict] | None = None, want_report: bool = True, wait: float = 10.0) -> dict:
    """Connect, send any commands, and (when asked) gather the printer's full report. Returns the report's
    'print' section merged over pushes (empty if it didn't answer in time)."""
    serial = os.environ["BAMBU_SERIAL"]
    c = _mqtt_client()
    got: dict = {}
    full = threading.Event()
    connected = threading.Event()
    failed: list[str] = []

    def on_connect(client, userdata, flags, rc, props=None):
        if getattr(rc, "is_failure", False) or (isinstance(rc, int) and rc != 0):
            failed.append(str(rc))
            connected.set()
            return
        client.subscribe(f"device/{serial}/report")
        connected.set()

    def on_message(client, userdata, msg):
        try:
            body = json.loads(msg.payload.decode("utf-8", "replace"))
        except ValueError:
            return
        p = body.get("print")
        if isinstance(p, dict):
            got.update(p)
            if "gcode_state" in p:
                full.set()

    c.on_connect, c.on_message = on_connect, on_message
    try:
        c.connect(os.environ["BAMBU_HOST"], 8883, keepalive=30)
    except (OSError, ssl.SSLError) as e:
        raise PrinterError(f"couldn't reach the printer at {os.environ['BAMBU_HOST']}: {e}") from None
    c.loop_start()
    try:
        if not connected.wait(10):
            raise PrinterError("the printer didn't answer: is it on and in LAN mode with Developer Mode on?")
        if failed:
            raise PrinterError(f"the printer refused the connection ({failed[0]}): check BAMBU_ACCESS_CODE and BAMBU_SERIAL")
        topic = f"device/{serial}/request"
        if want_report:
            c.publish(topic, json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}), qos=0)
            full.wait(wait)
        for cmd in publish or []:
            info = c.publish(topic, json.dumps(cmd), qos=1)
            info.wait_for_publish(10)
        if publish:
            time.sleep(1.5)  # let the printer's answer arrive
    finally:
        c.loop_stop()
        with contextlib.suppress(Exception):
            c.disconnect()
    return got


def describe(report: dict) -> dict:
    """The printer's report, as the page shows it."""
    if not report:
        return {"online": False, "state": "OFFLINE"}
    state = str(report.get("gcode_state") or "UNKNOWN").upper()
    out = {"online": True, "state": state, "percent": report.get("mc_percent"), "minutes_left": report.get("mc_remaining_time"),
           "job": report.get("subtask_name") or "", "layer": report.get("layer_num"), "layers": report.get("total_layer_num"),
           "nozzle": report.get("nozzle_temper"), "bed": report.get("bed_temper"), "chamber": report.get("chamber_temper"),
           "errors": [h for h in report.get("hms") or [] if isinstance(h, dict)], "can_print": state in READY}
    if out["nozzle"] is None and isinstance(report.get("device"), dict):  # H2 family reports per extruder
        with contextlib.suppress(Exception):
            ext = report["device"]["extruder"]["info"][0]
            out["nozzle"] = ext.get("temp")
    return out


def status() -> dict:
    return describe(_session())


def remote_layout(name: str) -> tuple[str, str]:
    """(where the file goes on the printer, the URL the print command names), by model."""
    m = model()
    if m == "h3c":
        return f"/{name}", f"ftp://{name}"
    if m in ("h2",):
        return f"/{name}", f"ftp:///{name}"
    if m == "p2s":
        return f"/cache/{name}", f"ftp:///cache/{name}"
    if m == "a1":
        return f"/{name}", f"file:///sdcard/{name}"
    return f"/cache/{name}", f"file:///sdcard/cache/{name}"


def tray_value(slot: int) -> int:
    """The tray number the printer wants for the page's 'filament slot' (1-based): the H3C's docks are
    28-36; other printers' AMS trays are 0-15 (AMS 1 is 1-4, AMS 2 is 5-8, ...); 0 is the external spool."""
    if model() == "h3c":
        if not 1 <= slot <= H3C_DOCKS:
            raise ValueError(f"pick a filament dock from 1 to {H3C_DOCKS}")
        return H3C_FIRST_TRAY + slot - 1
    if slot == 0:
        return 254
    if not 1 <= slot <= 16:
        raise ValueError("pick an AMS slot from 1 to 16, or the external spool")
    return slot - 1


def _mapping2(v: int) -> dict:
    if v < 0:
        return {"ams_id": 255, "slot_id": 255}
    if model() == "h3c":
        return {"ams_id": H3C_RACK, "slot_id": v - H3C_FIRST_TRAY}
    if v == 254:
        return {"ams_id": 254, "slot_id": 254}
    return {"ams_id": v // 4, "slot_id": v % 4}


def print_command(name: str, url: str, result: dict, slots: dict[int, int], opts: dict) -> dict:
    """The MQTT project_file command that starts the sliced plate. *slots* maps each filament the plate
    uses (its number in the slicer, from 1) to the printer's slot (from 1; 0 is the external spool)."""
    used = sorted({f["id"] for f in result["filaments"]})
    length = max([result.get("project_filaments", 1)] + used)
    mapping = [-1] * length
    for fid in used:
        if fid not in slots:
            raise ValueError(f"say which slot filament {fid} comes from")
        mapping[fid - 1] = tray_value(slots[fid])
    external = all(mapping[f - 1] == 254 for f in used)
    m = model()
    b = (lambda v: int(bool(v))) if m in ("h3c", "h2", "p2s") else (lambda v: bool(v))
    sub = str(int(time.time()) & 0x7FFFFFFF)
    cmd = {"print": {
        "sequence_id": "0", "command": "project_file", "param": f"Metadata/plate_{result['plate']}.gcode",
        "url": url, "file": name, "md5": result.get("md5", ""), "subtask_name": name.replace(".gcode.3mf", ""),
        "bed_type": "auto", "timelapse": b(opts.get("timelapse")), "bed_leveling": b(opts.get("bed_leveling", True)),
        "flow_cali": b(opts.get("flow_cali")), "vibration_cali": b(opts.get("vibration_cali")), "layer_inspect": b(opts.get("layer_inspect")),
        "use_ams": not external, "ams_mapping": mapping, "profile_id": "0",
        "project_id": sub if m in ("h3c", "h2", "p2s") else "0", "subtask_id": sub if m in ("h3c", "h2", "p2s") else "0",
        "task_id": sub if m in ("h3c", "h2", "p2s") else "0"}}
    if m in ("h3c", "h2", "p2s"):
        cmd["print"]["ams_mapping2"] = [_mapping2(v) for v in mapping]
        cmd["print"]["cfg"] = "0"
        cmd["print"]["extrude_cali_flag"] = 0
    return cmd


def copy(job_id: str) -> dict:
    """Copy a sliced job to the printer's storage without starting it (works with the printer on the cloud,
    if its firmware allows the copy): start it from Bambu Handy, under the printer's files."""
    if not copy_enabled():
        raise PrinterError("copying to the printer is off: set BAMBU_HOST, BAMBU_ACCESS_CODE and BAMBU_PRINT_PIN")
    job = read_job(job_id)
    path = sliced_path(job)
    d = _job_dir(job_id)
    name = f"{safe_name(job['name'])}_{job_id[-6:]}.gcode.3mf"
    remote, _ = remote_layout(name)
    with _file_lock("printer"):
        upload(remote, path.read_bytes())
    _update(d, copied={"at": time.time(), "file": name})
    return {"copied": name, "where": remote}


def send(job_id: str, slots: dict[int, int], opts: dict) -> dict:
    """Upload a sliced job and start it, if the printer is idle and the plate was confirmed clear."""
    if not control_enabled():
        raise PrinterError("printing from the page needs Developer Mode (BAMBU_DEVELOPER_MODE=1) and BAMBU_SERIAL")
    if not opts.get("plate_clear"):
        raise ValueError("confirm the build plate is clear first")
    job = read_job(job_id)
    path = sliced_path(job)
    d = _job_dir(job_id)
    with _file_lock("printer"):
        before = describe(_session())
        if not before["online"]:
            raise PrinterError("the printer didn't report in: is it on and in LAN mode with Developer Mode on?")
        if not before["can_print"]:
            raise PrinterError(f"the printer is {before['state'].lower()}, not ready for a new print")
        name = f"{safe_name(job['name'])}_{job_id[-6:]}.gcode.3mf"
        remote, url = remote_layout(name)
        cmd = print_command(name, url, job["result"], slots, opts)  # checks the slots before anything is sent
        _update(d, state="sending", message="Copying it to the printer")
        try:
            upload(remote, path.read_bytes())
            time.sleep(2)  # the printer's storage settles before the command names the file
            after = _session(publish=[cmd], want_report=True, wait=6)
        except Exception:
            _update(d, state="sliced", message="Sliced (the last send failed)")
            raise
        _update(d, state="sent", message="Sent to the printer", sent={"at": time.time(), "file": name, "ams_mapping": cmd["print"]["ams_mapping"]})
    return {"sent": name, "printer": describe(after)}


def control(action: str) -> dict:
    if not control_enabled():
        raise PrinterError("printer control is off on this server")
    commands = {"pause": "pause", "resume": "resume", "stop": "stop"}
    if action not in commands:
        raise ValueError("action: pause, resume or stop")
    with _file_lock("printer"):
        after = _session(publish=[{"print": {"sequence_id": "0", "command": commands[action], "param": ""}}])
    return describe(after)


def camera_jpeg() -> bytes:
    """One frame from the printer's camera. X1, H2 and H3C stream RTSPS on port 322 (needs ffmpeg);
    the P1 and A1 send JPEG frames on port 6000."""
    host, code = os.environ["BAMBU_HOST"], os.environ["BAMBU_ACCESS_CODE"]
    if model() in ("a1", "p2s") or os.environ.get("BAMBU_CAMERA") == "jpeg":
        return _jpeg_port(host, code)
    ff = shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).exists()), None)
    if not ff:
        raise PrinterError("the camera needs ffmpeg on this computer: brew install ffmpeg")
    url = f"rtsps://bblp:{code}@{host}:322/streaming/live/1"
    try:
        r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", url, "-frames:v", "1",
                            "-q:v", "4", "-f", "image2", "-vcodec", "mjpeg", "pipe:1"], capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise PrinterError("the camera didn't send a picture in 20 seconds") from None
    if r.returncode != 0 or not r.stdout:
        raise PrinterError("the camera didn't send a picture (is LAN liveview on in the printer's settings?)")
    return r.stdout


def _jpeg_port(host: str, code: str) -> bytes:
    import struct
    auth = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0") + code.encode().ljust(32, b"\0")
    with socket.create_connection((host, 6000), timeout=10) as raw, _tls().wrap_socket(raw, server_hostname=host) as s:
        s.sendall(auth)
        head = b""
        while len(head) < 16:
            chunk = s.recv(16 - len(head))
            if not chunk:
                raise PrinterError("the camera closed the connection")
            head += chunk
        size = struct.unpack("<I", head[:4])[0]
        if not 0 < size < 5_000_000:
            raise PrinterError("the camera sent something that isn't a picture")
        buf = io.BytesIO()
        while buf.tell() < size:
            chunk = s.recv(min(65536, size - buf.tell()))
            if not chunk:
                break
            buf.write(chunk)
    return buf.getvalue()
