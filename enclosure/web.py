"""EncloSURE in a browser: a form for `enclosure box` with a live 3D preview, downloads as STEP,
STL and/or the Onshape feature, and drilling templates for a bought box.

Run it with `enclosure web` (or `uvicorn enclosure.web:app`) and open http://localhost:8000.
Needs the `web` extras: pip install "enclosure-sure[web]".
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import tempfile
import threading
import zipfile
from dataclasses import asdict, fields
from pathlib import Path

from build123d import Pos, Rot, export_stl
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import box as boxmod
from .presets import GLANDS, PRESETS, resolve

def _load_env_file(path: Path) -> None:
    """Server settings from a .env file beside the code (KEY=VALUE lines, # comments), for the Mac, where
    the background service has no other place to keep them. Real environment variables win."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


_load_env_file(Path(os.environ.get("ENCLOSURE_ENV_FILE") or Path(__file__).resolve().parent.parent / ".env"))

STATIC = Path(__file__).parent / "static"
FIELDS = {f.name for f in fields(boxmod.BoxSpec)}
LISTS = {"cutouts", "vents", "labels", "windows"}
MAX_SIDE = 1000.0  # mm: keeps one request from tying up the server

app = FastAPI(title="EncloSURE")

_STARTED = __import__("time").time()


def _version() -> dict:
    """Which version is running, the commit it came from (where there's a git checkout, as on the Mac), and
    when this server started: the page shows it and tells you when a newer one is up."""
    import re
    import subprocess
    root = Path(__file__).resolve().parent.parent
    ver = ""
    try:
        ver = re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(), re.M).group(1)
    except Exception:  # noqa: BLE001
        try:
            from importlib.metadata import version as _v
            ver = _v("enclosure")
        except Exception:  # noqa: BLE001
            pass
    commit = subject = ""
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%h%x09%s"], capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and "\t" in out.stdout:
            commit, subject = out.stdout.strip().split("\t", 1)
    except Exception:  # noqa: BLE001
        pass
    return {"version": ver, "commit": commit, "subject": subject, "started": _STARTED}


@app.get("/api/version")
def api_version():
    return _version()


@app.middleware("http")
async def _password(request, call_next):
    """With ENCLOSURE_PASSWORD set, every page and call asks for it (any user name)."""
    import os
    import secrets
    want = os.environ.get("ENCLOSURE_PASSWORD")
    if want:
        auth = request.headers.get("authorization", "")
        ok = False
        if auth.lower().startswith("basic "):
            try:
                _, _, given = base64.b64decode(auth[6:]).decode().partition(":")
                ok = secrets.compare_digest(given.encode(), want.encode())
            except (ValueError, UnicodeDecodeError):
                ok = False
        if not ok:
            return Response("EncloSURE needs its password.", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="EncloSURE", charset="UTF-8"'})
    return await call_next(request)


def _num(v, name):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: a number") from None


def _cutout(c) -> dict:
    if isinstance(c, str):
        return {k: v for k, v in asdict(boxmod.Cutout.parse(c)).items() if v is not None}
    d = {"face": boxmod.face_name(str(c.get("face", ""))), "at": [_num(x, "cutout position") for x in c.get("at", [0, 0])]}
    if c.get("preset"):
        d["preset"] = str(c["preset"])
    else:
        d["shape"] = c.get("shape", "round")
        d["size"] = [_num(x, "cutout size") for x in c.get("size", [])]
        if c.get("radius"):
            d["radius"] = _num(c["radius"], "corner radius")
    boxmod.Cutout(**resolve(d)).check()
    return d


def _vent(v) -> dict:
    if isinstance(v, str):
        return boxmod.parse_vent(v)
    d = {"face": boxmod.face_name(str(v.get("face", ""))), "size": [_num(x, "vent size") for x in v.get("size", [])],
         "at": [_num(x, "vent position") for x in v.get("at", [0, 0])]}
    for k in ("slot", "pitch", "cell", "web"):
        if v.get(k) not in (None, ""):
            d[k] = _num(v[k], f"vent {k}")
    if v.get("pattern") in ("slots", "honeycomb"):
        d["pattern"] = v["pattern"]
    return d


def _label(t) -> dict:
    if isinstance(t, str):
        return boxmod.parse_label(t)
    d = {"face": boxmod.face_name(str(t.get("face", ""))), "text": str(t.get("text", "")).strip(),
         "at": [_num(x, "label position") for x in t.get("at", [0, 0])]}
    if not d["text"]:
        raise ValueError("a label needs its text")
    for k in ("size", "depth", "rotate"):
        if t.get(k) not in (None, ""):
            d[k] = _num(t[k], f"label {k}")
    if t.get("bold"):
        d["bold"] = True
    return d


def _items(value) -> list:
    """Rows from the form (a list), or lines in the command line's syntax (a string)."""
    if isinstance(value, list):
        return value
    return [s.strip() for s in (value or "").splitlines() if s.strip()]


def spec_from(body: dict) -> boxmod.BoxSpec:
    """A BoxSpec from the page's form. Cutouts, vents and labels come as rows (dicts) or as lines in
    the command line's syntax (left:usb-c@0,9)."""
    settings = {k: v for k, v in body.items() if k in FIELDS and k not in LISTS and k != "standoffs"}
    spec = boxmod.BoxSpec(**settings)
    so = body.get("standoffs")
    if isinstance(so, list):
        spec.standoffs = [[_num(x, "standoff x"), _num(y, "standoff y")] for x, y in so]
    elif so:
        spec.standoffs = boxmod.standoff_pattern(so)
    spec.cutouts = [_cutout(c) for c in _items(body.get("cutouts"))]
    spec.vents = [_vent(v) for v in _items(body.get("vents"))]
    spec.labels = [_label(t) for t in _items(body.get("labels"))]
    spec.windows = [{"face": boxmod.face_name(str(w.get("face", ""))), "size": [_num(v, "window size") for v in w.get("size", [])],
                     "at": [_num(v, "window position") for v in w.get("at", [0, 0])],
                     "panel": [_num(v, "panel size") for v in w.get("panel", [])], "panel_t": _num(w.get("panel_t", 1.0), "panel thickness"),
                     "print_panel": bool(w.get("print_panel"))}
                    for w in body.get("windows") or []]
    spec.card_slots = [_num(x, "card slot") for x in body.get("card_slots") or []]
    if max(spec.size) > MAX_SIDE:
        raise ValueError(f"each side at most {MAX_SIDE:g} mm here")
    spec.check()
    return spec


def _stl(shape) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "x.stl"
        export_stl(shape, str(p), tolerance=0.05, angular_tolerance=0.3)
        return p.read_bytes()


# ---------- Repeats: the last answers, kept so asking for the same thing again is instant ----------
_KEPT: dict = {}                     # key -> (kind, payload); newest last
_KEPT_MAX, _KEPT_BYTES = 60, 90_000_000


def _key(what: str, body: dict) -> str:
    """One request's identity: what was asked, without the bits that don't change the answer."""
    clean = {k: v for k, v in body.items() if k not in ("page", "seq", "images")}
    return what + hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()


def _kept(key: str):
    hit = _KEPT.get(key)
    if hit is None:
        return None
    _KEPT[key] = _KEPT.pop(key)      # used: now the newest
    kind, payload = hit
    if kind == "json":
        return payload
    data, media, headers = payload
    return Response(data, media_type=media, headers=dict(headers))


def _keep(key: str, answer):
    """Remember an answer (a dict, or a Response with a body) and hand it back."""
    if isinstance(answer, Response):
        entry, size = ("bytes", (answer.body, answer.media_type, {"Content-Disposition": answer.headers.get("content-disposition", "")})), len(answer.body)
    else:
        entry, size = ("json", answer), sum(len(v) for v in answer.values() if isinstance(v, str))
    if size > _KEPT_BYTES // 4:
        return answer
    _KEPT[key] = entry
    _KEPT_SIZE[key] = size
    while len(_KEPT) > _KEPT_MAX or sum(_KEPT_SIZE.get(k, 0) for k in _KEPT) > _KEPT_BYTES:
        old = next(iter(_KEPT))
        _KEPT.pop(old)
        _KEPT_SIZE.pop(old, None)
    return answer


_KEPT_SIZE: dict = {}


def _bad(e: Exception):
    raise HTTPException(status_code=400, detail=str(e)) from None


@app.get("/", response_class=HTMLResponse)
def page():
    return (STATIC / "index.html").read_text()


# Installing the site as an app (Edge or Chrome: the install icon in the address bar).
_APP_FILES = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript",
              "icon-192.png": "image/png", "icon-512.png": "image/png"}


@app.get("/{name}", include_in_schema=False)
def app_file(name: str):
    if name == "quote":
        return RedirectResponse("/quote/")
    if name not in _APP_FILES:
        raise HTTPException(status_code=404, detail="not found")
    return Response((STATIC / name).read_bytes(), media_type=_APP_FILES[name],
                    headers={"Cache-Control": "no-cache"} if name == "sw.js" else {})


# ---- PrintQuote (3D print pricing and quoting) at /quote/ ----
# The Docker image builds PrintQuote (a static web app) and points PRINTQUOTE_DIST at it.
_PRINTQUOTE = Path(os.environ.get("PRINTQUOTE_DIST", "/app/printquote"))
_SLICE_LOCK = threading.Lock()  # one slicer run at a time: they are heavy on a small server


@app.get("/api/slice/info")
def slice_info():
    """For PrintQuote's settings: is PrusaSlicer here, which printer profiles and materials it can use."""
    from . import quoteslice
    return quoteslice.info()


@app.post("/api/slice")
async def slice_part(request: Request, printer: str = "", bed: str = "", height: float | None = None, material: str = "PLA",
                     layer: float = 0.2, infill: float = 15, supports: int = 0, perimeters: int = 2):
    """One part, sent as a binary STL in the body, sliced with PrusaSlicer: print time and filament."""
    from . import quoteslice
    data = await request.body()
    try:
        bed_xy = None
        if bed:
            w, _, d = bed.lower().partition("x")
            bed_xy = (float(w), float(d))

        def run():
            with _SLICE_LOCK:
                return quoteslice.slice_stl(data, printer=printer, bed=bed_xy, height=height, material=material,
                                            layer=layer, infill=infill, supports=bool(supports), perimeters=perimeters)
        return await run_in_threadpool(run)
    except ValueError as e:
        _bad(e)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None


@app.get("/api/presets")
def presets():
    return {name: {"shape": s, "size": size, "radius": r, "source": src, "gland": name in GLANDS}
            for name, (s, size, r, src) in PRESETS.items()}


# ---------- Parametric parts: screws, nuts, washers, spacers, springs, clips ----------

@app.get("/api/parts")
def parts_catalog():
    from . import hardware
    return hardware.catalog()


def _part_params(body: dict) -> tuple[str, dict]:
    kind = str(body.get("kind", ""))
    params = {k: v for k, v in (body.get("params") or {}).items() if v is not None and v != ""}
    return kind, params


import hashlib  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

_PART_LOCK = threading.Lock()
_PART_LATEST: dict[str, int] = {}  # each page's newest preview request


@app.post("/api/part")
def part_preview(body: dict):
    """A part's mesh for the viewer, with its notes, checks and worked-out numbers. Previews run one
    at a time; one that a newer request from the same page has overtaken while it waited is skipped."""
    from . import hardware
    page_id, seq = str(body.get("page", ""))[:40], int(body.get("seq") or 0)
    if page_id:
        _PART_LATEST[page_id] = max(_PART_LATEST.get(page_id, 0), seq)
        while len(_PART_LATEST) > 500:
            _PART_LATEST.pop(next(iter(_PART_LATEST)))
    key = _key("part", body)
    hit = _kept(key)
    if hit is not None:
        return hit
    with _PART_LOCK:
        if page_id and seq < _PART_LATEST.get(page_id, 0):
            return {"stale": True}
        try:
            kind, params = _part_params(body)
            r = hardware.make(kind, **params)
        except (ValueError, RuntimeError, TypeError) as e:
            _bad(e)
    out = {"label": r["label"], "notes": r["notes"], "checks": r["checks"], "info": r["info"], "size": r["size"],
           "buy": r["buy"], "mesh": base64.b64encode(_stl(r["shape"])).decode()}
    if r.get("inlay") is not None:
        out["inlay"] = base64.b64encode(_stl(r["inlay"])).decode()
    if r.get("fitted") is not None:                   # bought parts shown in place (a steel bushing): not in the files
        out["fitted"] = base64.b64encode(_stl(r["fitted"])).decode()
    return _keep(key, out)


@app.post("/api/part/onshape")
def part_to_onshape(body: dict, request: Request, response: Response):
    """The part's STEP, imported into a new Onshape document."""
    from . import hardware, onshape_push
    conn = _os_conn(request)
    try:
        kind, params = _part_params(body)
        with tempfile.TemporaryDirectory() as d:
            r = hardware.write(kind, Path(d) / "part", stl=False, **params)
            data = Path(r["files"]["step"]).read_bytes()
        label = r["label"] + (f" {params['size']}" if params.get("size") else "") + (f" x {params['length']:g}" if params.get("length") else "")
        return onshape_push.push_step(data, f"{kind}.step", f"EncloSURE {label}", conn=conn)
    except onshape_push.NeedLogin as e:
        _need_login(e, request, response)
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)
    finally:
        _os_keep(conn, request, response)


@app.post("/api/part/download")
def part_download(body: dict):
    """The part as STEP and STL, with a notes file."""
    from . import hardware
    key = _key("partdl", body)
    hit = _kept(key)
    if hit is not None:
        return hit
    try:
        kind, params = _part_params(body)
        with tempfile.TemporaryDirectory() as d:
            hardware.write(kind, Path(d) / "part", **params)
            return _keep(key, _zip(Path(d) / "part", kind))
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


def _plate_items(body: dict) -> list:
    """The box's printed parts (when a box is given) and the listed parts, qty each."""
    from . import hardware, plate
    items = []
    if body.get("box"):
        spec = spec_from(body["box"])
        items += plate.box_items(spec, boxmod.build(spec))
    for i, p in enumerate(body.get("parts") or []):
        kind, params = _part_params(p)
        qty = int(p.get("qty") or 1)
        if not 1 <= qty <= 50:
            raise ValueError("qty: 1 to 50 of each part")
        r = hardware.make(kind, **params)
        for n in range(qty):
            items.append(plate.part_item(kind, r["shape"], f"{kind}_{i + 1}" + (f"_{n + 1}" if qty > 1 else ""), r.get("inlay")))
    for name, shape, qty in _more_groups(body):
        items += [(f"{name}_{n + 1}" if qty > 1 else name, shape) for n in range(qty)]
    if not items:
        raise ValueError("nothing to print: add a box, a case or some parts")
    if len(items) > 80:
        raise ValueError("up to 80 parts on a plate")
    return items


def _qty(p: dict) -> int:
    qty = int(p.get("qty") or 1)
    if not 1 <= qty <= 50:
        raise ValueError("qty: 1 to 50 of each")
    return qty


def _more_groups(body: dict) -> list:
    """Hinged cases and described (custom) parts on a plate: (name, shape as it prints, how many)."""
    from build123d import import_step
    out = []
    cases, customs = body.get("cases") or [], body.get("customs") or []
    if len(cases) > 4 or len(customs) > 6:
        raise ValueError("up to 4 cases and 6 described parts on a plate")
    for i, p in enumerate(cases):
        from . import case
        m = case.build(case.Case(**{k: v for k, v in (p.get("case") or {}).items() if k in case.Case.__dataclass_fields__}))
        tag, q = (f"case{i + 1}_" if len(cases) > 1 else ""), _qty(p)
        out += [(tag + "tray", m["base"], q), (tag + "lid", Pos(0, 0, m["top"]) * (Rot(180, 0, 0) * m["lid"]), q), (tag + "latch_tab", m["tab"], m["n_tabs"] * q)]
        out += [(tag + ins["name"], ins["shape"], ins["count"] * q) for ins in m["inserts"]]
    for i, p in enumerate(customs):
        from . import sandbox
        made = sandbox.run(str(p.get("code") or ""))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "p.step").write_bytes(made["step"])
            shape = import_step(str(Path(d) / "p.step"))
        name = re.sub(r"[^a-z0-9]+", "_", str(p.get("name") or "").lower()).strip("_")[:30] or "described_part"
        out.append((name if sum(1 for q in customs if q.get("name") == p.get("name")) == 1 else f"{name}_{i + 1}", shape, _qty(p)))
    return out


def _bed(body: dict) -> tuple[float, float]:
    from . import plate
    bed = body.get("bed") or "prusa-mk4"
    if isinstance(bed, str):
        if bed not in plate.BEDS:
            raise ValueError(f"bed: one of {', '.join(plate.BEDS)}, or [width, depth]")
        return plate.BEDS[bed]
    w, d = (float(v) for v in bed)
    if not (50 <= w <= 1000 and 50 <= d <= 1000):
        raise ValueError("bed: 50 to 1000 mm each way")
    return w, d


@app.post("/api/plate")
def print_plate(body: dict):
    """Lay the parts out on the bed: a picture of each plate, and PrusaSlicer's time and grams."""
    from . import plate
    try:
        with _PART_LOCK, tempfile.TemporaryDirectory() as d:
            items, bed = _plate_items(body), _bed(body)
            r = plate.write(items, Path(d), bed, str(body.get("material") or "PETG"),
                            printer=body.get("bed") if isinstance(body.get("bed"), str) else None)
            from build123d import Compound
            laid = plate.make(items, bed)["plates"]
            meshes = [base64.b64encode(_stl(Compound(children=[s for _, s in p]))).decode() for p in laid]
            return {"notes": r["notes"], "checks": r["checks"], "parts": r["parts"], "slicer": r.get("slicer"),
                    "estimate": r["estimate"], "material": r["material"],
                    "bed": _bed(body), "meshes": meshes}
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


@app.post("/api/plate/download")
def print_plate_download(body: dict):
    """The plate (or plates) as 3MF."""
    from . import plate
    try:
        with tempfile.TemporaryDirectory() as d:
            r = plate.write(_plate_items(body), Path(d) / "plate", _bed(body), str(body.get("material") or "PETG"), slice_it=False)
            return _zip(Path(d) / "plate", "print_plate")
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


def _zip_tree(folder: Path, name: str) -> Response:
    """A folder and everything under it as a zip, inside one top folder; scripts keep their run permission."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if not p.is_file():
                continue
            info = zipfile.ZipInfo(f"{name}/{p.relative_to(folder).as_posix()}", date_time=time.localtime()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if p.suffix in (".command", ".py") else 0o644) << 16
            z.writestr(info, p.read_bytes())
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


def _kit_images(body: dict) -> list:
    out = []
    for im in (body.get("images") or [])[:8]:
        data = str(im.get("data") or "")
        if "," in data[:40]:
            data = data.split(",", 1)[1]
        try:
            out.append((str(im.get("name") or "view"), base64.b64decode(data)))
        except (ValueError, TypeError):
            continue
    return out


@app.post("/api/kit")
def print_folder(body: dict):
    """A print folder for one design: the plate as 3MF (sliced here for time and grams), each part as STL
    and STEP, pictures, a README, and for Bambu printers a script that slices it in Bambu Studio."""
    from build123d import Rot, Pos
    from . import hardware, kit, plate
    try:
        bed = _bed(body)
        printer = body.get("bed") if isinstance(body.get("bed"), str) else None
        material = str(body.get("material") or "PETG")
        groups, designed, notes, checks, assembly, about = [], [], [], [], None, ""
        with _PART_LOCK, tempfile.TemporaryDirectory() as d:
            if body.get("case") is not None:
                from . import case
                c = case.Case(**{k: v for k, v in body["case"].items() if k in case.Case.__dataclass_fields__})
                m = case.build(c)
                title = "Hinged case with snap latches"
                groups = [("tray", m["base"], 1), ("lid", Pos(0, 0, m["top"]) * (Rot(180, 0, 0) * m["lid"]), 1),
                          ("latch_tab", m["tab"], m["n_tabs"])] + [(i["name"], i["shape"], i["count"]) for i in m["inserts"]]
                designed = [("tray", m["base"]), ("lid", m["lid"]), ("latch_tab", m["tab"])] + [(i["name"], i["shape"]) for i in m["inserts"]]
                assembly = [m["base"], m["lid"], *m["tabs"], *m["insert_placed"]]
                notes, checks = m["notes"], m["checks"]
            else:
                names = []
                if body.get("box"):
                    spec = spec_from(body["box"])
                    made = boxmod.build(spec)
                    for n, sh in plate.box_items(spec, made):
                        groups.append((n, sh, 1))
                    designed += [("base", made["base"])] + ([("lid", made["lid"])] if made.get("lid") is not None else [])
                    designed += [(n, e) for n, e in (made.get("extras") or [])]
                    together = [made["base"]] + ([made["lid"]] if made.get("lid") is not None else []) + \
                               [e for _, e, _ in (made.get("mounted") or [])]
                    assembly = together if len(together) > 1 else None
                    notes += [n for n in made["notes"] if "rough, a slicer knows better" not in n]
                    checks += made["checks"]
                    L, W, H = spec.inner
                    names.append(f"Box {L:g} x {W:g} x {H:g} mm inside")
                for i, p in enumerate(body.get("parts") or []):
                    kind, params = _part_params(p)
                    qty = int(p.get("qty") or 1)
                    if not 1 <= qty <= 50:
                        raise ValueError("qty: 1 to 50 of each part")
                    r = hardware.make(kind, **params)
                    name = kind if sum(1 for q in body["parts"] if q.get("kind") == kind) == 1 else f"{kind}_{i + 1}"
                    groups.append((name, plate.part_item(kind, r["shape"], name, r.get("inlay"))[1], qty))
                    designed.append((name, r["shape"]))
                    notes += [f"{name}: {n}" for n in r["notes"]]
                    checks += [f"{name}: {c}" for c in r["checks"]]
                    names.append(hardware.KINDS[kind][1] if kind in hardware.KINDS else kind)
                for n_, sh, q in _more_groups(body):
                    groups.append((n_, sh, q))
                    designed.append((n_, sh))
                names += ["Hinged case"] * len(body.get("cases") or []) + [str(p.get("name") or "Described part")[:60] for p in body.get("customs") or []]
                if not groups:
                    raise ValueError("nothing to print: add a box, a case or some parts")
                title = names[0] if len(names) == 1 else (names[0] + " and " + (names[1] if len(names) == 2 else f"{len(names) - 1} more parts"))
            title = str(body.get("title") or title)[:120]
            name = kit.slug(title)
            kit.write(Path(d) / name, title, groups, designed, assembly, notes, checks, str(body.get("about") or "")[:2000],
                      bed, printer, material, _kit_images(body))
            return _zip_tree(Path(d) / name, name)
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


# ---------- Other ways to make the box: bent sheet metal, laser-cut panels; and a moulding check ----------

def _cutouts_of(spec) -> list:
    return [dict(c) for c in spec.cutouts]


@app.post("/api/sheetmetal")
def sheet_metal(body: dict):
    """The box as bent sheet metal: flat pattern DXFs (base and cover), a STEP, notes."""
    from . import sheetmetal
    try:
        spec = spec_from(body.get("box") or {})
        o = body.get("sheet") or {}
        sheet = sheetmetal.Sheet(size=list(spec.inner), thickness=_num(o.get("thickness", 1.5), "thickness"),
                                 bend_radius=_num(o["bend_radius"], "bend radius") if o.get("bend_radius") not in (None, "") else None,
                                 material=str(o.get("material", "aluminium 5052")), lip=_num(o.get("lip", 0.0), "lip"),
                                 screw=str(o.get("screw", "M3")), cutouts=_cutouts_of(spec))
        if body.get("preview"):
            made = sheetmetal.formed(sheet)
            return {"notes": sheetmetal.notes_for(sheet), "grams": made["grams"], "rmfg": sheetmetal.rmfg_check(sheet),
                    "base": base64.b64encode(_stl(made["base"])).decode(), "lid": base64.b64encode(_stl(made["cover"])).decode()}
        with tempfile.TemporaryDirectory() as d:
            sheetmetal.write(sheet, Path(d) / "sheet")
            return _zip(Path(d) / "sheet", "sheet_metal_enclosure")
    except (ValueError, RuntimeError, TypeError, KeyError) as e:
        _bad(e)


@app.post("/api/lasercut")
def laser_cut(body: dict):
    """The box as laser-cut panels with finger joints: one DXF, a STEP put together, notes."""
    from . import lasercut
    try:
        spec = spec_from(body.get("box") or {})
        o = body.get("laser") or {}
        box = lasercut.Laser(size=list(spec.inner), thickness=_num(o.get("thickness", 3.0), "thickness"),
                             kerf=_num(o.get("kerf", 0.15), "kerf"), lid=str(o.get("lid", "fixed")), cutouts=_cutouts_of(spec))
        if body.get("preview"):
            whole = lasercut.assembled(box)
            ch = list(whole.children)
            from build123d import Compound
            return {"notes": [f"six {box.thickness:g} mm panels with finger joints; outside "
                              f"{' x '.join(f'{v + 2 * box.thickness:g}' for v in box.size)} mm"],
                    "base": base64.b64encode(_stl(Compound(children=[c for i, c in enumerate(ch) if i != 1]))).decode(),
                    "lid": base64.b64encode(_stl(ch[1])).decode()}
        with tempfile.TemporaryDirectory() as d:
            lasercut.write(box, Path(d) / "laser")
            return _zip(Path(d) / "laser", "laser_cut_box")
    except (ValueError, RuntimeError, TypeError, KeyError) as e:
        _bad(e)


@app.post("/api/moulding")
def moulding_check(body: dict):
    """Is this box ready to be injection moulded? Findings against the usual rules."""
    from . import dfm
    try:
        spec = spec_from(body.get("box") or body)
        return dfm.check(spec, boxmod.build(spec), str(body.get("resin") or "ABS"))
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


@app.post("/api/digikey_csv")
def digikey_list(body: dict):
    """The parts to buy as a CSV to upload to DigiKey (BOM Manager, or the cart's upload)."""
    from . import costing
    try:
        _, cost = _costed(spec_from(body), body)
        text = costing.digikey_csv(cost, str((body.get("title") or {}).get("title") or "EncloSURE"))
        return Response(text, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="digikey_parts.csv"'})
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/compare")
def price_compare(body: dict):
    """Printed vs sheet metal vs laser-cut: rough cost at a few quantities, with your rates."""
    from . import compare
    try:
        spec = spec_from(body.get("box") or {})
        rates = compare.Rates(**{k: _num(v, k) for k, v in (body.get("rates") or {}).items() if k in compare.Rates.__dataclass_fields__})
        made, _ = _costed(spec, {"slice": body.get("slice")})
        return compare.compare(spec, made, rates, made.get("estimate") if made.get("estimate", {}).get("source") else None)
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


@app.post("/api/panels")
def panel_art(body: dict):
    """Each face's artwork as 1:1 SVG: outline, holes, vents, windows, labels."""
    from . import panels
    try:
        spec = spec_from(body)
        with tempfile.TemporaryDirectory() as d:
            panels.write(spec, Path(d) / "panels")
            return _zip(Path(d) / "panels", "panel_artwork")
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/kicad_paste")
def kicad_paste(body: dict):
    """The board outline, mounting holes and keep-outs as text to paste into KiCad's PCB editor."""
    from . import kicad, shell
    try:
        spec = spec_from(body)
        made = boxmod.build(spec)
        enc, _ = shell.read(made["base"], made["lid"])
        with tempfile.TemporaryDirectory() as d:
            kicad.limits(enc, Path(d) / "limits.kicad_pcb", base=made["base"])
            return {"text": (Path(d) / "limits.kicad_pcb").read_text()}
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/roundbox")
def round_box(body: dict):
    """A round box with a screw-on cap: preview, or STEP and STL."""
    from . import roundbox
    try:
        fields_ = roundbox.Round.__dataclass_fields__
        r = roundbox.Round(**{k: v for k, v in (body.get("round") or {}).items() if k in fields_})
        with _PART_LOCK:
            if body.get("preview"):
                m = roundbox.build(r)
                return {"notes": m["notes"], "base": base64.b64encode(_stl(m["base"])).decode(),
                        "lid": base64.b64encode(_stl(m["lid"])).decode(),
                        "inner": [r.inside_d, r.inside_d, r.height], "outer": [m["outside_d"], m["outside_d"], m["outside_h"]]}
            with tempfile.TemporaryDirectory() as d:
                roundbox.write(r, Path(d) / "round")
                return _zip(Path(d) / "round", "round_box")
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


@app.get("/api/flushbox")
def flushbox_info():
    """The flush box's standard sizes, tiers and calibers."""
    from . import flushbox as fb
    return {"sizes": {k: list(v) for k, v in fb.SIZES.items()}, "tiers": fb.TIERS, "lid": fb.LID_H,
            "cans": {k: {"outside": [w, l, h + fb.LID_H], "label": n} for k, (w, l, h, n) in fb.CANS.items()},
            "calibers": [{"key": k, "label": v[0], "d": v[1], "len": v[2]} for k, v in fb.CALIBERS.items()]}


@app.post("/api/flushbox/fit")
def flushbox_fit(body: dict):
    """The smallest standard box (or a custom one) for this many rounds."""
    from . import flushbox as fb
    try:
        pat = str(body.get("pattern") or "square")
        if pat not in ("square", "staggered", "auto", "max"):
            raise ValueError("pattern: square, staggered, auto or max")
        return fb.fit_rounds(str(body.get("caliber") or "9mm"), int(body.get("count") or 50), float(body.get("case_d") or 0),
                             float(body.get("case_len") or 0), pat, bool(body.get("swap", True)),
                             str(body.get("grips") or "auto") if str(body.get("grips") or "auto") in ("auto", "on", "off") else "auto",
                             "ends" if body.get("handles") in ("ends", "holds", "sides") else "none")
    except (ValueError, TypeError) as e:
        _bad(e)


@app.post("/api/flushbox")
def flush_box(body: dict):
    """A flush hinged box (ammo-box style) with its bins: preview, or STEP and STL."""
    from . import flushbox as fb
    key = _key("flushbox", body)
    hit = _kept(key)
    if hit is not None:
        return hit
    try:
        fields_ = fb.FlushBox.__dataclass_fields__
        b = fb.FlushBox(**{k: (tuple(v) if isinstance(v, list) else v) for k, v in (body.get("box") or {}).items() if k in fields_})
        with _PART_LOCK:
            if body.get("preview"):
                m = fb.build(b)
                enc = lambda sh: base64.b64encode(_stl(sh)).decode()  # noqa: E731
                return _keep(key, {"notes": m["notes"], "checks": m["checks"], "base": enc(m["base"]), "lid": enc(m["lid"]),
                                   "mounted": [{"name": f"latch_{i + 1}", "host": "lid", "mesh": enc(t)} for i, t in enumerate(m["tabs"])]
                                   + [{"name": f"bin_{i + 1}", "host": "base", "color": "#5aa58a", "layer": m["bins_layer"][i] if i < len(m["bins_layer"]) else 0, "mesh": enc(t)}
                                      for i, t in enumerate(m["bins_placed"])]
                                   + [{"name": f"handle_{i + 1}", "host": "base", "color": "#c9a46a", "mesh": enc(t)} for i, t in enumerate(m["handles"])]
                                   + ([{"name": "lid_text", "host": "lid", "color": "#f4f4f0", "mesh": enc(m["letters"])}] if m["letters"] is not None else []),
                                   "inserts": [{"name": i["name"], "count": i["count"], "size": i["size"]} for i in m["bins"]],
                                   "inner": m["inner"], "outer": m["outer"], "tier": int(b.tier)})
            with tempfile.TemporaryDirectory() as d:
                fb.write(b, Path(d) / "box")
                return _keep(key, _zip(Path(d) / "box", "flush_box"))
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


@app.post("/api/case")
def hinged_case(body: dict):
    """A hinged case with snap latch tabs: preview, or STEP and STL."""
    from . import case
    key = _key("case", body)
    hit = _kept(key)
    if hit is not None:
        return hit
    try:
        fields_ = case.Case.__dataclass_fields__
        c = case.Case(**{k: v for k, v in (body.get("case") or {}).items() if k in fields_})
        with _PART_LOCK:
            if body.get("preview"):
                m = case.build(c)
                enc = lambda sh: base64.b64encode(_stl(sh)).decode()  # noqa: E731
                return _keep(key, {"notes": m["notes"], "checks": m["checks"], "base": enc(m["base"]), "lid": enc(m["lid"]),
                        "mounted": [{"name": f"latch_tab_{i + 1}", "host": "lid", "mesh": enc(t)} for i, t in enumerate(m["tabs"])]
                        + [{"name": f"bin_{i + 1}", "host": "base", "mesh": enc(t)} for i, t in enumerate(m["insert_placed"])]
                        + ([{"name": "lid_text", "host": "lid", "color": "#f4f4f0", "mesh": enc(m["lid_text"])}] if m.get("lid_text") is not None else [])
                        + ([{"name": "tray_labels", "host": "base", "color": "#2b2b2b", "mesh": enc(m["tray_labels"])}] if m.get("tray_labels") is not None else []),
                        "inserts": [{"name": i["name"], "count": i["count"], "size": i["size"]} for i in m["inserts"]],
                        "inner": m["inner"], "outer": m["outer"],
                        "test_pieces": [{"name": t["name"], "size": t["size"]} for t in m["test_pieces"]]})
            if body.get("test"):                     # only the test pieces: the tops of the blocks of holes
                m = case.build(c)
                if not m["test_pieces"]:
                    raise ValueError("there is nothing to test-print in this case: a test piece is made for each block of holes")
                if len(m["test_pieces"]) == 1:
                    t = m["test_pieces"][0]
                    return _keep(key, Response(_stl(t["shape"]), media_type="model/stl",
                                               headers={"Content-Disposition": f'attachment; filename="test_piece_{case._slug(t["name"])}.stl"'}))
                with tempfile.TemporaryDirectory() as d:
                    from build123d import export_stl
                    for t in m["test_pieces"]:
                        export_stl(t["shape"], str(Path(d) / f"test_piece_{case._slug(t['name'])}.stl"))
                    return _keep(key, _zip(Path(d), "case_test_pieces"))
            with tempfile.TemporaryDirectory() as d:
                case.write(c, Path(d) / "case")
                return _keep(key, _zip(Path(d) / "case", "hinged_case"))
    except (ValueError, RuntimeError, TypeError) as e:
        _bad(e)


def cut_piece(shape, region, flip: bool = False):
    """The part of a solid inside a box [x0, y0, z0, x1, y1, z1], set down on the bed at the middle of
    the plate: a test piece. A lid's piece is turned over, since a lid prints top down."""
    from build123d import Align, Box, Compound, Pos, Rot
    try:
        x0, y0, z0, x1, y1, z1 = (float(v) for v in region)
    except (TypeError, ValueError):
        raise ValueError("the area to cut out is six numbers: x, y and z from, then x, y and z to") from None
    x0, x1, y0, y1, z0, z1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1), min(z0, z1), max(z0, z1)
    if min(x1 - x0, y1 - y0, z1 - z0) < 1.0:
        raise ValueError("the area to cut out is under 1 mm one way: draw it bigger")
    got = shape & (Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)))
    solids = [q for q in (got.solids() if got is not None else []) if q.volume > 0.5]
    if not solids:
        raise ValueError("there is nothing of the part inside that area: draw it over the part")
    piece = solids[0] if len(solids) == 1 else Compound(children=solids)
    if flip:
        piece = Rot(180, 0, 0) * piece
    bb = piece.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * piece


def _body_shape(api, req: dict, target: str):
    """One body of what is on screen, rebuilt from the request that drew it (call inside _PART_LOCK)."""
    if api == "box":
        shape = boxmod.build(spec_from(req)).get(target)
    elif api == "case":
        from . import case
        fields_ = case.Case.__dataclass_fields__
        shape = case.build(case.Case(**{k: v for k, v in (req.get("case") or {}).items() if k in fields_}))[target]
    elif api == "flushbox":
        from . import flushbox as fb
        fields_ = fb.FlushBox.__dataclass_fields__
        shape = fb.build(fb.FlushBox(**{k: (tuple(v) if isinstance(v, list) else v) for k, v in (req.get("box") or {}).items() if k in fields_}))[target]
    elif api == "round":
        from . import roundbox
        fields_ = roundbox.Round.__dataclass_fields__
        shape = roundbox.build(roundbox.Round(**{k: v for k, v in (req.get("round") or {}).items() if k in fields_}))[target]
    elif api == "part":
        from . import hardware
        kind, params = _part_params(req)
        shape = hardware.make(kind, **params)["shape"]
    else:
        raise ValueError("that can be a box, a hinged case, a round box or a part")
    if shape is None:
        raise ValueError("this has no lid")
    return shape


@app.post("/api/body")
def whole_body(body: dict):
    """One whole body of what is on screen, set down the way it prints (a lid top down), as STEP or STL:
    for sending it on to Optimize or Print quote. {api, request, target: base | lid, format: step | stl}"""
    from build123d import Pos, Rot, export_step, export_stl
    api, req, target, fmt = body.get("api"), body.get("request") or {}, body.get("target") or "base", body.get("format") or "step"
    try:
        if target not in ("base", "lid"):
            raise ValueError("target: base or lid")
        if fmt not in ("step", "stl"):
            raise ValueError("format: step or stl")
        with _PART_LOCK:
            shape = _body_shape(api, req, target)
            if target == "lid":
                shape = Rot(180, 0, 0) * shape
            bb = shape.bounding_box()
            shape = Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / f"part.{fmt}"
                (export_step(shape, str(f)) if fmt == "step" else export_stl(shape, str(f), tolerance=0.03, angular_tolerance=0.2))
                data = f.read_bytes()
    except (ValueError, TypeError, KeyError) as e:
        _bad(e)
    name = {"box": "box", "case": "hinged-case", "round": "round-box"}.get(api) or str((req or {}).get("kind") or "part")
    name = re.sub(r"[^\w-]+", "-", name).strip("-") + ("" if api == "part" else f"-{target}") + f".{fmt}"
    return Response(data, media_type="model/step" if fmt == "step" else "model/stl",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/cut")
def cut_test_piece(body: dict):
    """A test piece: any part of what is on screen, cut from the real model, as STL and STEP.
    {api: box | case | round | part, request: what was sent to draw it, target: base | lid, region: [x0, y0, z0, x1, y1, z1]}"""
    from build123d import export_step, export_stl
    key = _key("cut", body)
    hit = _kept(key)
    if hit is not None:
        return hit
    api, req, target = body.get("api"), body.get("request") or {}, body.get("target") or "base"
    try:
        if target not in ("base", "lid"):
            raise ValueError("cut from the base or the lid")
        if api not in ("box", "case", "round", "part"):
            raise ValueError("a test piece can be cut from a box, a hinged case, a round box or a part")
        with _PART_LOCK:
            shape = _body_shape(api, req, target)
            piece = cut_piece(shape, body.get("region"), flip=target == "lid")
            bb = piece.bounding_box()
            with tempfile.TemporaryDirectory() as d:
                export_stl(piece, str(Path(d) / "test_piece.stl"), tolerance=0.05, angular_tolerance=0.3)
                export_step(piece, str(Path(d) / "test_piece.step"))
                (Path(d) / "notes.txt").write_text(
                    f"Test piece, {bb.size.X:.1f} x {bb.size.Y:.1f} x {bb.size.Z:.1f} mm, cut from the {target if api != 'part' else 'part'}.\n"
                    "It is the real model inside the area you drew, nothing changed, set down flat"
                    + (" and turned over, as a lid prints" if target == "lid" else "") + ".\n"
                    "Print it with the same plastic, layer height and walls as the whole thing: fit changes with all three.\n", encoding="utf-8")
                return _keep(key, _zip(Path(d), "test_piece"))
    except (ValueError, RuntimeError, TypeError, KeyError) as e:
        _bad(e)


_asked: list = []     # when each description was asked for, to cap what the key can be made to spend


def _described(got: dict) -> dict:
    """A describe() answer as JSON: the solid goes as base64 STL, and the STEP stays on the server (it is remade on download)."""
    if got.get("type") == "custom":
        got = {k: v for k, v in got.items() if k != "step"}
        got["base"] = base64.b64encode(got.pop("stl")).decode()
    return got


@app.get("/api/ask")
def describe_ready():
    from . import ask as describe
    return {"ready": describe.configured()}


@app.post("/api/ask")
def describe_part(body: dict):
    """Words in, a thing to make out: one of the site's parts with its settings, a case layout, or a new shape from a recipe."""
    from . import ask as describe
    if not describe.configured():
        raise HTTPException(status_code=503, detail="Describing a part isn't switched on yet: the server needs an Anthropic API key "
                            "(ANTHROPIC_API_KEY in the host's environment variables).")
    _ai_budget()
    prev = body.get("previous") if isinstance(body.get("previous"), dict) else None
    try:
        return _described(describe.describe(body.get("text", ""), previous=prev))
    except (ValueError, RuntimeError) as e:
        _bad(e)


def _ai_budget():
    """The AI is asked at most 60 times an hour (descriptions and optimizations together), to cap what the key can be made to spend."""
    now = time.time()
    while _asked and now - _asked[0] > 3600:
        _asked.pop(0)
    if len(_asked) >= 60:
        raise HTTPException(status_code=429, detail="That's 60 AI requests in the last hour, which is the limit. Try again in a while.")
    _asked.append(now)


@app.get("/api/ornament")
def ornament_ready():
    """The shapes and default settings for the Ornament tab."""
    from dataclasses import asdict

    from . import ornament
    return {"shapes": ornament.SHAPES, "defaults": asdict(ornament.Ornament())}


@app.post("/api/ornament")
async def ornament_make(opts: str = Form("{}"), font_file: UploadFile | None = File(None)):
    """An ornament: one-piece STL, base and raised STLs, a two-part 3MF, a picture and the numbers."""
    from . import ornament
    try:
        given = json.loads(opts)
        if not isinstance(given, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="opts: a JSON object of settings") from None
    fdata = await font_file.read() if font_file is not None else None
    try:
        o = ornament.options(given)
        return await run_in_threadpool(ornament.make, o, fdata)
    except ValueError as e:
        _bad(e)


@app.post("/api/ornament/file")
async def ornament_file(opts: str = Form("{}"), format: str = Form("3mf"), font_file: UploadFile | None = File(None)):
    """An ornament download: the 3MF (a part per filament), one joined STL, or a ZIP of an STL per filament."""
    from . import ornament
    if format not in ("3mf", "stl", "zip"):
        raise HTTPException(status_code=400, detail="format: 3mf, stl or zip")
    try:
        given = json.loads(opts)
        if not isinstance(given, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="opts: a JSON object of settings") from None
    fdata = await font_file.read() if font_file is not None else None
    try:
        r = await run_in_threadpool(ornament.make, ornament.options(given), fdata, True)
    except ValueError as e:
        _bad(e)
    kind = {"3mf": "model/3mf", "stl": "model/stl", "zip": "application/zip"}[format]
    return Response(r["files"][format], media_type=kind, headers={"Content-Disposition": f'attachment; filename="ornament.{format}"'})


@app.get("/api/hoop")
def hoop_ready():
    """The kinds, hoop sizes and default settings for the Hoop tab."""
    from dataclasses import asdict

    from . import hoop
    return {"kinds": hoop.KINDS, "sizes": hoop.SIZES, "defaults": asdict(hoop.Hoop())}


async def _hoop_run(opts: str, picture: UploadFile | None, font_file: UploadFile | None, files: bool):
    from . import hoop, stencil
    try:
        given = json.loads(opts)
        if not isinstance(given, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="opts: a JSON object of settings") from None
    data = await picture.read() if picture is not None else None
    if data is not None and len(data) > stencil.MAX_BYTES:
        raise HTTPException(status_code=400, detail=f"the picture is over {stencil.MAX_BYTES // (1024 * 1024)} MB")
    fdata = await font_file.read() if font_file is not None else None
    try:
        o = hoop.options(given)
        return await run_in_threadpool(hoop.make, o, data, picture.filename if picture is not None else "", fdata, files)
    except ValueError as e:
        _bad(e)


@app.post("/api/hoop")
async def hoop_make(opts: str = Form("{}"), picture: UploadFile | None = File(None), font_file: UploadFile | None = File(None)):
    """An embroidery hoop disc: an STL per colour for the 3D view, a picture and the numbers."""
    return await _hoop_run(opts, picture, font_file, False)


@app.post("/api/hoop/file")
async def hoop_file(opts: str = Form("{}"), format: str = Form("3mf"), picture: UploadFile | None = File(None),
                    font_file: UploadFile | None = File(None)):
    """A hoop download: the 3MF (every copy, a part per colour), one joined STL, or a ZIP of an STL per colour."""
    if format not in ("3mf", "stl", "zip"):
        raise HTTPException(status_code=400, detail="format: 3mf, stl or zip")
    r = await _hoop_run(opts, picture, font_file, True)
    kind = {"3mf": "model/3mf", "stl": "model/stl", "zip": "application/zip"}[format]
    return Response(r["files"][format], media_type=kind, headers={"Content-Disposition": f'attachment; filename="hoop.{format}"'})


@app.get("/api/stencil")
def stencil_ready():
    """The fonts and the default settings for the Stencil tab."""
    from dataclasses import asdict

    from . import stencil
    return {"fonts": [{"key": k, "label": v["label"], "category": v["category"], "license": v["license"], "weight": v.get("weight")}
                      for k, v in stencil.FONTS.items()],
            "categories": stencil.CATEGORIES, "defaults": asdict(stencil.Stencil())}


@app.get("/api/stencil/font/{key}")
def stencil_font(key: str):
    """A bundled font file, for the font previews."""
    from . import stencil
    meta = stencil.FONTS.get(key)
    if not meta:
        raise HTTPException(status_code=404, detail="no such font")
    return FileResponse(meta["path"](), media_type="font/ttf", headers={"Cache-Control": "public, max-age=604800"})


@app.post("/api/stencil/font")
async def stencil_font_check(file: UploadFile = File(...)):
    """Check an uploaded font: its name, how many characters it has."""
    from . import stencil
    data = await file.read()
    try:
        return await run_in_threadpool(stencil.font_info, data)
    except ValueError as e:
        _bad(e)


@app.post("/api/stencil/read")
async def stencil_read(file: UploadFile = File(...)):
    """What an uploaded file offers for a stencil: its text, and whether it works as a picture."""
    from . import stencil
    data = await file.read()
    try:
        return await run_in_threadpool(stencil.read_document, data, file.filename or "")
    except ValueError as e:
        _bad(e)


@app.post("/api/stencil")
async def stencil_make(opts: str = Form("{}"), file: UploadFile | None = File(None), font_file: UploadFile | None = File(None)):
    """A stencil from text, a picture or a PDF page: STL, SVG, a flat preview and what was done."""
    from . import stencil
    try:
        given = json.loads(opts)
        if not isinstance(given, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="opts: a JSON object of settings") from None
    data, name = (await file.read(), file.filename or "") if file is not None else (None, "")
    if data is not None and len(data) > stencil.MAX_BYTES:
        raise HTTPException(status_code=400, detail=f"the file is over {stencil.MAX_BYTES // (1024 * 1024)} MB")
    fdata = await font_file.read() if font_file is not None else None
    try:
        s = stencil.options(given)
        return await run_in_threadpool(stencil.make, s, data, name, fdata)
    except ValueError as e:
        _bad(e)


@app.get("/api/optimize")
def optimize_ready():
    """What the Optimize page needs to know first: is the AI on, the goals, and is PrusaSlicer here."""
    from . import ask as ai
    from . import optimize, plate
    return {"ai": ai.configured(), "goals": optimize.GOALS, "slicer": bool(plate.slicer())}


@app.get("/api/optimize/sample")
def optimize_sample():
    """The tour's sample part: a chunky battery adapter, as STEP."""
    from . import optimize
    return Response(optimize.sample_adapter(), media_type="model/step",
                    headers={"Content-Disposition": f'attachment; filename="{optimize.SAMPLE_NAME}"'})


async def _opt_part(file: UploadFile):
    from . import optimize
    data = await file.read()
    try:
        return await run_in_threadpool(optimize.load, data, file.filename or "")
    except ValueError as e:
        _bad(e)


@app.post("/api/optimize/analyze")
async def optimize_analyze(file: UploadFile = File(...), printer: str = Form("bambu-h3c"), goal: str = Form("balanced"),
                           material: str = Form("PETG"), purpose: str = Form(""), used_walls: int = Form(2),
                           used_infill: float = Form(15), used_pattern: str = Form("grid"), study: int | None = Form(None)):
    """A part in, its measurements and recommendations (each with the reason) out, plus a mesh for the 3D view."""
    from . import ask as ai
    from . import optimize, plate
    if printer not in plate.BEDS:
        raise HTTPException(status_code=400, detail=f"printer: one of {', '.join(plate.BEDS)}")
    if goal not in optimize.GOALS:
        raise HTTPException(status_code=400, detail=f"goal: one of {', '.join(optimize.GOALS)}")
    if material not in plate.DENSITY:
        raise HTTPException(status_code=400, detail=f"material: one of {', '.join(plate.DENSITY)}")
    used = {"walls": used_walls, "infill": used_infill, "pattern": used_pattern}
    part = await _opt_part(file)
    optimize.SLICE_LOCK = _SLICE_LOCK
    if ai.configured():
        _ai_budget()

    def run():
        info = optimize.analyze(part, printer, goal, material, used, None if study is None else bool(study))
        rec = optimize.recommend(part, info, material=material, purpose=purpose[:1000])
        return {"info": info, "ops": optimize.ops_for(part), **rec,
                "preview": base64.b64encode(optimize.preview_stl(part.mesh)).decode()}
    try:
        return await run_in_threadpool(run)
    except ValueError as e:
        _bad(e)


@app.post("/api/optimize/apply")
async def optimize_apply(file: UploadFile = File(...), ops: str = Form("[]"), printer: str = Form("bambu-h3c"),
                         material: str = Form("PETG"), slice: int = Form(1), used_walls: int = Form(2),
                         used_infill: float = Form(15), used_pattern: str = Form("grid")):
    """The accepted changes carried out: the new part as STL (and STEP for a STEP file) and its numbers before and after."""
    from . import optimize, plate
    if printer not in plate.BEDS:
        raise HTTPException(status_code=400, detail=f"printer: one of {', '.join(plate.BEDS)}")
    try:
        chosen = json.loads(ops)
    except ValueError:
        raise HTTPException(status_code=400, detail="ops: a JSON list of the accepted changes") from None
    part = await _opt_part(file)
    optimize.SLICE_LOCK = _SLICE_LOCK
    try:
        return await run_in_threadpool(lambda: optimize.apply(part, chosen, printer=printer, material=material, slice_=bool(slice),
                                                                       used={"walls": used_walls, "infill": used_infill, "pattern": used_pattern}))
    except ValueError as e:
        _bad(e)


@app.post("/api/custom")
def custom_recipe(body: dict):
    """Run a recipe again (after the person edited it), for the preview or as a zip of STL, STEP and the recipe."""
    from . import sandbox
    code = str(body.get("code") or "")
    try:
        made = sandbox.run(code)
    except sandbox.RecipeError as e:
        _bad(e)
    if not body.get("download"):
        return {"type": "custom", "code": code, "size": made["size"], "volume": made["volume"], "solids": made["solids"],
                "base": base64.b64encode(made["stl"]).decode()}
    name = re.sub(r"[^a-z0-9]+", "_", str(body.get("name") or "custom part").lower()).strip("_")[:40] or "custom_part"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{name}/{name}.stl", made["stl"])
        z.writestr(f"{name}/{name}.step", made["step"])
        z.writestr(f"{name}/recipe.py", code)
        z.writestr(f"{name}/notes.txt", f"{body.get('text') or 'Custom part'}\n\nSize {made['size'][0]:g} x {made['size'][1]:g} x {made['size'][2]:g} mm, "
                   f"{made['volume'] / 1000:.1f} cm3.\nThis shape was written by an AI model from the description above and has not been checked the way "
                   "the site's own parts are: measure it in your slicer before printing.\nrecipe.py is the build123d code that made it.\n")
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.post("/api/outline")
async def outline_box(dxf: UploadFile = File(...), height: float = Form(30.0), wall: float = Form(2.0),
                      floor: float = Form(2.0), lip: float = Form(3.0), standoff_height: float = Form(5.0),
                      preview: bool = Form(False), make: str = Form("box"), depth: float = Form(15.0), margin: float = Form(6.0),
                      clearance: float = Form(0.4), out_l: float = Form(0.0), out_w: float = Form(0.0)):
    """A box shaped to the closed outline in a DXF (circles inside it become standoffs), or a tray
    with a pocket that shape."""
    from . import outline
    try:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            path = await _save(dxf, d / "outline.dxf")
            if make == "tray":
                kw = dict(depth=depth, margin=margin, clearance=clearance, out_l=out_l, out_w=out_w)
                if preview:
                    pts, _ = outline.read_dxf(path)
                    m = outline.build_tray(pts, **kw)
                    return {"notes": m["notes"], "base": base64.b64encode(_stl(m["base"])).decode(), "lid": None, "outer": m["size"]}
                outline.write_tray(path, d / "shaped_tray", **kw)
                return _zip(d / "shaped_tray", "shaped_tray")
            o = outline.Outline(height=height, wall=wall, floor=floor, lip=lip, standoff_height=standoff_height)
            if not (5 <= height <= MAX_SIDE and 1 <= wall <= 10):
                raise ValueError("height 5 mm or more, wall 1 to 10 mm")
            if preview:
                pts, circles = outline.read_dxf(path)
                m = outline.build(pts, circles, o)
                bb = m["base"].bounding_box()
                return {"notes": m["notes"], "base": base64.b64encode(_stl(m["base"])).decode(),
                        "lid": base64.b64encode(_stl(m["lid"])).decode(), "outer": [round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z + o.lid_thickness, 2)]}
            outline.write(path, d / "outline_box", o)
            return _zip(d / "outline_box", "outline_box")
    except (ValueError, RuntimeError, OSError) as e:
        _bad(e)


@app.post("/api/preview")
def preview(body: dict):
    try:
        spec = spec_from(body)
        made = boxmod.build(spec)
    except (ValueError, RuntimeError) as e:
        _bad(e)
    out = {"inner": made["inner"], "outer": made["outer"], "notes": made["notes"], "checks": made["checks"],
           "estimate": made.get("estimate"), "print_plan": made.get("print_plan"), "thermal": made.get("thermal"),
           "base": base64.b64encode(_stl(made["base"])).decode()}
    if made["lid"] is not None:
        out["lid"] = base64.b64encode(_stl(made["lid"])).decode()
    if made.get("extras"):
        on_box = {n for n, _, _ in made.get("mounted") or []}
        out["extras"] = [{"name": n, "mesh": base64.b64encode(_stl(e)).decode()} for n, e in made["extras"] if n not in on_box]
    if made.get("mounted"):
        out["mounted"] = [{"name": n, "host": host, "mesh": base64.b64encode(_stl(e)).decode()} for n, e, host in made["mounted"]]
    out["screws"] = made.get("screws")
    from . import ratings
    out["ip"] = ratings.ip_guide(spec)
    if made.get("inlays"):
        out["inlays"] = [{"name": n, "mesh": base64.b64encode(_stl(sh)).decode()} for n, sh, _ in made["inlays"]]
    if body.get("format") in ("onshape", "both"):
        from .onshape import unsupported
        skipped = unsupported(spec)
        if skipped:
            out["checks"] = out["checks"] + ["not in the Onshape feature yet (STEP has them): " + ", ".join(skipped)]
    return out


def _zip(folder: Path, name: str) -> Response:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.iterdir()):
            z.write(p, p.name)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.post("/api/box")
def make_box(body: dict):
    fmt = body.get("format", "step")
    formats = {"step": ("step",), "onshape": ("onshape",), "both": ("step", "onshape"),
               "solidworks": ("step", "solidworks"), "all": ("step", "onshape", "solidworks")}.get(fmt)
    if formats is None:
        _bad(ValueError("format: step, onshape or both"))
    try:
        spec = spec_from(body)
        with tempfile.TemporaryDirectory() as d:
            result = boxmod.write(spec, d, stl=bool(body.get("stl", True)), formats=formats)
            (Path(d) / "checks.json").write_text(json.dumps(
                {k: result[k] for k in ("inner", "outer", "notes", "checks")}, indent=2) + "\n")
            return _zip(Path(d), "enclosure_box")
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/stock")
async def make_stock(step: UploadFile = File(...), lid: UploadFile | None = File(None),
                     cutouts: str = Form(...), teardrop: bool = Form(False), drawings: str = Form(""),
                     part_number: str = Form(""), material: str = Form("")):
    from . import stock
    try:
        rows = json.loads(cutouts) if cutouts.lstrip().startswith("[") else cutouts
        parsed = [_cutout(c) for c in _items(rows)]
        if not parsed:
            raise ValueError("give at least one cutout")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "in"
            src.mkdir()
            base_path = src / (Path(step.filename or "box.step").stem + ".step")
            base_path.write_bytes(await step.read())
            lid_path = None
            if lid is not None and lid.filename:
                lid_path = src / "lid_in.step"
                lid_path.write_bytes(await lid.read())
            out = Path(d) / "out"
            result = stock.run(base_path, parsed, out, lid_path=lid_path, teardrop=teardrop)
            (out / "checks.json").write_text(json.dumps(
                {"inside": result["inside"], "checks": result["checks"]}, indent=2) + "\n")
            if drawings in ("asme", "iso"):
                from . import drawing
                title = {k: v for k, v in (("part_number", part_number), ("material", material)) if v.strip()}
                drawing.make(out, out / "drawings", drawings, title, "pdf")
                for j in (out / "drawings").glob("*.drawing.json"):
                    j.unlink()
                for pdf in (out / "drawings").glob("*.pdf"):
                    pdf.rename(out / f"drawing_{pdf.name}")
                (out / "drawings").rmdir() if not any((out / "drawings").iterdir()) else None
            return _zip(out, base_path.stem + "_drilled")
    except (ValueError, RuntimeError) as e:
        _bad(e)


MAX_UPLOAD = 60 * 1024 * 1024


async def _save(upload: UploadFile | None, path: Path) -> Path | None:
    if upload is None or not upload.filename:
        return None
    data = await upload.read()
    if len(data) > MAX_UPLOAD:
        raise ValueError(f"{upload.filename}: over {MAX_UPLOAD // 2**20} MB")
    path.write_bytes(data)
    return path


async def _enclosure_from(d: Path, base: UploadFile | None, lid: UploadFile | None, box: str | None,
                          sample: bool = False, onshape_url: str | None = None, conn=None):
    """The enclosure: uploaded STEPs, a quick box from the page's settings, an Onshape Part Studio,
    or the sample."""
    from . import geom, samples, shell
    if onshape_url:
        from . import onshape_push, stock
        step = onshape_push.export_step(onshape_url, d / "onshape.step", conn=conn)
        b, l = stock.split(step)
        enc, _ = shell.read(b, l)
        return b, l, enc, "onshape"
    if sample:
        paths = samples.write(d / "sample")
        b, l = geom.load(paths["base"]), geom.load(paths["lid"])
        name = "sample"
    elif base is not None and base.filename:
        b = geom.load(await _save(base, d / "base.step"))
        lp = await _save(lid, d / "lid.step")
        l = geom.load(lp) if lp else None
        name = Path(base.filename).stem
    elif box:
        made = boxmod.build(spec_from(json.loads(box)))
        b, l, name = made["base"], made["lid"], "enclosure_box"
    else:
        raise ValueError("give an enclosure: upload its STEP, or use the quick box")
    enc, _ = shell.read(b, l)
    return b, l, enc, name


@app.post("/api/enclosure")
async def enclosure_read(base: UploadFile | None = File(None), lid: UploadFile | None = File(None),
                         box: str | None = Form(None), sample: bool = Form(False), onshape_url: str | None = Form(None),
                         clearance: float = Form(0.5), thickness: float = Form(1.6), request: Request = None, response: Response = None):
    """What EncloSURE reads from the enclosure, and a KiCad board to start the design in."""
    from . import kicad
    try:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            b, l, enc, name = await _enclosure_from(d, base, lid, box, sample, onshape_url, conn=_os_conn(request) if onshape_url else None)
            out = {"name": name, "enclosure": enc.to_json(),
                   "base": base64.b64encode(_stl(b)).decode(),
                   "lid": base64.b64encode(_stl(l)).decode() if l is not None else None}
            try:
                lim = kicad.limits(enc, d / "board.kicad_pcb", clearance=clearance, pcb_thickness=thickness, base=b)
                lim.pop("file")
                out["limits"] = lim
                out["kicad_pcb"] = (d / "board.kicad_pcb").read_text()
            except ValueError as e:
                out["limits_error"] = str(e)
            return out
    except (ValueError, RuntimeError, json.JSONDecodeError) as e:
        _bad(e)


@app.post("/api/fit")
async def fit_check(board: UploadFile | None = File(None), base: UploadFile | None = File(None),
                    lid: UploadFile | None = File(None), box: str | None = Form(None),
                    pcb: UploadFile | None = File(None), parts: UploadFile | None = File(None),
                    board2: UploadFile | None = File(None), pcb2: UploadFile | None = File(None),
                    stack_gap: float = Form(11.0), stack_dx: float = Form(0.0), stack_dy: float = Form(0.0),
                    sample: bool = Form(False), onshape_url: str | None = Form(None), clearance: float = Form(0.5),
                    opening_margin: float = Form(0.25), max_setback: float = Form(2.0), material: str = Form("PETG"), request: Request = None, response: Response = None):
    """Check a finished board (KiCad's STEP export) in its enclosure."""
    from . import fit as fitmod, geom, parts as partsmod, report
    try:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            b, l, enc, name = await _enclosure_from(d, base, lid, box, sample, onshape_url, conn=_os_conn(request) if onshape_url else None)
            if sample:
                board_path = d / "sample" / "sample_board.step"
            else:
                board_path = await _save(board, d / "board.step")
                if board_path is None:
                    raise ValueError("upload the board's STEP (KiCad: File > Export > STEP)")
            pcb_path = await _save(pcb, d / "board.kicad_pcb")
            parts_path = await _save(parts, d / "parts.json")
            settings = fitmod.Settings(clearance=clearance, opening_margin=opening_margin, max_setback=max_setback)
            specs = partsmod.load(parts_path) if parts_path else {}
            footprints = partsmod.from_board(pcb_path) if pcb_path else None
            solids, stack_notes = await _stacked(d, geom.step_names(board_path), board2, pcb2, stack_gap, stack_dx, stack_dy, specs)
            result = fitmod.check(enc, b, l, solids, settings, None, specs, footprints)
            from . import tolerance
            tol = tolerance.stack(enc, result, tolerance.Tolerances(material=material))
            title = f"EncloSURE: {Path(board.filename).stem if board is not None and board.filename else name}"
            files = report.write(d / "fit", enc, result, b, l, title=title)
            j = result.to_json()
            fixed = None
            if pcb_path is not None:
                from . import kicad
                moves = kicad.moves_from_fit(j["findings"])
                if moves:
                    done = kicad.move_footprints(pcb_path, moves, d / "fixed.kicad_pcb")
                    fixed = {"kicad_pcb": (d / "fixed.kicad_pcb").read_text(), "moved": done,
                             "name": Path(pcb.filename).stem + "_fixed.kicad_pcb"}
            return {"stack_notes": stack_notes, "tolerances": tol, "fixed": fixed, "fits": j["fits"], "errors": j["errors"], "warnings": j["warnings"],
                    "placement": j["placement"], "headroom": j["headroom"], "findings": j["findings"],
                    "punch_list": Path(files["punch_list"]).read_text(),
                    "report": json.loads(Path(files["report"]).read_text()),
                    "view": Path(files["view"]).read_text()}
    except (ValueError, RuntimeError, json.JSONDecodeError) as e:
        _bad(e)


def _title(body: dict) -> dict:
    t = body.get("title") or {}
    return {k: str(v).strip()[:60] for k, v in t.items() if k in ("title", "part_number", "material", "drawn_by", "company") and str(v).strip()}


def _library():
    """The shared designs folder ($ENCLOSURE_DATA_DIR/library), or None when the server keeps none."""
    import os
    root = os.environ.get("ENCLOSURE_DATA_DIR")
    if not root:
        return None
    p = Path(root) / "library"
    p.mkdir(parents=True, exist_ok=True)
    return p


@app.get("/api/library")
def library_list():
    lib = _library()
    if lib is None:
        return {"enabled": False, "designs": []}
    items = []
    for f in sorted(lib.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text())
            if d.get("part"):
                items.append({"id": f.stem, "name": d["name"], "by": d.get("by", ""), "at": d.get("at", 0),
                              "type": "part", "kind": d["part"].get("kind")})
            else:
                items.append({"id": f.stem, "name": d["name"], "by": d.get("by", ""), "at": d.get("at", 0),
                              "type": "box", "size": d["design"].get("size")})
        except (ValueError, KeyError):
            continue
    return {"enabled": True, "designs": items}


@app.get("/api/library/{item}")
def library_get(item: str):
    lib = _library()
    if lib is None or not re.fullmatch(r"[0-9a-f]{32}", item) or not (lib / f"{item}.json").exists():
        raise HTTPException(status_code=404, detail="no such design")
    return json.loads((lib / f"{item}.json").read_text())


@app.post("/api/library")
def library_add(body: dict):
    import time
    import uuid
    lib = _library()
    if lib is None:
        _bad(ValueError("this server keeps no shared library (set ENCLOSURE_DATA_DIR)"))
    name = str(body.get("name", "")).strip()[:80]
    if not name:
        _bad(ValueError("give the design a name"))
    design = body.get("design") or {}
    part = body.get("part")
    try:
        if part:  # a part's settings: only ones that build go in
            from . import hardware
            kind, params = _part_params(part)
            hardware.make(kind, **params)
            record = {"part": {"kind": kind, "params": params}}
        else:
            spec_from(dict(design))  # only boxes that build go in
            record = {"design": design}
    except (ValueError, TypeError) as e:
        _bad(e)
    item = uuid.uuid4().hex
    (lib / f"{item}.json").write_text(json.dumps({"name": name, "by": str(body.get("by", "")).strip()[:60],
                                                  "at": int(time.time() * 1000), **record}) + "\n")
    return {"id": item}


@app.delete("/api/library/{item}")
def library_delete(item: str):
    lib = _library()
    if lib is None or not re.fullmatch(r"[0-9a-f]{32}", item):
        raise HTTPException(status_code=404, detail="no such design")
    (lib / f"{item}.json").unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/onshape")
def to_onshape(body: dict, request: Request, response: Response):
    """Send the quick box's Onshape feature to a new Onshape document (the visitor's own account
    when Onshape sign-in is set up)."""
    from . import onshape, onshape_push
    conn = _os_conn(request)
    try:
        spec = spec_from(body)
        text, skipped = onshape.feature_studio(spec)
        L, W, H = spec.inner
        out = onshape_push.push(text, f"EncloSURE box {L:g}x{W:g}x{H:g}", conn=conn)
        out["skipped"] = skipped
        return out
    except onshape_push.NeedLogin as e:
        _need_login(e, request, response)
    except (ValueError, RuntimeError) as e:
        _bad(e)
    finally:
        _os_keep(conn, request, response)


@app.post("/api/onshape/update")
def onshape_update(body: dict, request: Request, response: Response):
    """Change the box in the Onshape document Send made, keeping the user's later features."""
    from . import onshape, onshape_push
    conn = _os_conn(request)
    ids = body.pop("onshape_ids", None)
    if not isinstance(ids, dict):
        _bad(ValueError("no Onshape document to update: send the box first"))
    try:
        spec = spec_from(body)
        text, skipped = onshape.feature_studio(spec)
        out = onshape_push.update(ids, text, conn=conn)
        out["skipped"] = skipped
        return out
    except onshape_push.NeedLogin as e:
        _need_login(e, request, response)
    except (ValueError, RuntimeError, KeyError) as e:
        _bad(e)
    finally:
        _os_keep(conn, request, response)


# ---- Onshape sign-in: each visitor connects their own account (when ONSHAPE_CLIENT_ID is set) ----
_OS_COOKIE = "enclosure_onshape"
_OS_STATE = "enclosure_onshape_state"


def _fernet():
    """Encrypts the visitor's Onshape tokens into their cookie. The key comes from ENCLOSURE_SECRET,
    or else from the OAuth client secret, which never leaves the server."""
    import hashlib
    from cryptography.fernet import Fernet
    secret = os.environ.get("ENCLOSURE_SECRET") or os.environ["ONSHAPE_CLIENT_SECRET"]
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"enclosure-onshape-cookie:" + secret.encode()).digest()))


def _https(request: Request) -> bool:
    return (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip() == "https"


def _redirect_uri(request: Request) -> str:
    if os.environ.get("ONSHAPE_REDIRECT_URI"):
        return os.environ["ONSHAPE_REDIRECT_URI"]
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{'https' if _https(request) else 'http'}://{host}/api/onshape/callback"


def _os_conn(request: Request):
    """Who to call Onshape as: the visitor's own account (OAuth), or the server's API keys when
    sign-in is not set up. With sign-in set up, never the server's keys."""
    from . import onshape_push
    if not onshape_push.oauth_configured():
        return onshape_push.Conn() if onshape_push.keys_configured() else None
    raw = (request.cookies.get(_OS_COOKIE) or "").strip('"') if request is not None else ""
    try:
        token = json.loads(_fernet().decrypt((raw + "=" * (-len(raw) % 4)).encode())) if raw else None
    except Exception:  # an old or tampered cookie: connect again
        token = None
    if not token or not token.get("access_token"):
        raise HTTPException(status_code=401, detail="connect your Onshape account first (Connect your Onshape account, next to Send to Onshape)")
    return onshape_push.Conn(token)


def _set_os_cookie(response: Response, request: Request, token: dict) -> None:
    # Without the base64 padding: '=' would make the cookie value quoted, which some parsers keep.
    response.set_cookie(_OS_COOKIE, _fernet().encrypt(json.dumps(token).encode()).decode().rstrip("="), max_age=60 * 60 * 24 * 30,
                        httponly=True, secure=_https(request), samesite="lax", path="/")


def _os_keep(conn, request: Request, response: Response) -> None:
    """Store a refreshed token back in the visitor's cookie."""
    if conn is not None and conn.oauth and conn.changed and conn.token:
        _set_os_cookie(response, request, conn.token)


def _need_login(e: Exception, request: Request, response: Response):
    response.delete_cookie(_OS_COOKIE, path="/")
    raise HTTPException(status_code=401, detail=str(e) or "connect your Onshape account first") from None


@app.get("/api/onshape/login", include_in_schema=False)
def onshape_login(request: Request, next: str = "/"):
    """Start connecting the visitor's Onshape account; Onshape sends them back to /api/onshape/callback."""
    import secrets
    from . import onshape_push
    if not onshape_push.oauth_configured():
        raise HTTPException(status_code=404, detail="Onshape sign-in is not set up on this server")
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(onshape_push.authorize_url(_redirect_uri(request), state))
    r.set_cookie(_OS_STATE, f"{state}|{next}", max_age=600, httponly=True, secure=_https(request), samesite="lax", path="/")
    return r


@app.get("/api/onshape/callback", include_in_schema=False)
def onshape_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    from . import onshape_push
    saved, _, next = (request.cookies.get(_OS_STATE) or "").partition("|")
    page = next if next.startswith("/") and not next.startswith("//") else "/"
    if error:
        return RedirectResponse(page)
    if not state or not saved or not secrets_equal(state, saved) or not code:
        raise HTTPException(status_code=400, detail="Onshape sign-in expired or was started elsewhere: try Connect again")
    try:
        token = onshape_push.exchange(code, _redirect_uri(request))
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    r = RedirectResponse(page)
    r.delete_cookie(_OS_STATE, path="/")
    _set_os_cookie(r, request, token)
    return r


def secrets_equal(a: str, b: str) -> bool:
    import secrets
    return secrets.compare_digest(a.encode(), b.encode())


@app.get("/api/onshape/me")
def onshape_me(request: Request, response: Response):
    """Whether this visitor has connected Onshape, and as whom."""
    from . import onshape_push
    mode = onshape_push.mode()
    if mode != "oauth":
        return {"mode": mode, "connected": mode == "keys", "name": ""}
    try:
        conn = _os_conn(request)
    except HTTPException:
        return {"mode": mode, "connected": False, "name": ""}
    try:
        name = onshape_push.whoami(conn)
    except onshape_push.NeedLogin:
        response.delete_cookie(_OS_COOKIE, path="/")
        return {"mode": mode, "connected": False, "name": ""}
    _os_keep(conn, request, response)
    return {"mode": mode, "connected": True, "name": name}


@app.post("/api/onshape/logout")
def onshape_logout(response: Response):
    """Forget this visitor's Onshape connection (their cookie). To revoke EncloSURE's access entirely,
    use Onshape: My account > Applications."""
    response.delete_cookie(_OS_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/health")
def health():
    from . import drawing
    try:
        drawing.find_draftwright()
        dw = True
    except RuntimeError:
        dw = False
    from . import onshape_push
    from . import plate
    return {"ok": True, "draftwright": dw, "library": _library() is not None, "onshape": onshape_push.enabled(), "onshape_mode": onshape_push.mode(),
            "slicer": bool(plate.slicer()), "slicer_error": plate.LAST_ERROR or None}


@app.post("/api/drawing")
def make_drawing(body: dict):
    """ASME or ISO drawings of the quick box's base and lid, as PDF and SVG."""
    from . import drawing
    standard = body.get("standard", "asme")
    try:
        spec = spec_from(body)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            boxmod.write(spec, d / "box", stl=False)
            r = drawing.make(d / "box", d / "out", standard, _title(body), "pdf,svg")
            (d / "out" / "review.txt").write_text("\n".join(r["review"]) + "\n" if r["review"] else "No problems found.\n")
            for j in (d / "out").glob("*.drawing.json"):
                j.unlink()
            return _zip(d / "out", f"enclosure_drawings_{standard}")
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/describe")
async def describe_box(text: str = Form(""), pcb: UploadFile | None = File(None)):
    from . import describe
    text = text[:600]
    if not text.strip() and (pcb is None or not pcb.filename):
        _bad(ValueError("describe the project first"))
    try:
        with tempfile.TemporaryDirectory() as d:
            pcb_path = await _save(pcb, Path(d) / "board.kicad_pcb")
            r = describe.make(text, pcb=pcb_path)
        return {"spec": asdict(r["spec"]), "notes": r["notes"], "kicad_pcb": r["kicad_pcb"]}
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/assembly")
def make_assembly(body: dict):
    """An exploded assembly drawing and parts list for the quick box (a plate stands in for the board)."""
    from . import assembly
    try:
        spec = spec_from(body)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            r = assembly.make(spec, d / "a", None, body.get("standard", "asme"))
            out = d / "out"
            out.mkdir()
            for key, name in (("drawing", "assembly_drawing.pdf"), ("parts_list", "parts_list.csv"), ("step", "exploded.step")):
                if key in r["files"]:
                    Path(r["files"][key]).rename(out / name)
            if r["notes"]:
                (out / "notes.txt").write_text("\n".join(r["notes"]) + "\n")
            return _zip(out, "enclosure_assembly")
    except (ValueError, RuntimeError) as e:
        _bad(e)


def _costed(spec, body):
    from . import assembly, costing
    made = boxmod.build(spec)
    _, bom = assembly.exploded(spec, made)
    try:
        per_kg = float(body.get("filament_per_kg") or costing.FILAMENT_PER_KG)
    except (TypeError, ValueError):
        per_kg = costing.FILAMENT_PER_KG
    est = made.get("estimate")
    if body.get("slice"):
        from . import plate
        with tempfile.TemporaryDirectory() as d:
            r = plate.write(plate.box_items(spec, made), Path(d), material=spec.material)
        if r.get("slicer"):
            sl = r["slicer"]
            est = {**(est or {}), "grams": sl["grams"], "hours": sl["hours"], "source": sl["settings"]}
            made = {**made, "estimate": est}
    return made, costing.price(bom, est, per_kg)


@app.post("/api/bom")
def costed_bom(body: dict):
    """The parts list with DigiKey suggestions and prices, and the plastic's cost."""
    try:
        _, cost = _costed(spec_from(body), body)
        return cost
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.post("/api/summary")
def summary_pdf(body: dict):
    """A one-page PDF of the box: picture, sizes, costed parts, print plan, checks."""
    from . import summary
    try:
        spec = spec_from(body)
        made, cost = _costed(spec, body)
        title = str((body.get("title") or {}).get("title") or "EncloSURE box")[:60]
        pdf = summary.make(spec, made, cost, None, title, "in" if body.get("units") == "in" else "mm")
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="enclosure_summary.pdf"'})
    except (ValueError, RuntimeError) as e:
        _bad(e)


@app.get("/api/coupon")
def fit_coupon():
    from . import coupon
    with tempfile.TemporaryDirectory() as d:
        coupon.write(d)
        return _zip(Path(d), "fit_test_coupon")


async def _stacked(d: Path, solids: list, board2, pcb2, gap: float, dx: float, dy: float, specs: dict):
    """The board with a second one stacked on it, when a second board was uploaded."""
    from . import frompcb
    step2 = await _save(board2, d / "board2.step")
    pcb2_path = await _save(pcb2, d / "board2.kicad_pcb")
    if step2 is None and pcb2_path is None:
        return solids, []
    if not 0 <= gap <= 100:
        raise ValueError("stack_gap: 0 to 100 mm between the boards")
    top, notes = frompcb.board_solids(step2, pcb2_path if step2 is None else None, specs)
    out, more = frompcb.stack(solids, top, gap, (dx, dy))
    return out, notes + more


@app.post("/api/frompcb")
async def from_board(board: UploadFile | None = File(None), pcb: UploadFile | None = File(None),
                     parts: UploadFile | None = File(None), lid: str = Form("screw"), wall: float = Form(2.0),
                     board2: UploadFile | None = File(None), pcb2: UploadFile | None = File(None),
                     stack_gap: float = Form(11.0), stack_dx: float = Form(0.0), stack_dy: float = Form(0.0),
                     edge_gap: float = Form(1.0), standoff_height: float = Form(5.0), headroom: float = Form(2.0)):
    """A quick box designed around a board, checked with the board in it."""
    from . import frompcb, parts as partsmod
    try:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            step = await _save(board, d / "board.step")
            pcb_path = await _save(pcb, d / "board.kicad_pcb")
            parts_path = await _save(parts, d / "parts.json")
            st = frompcb.Settings(lid=lid, wall=wall, edge_gap=edge_gap, standoff_height=standoff_height, headroom=headroom)
            specs = partsmod.load(parts_path) if parts_path else {}
            solids, first_notes = frompcb.board_solids(step, pcb_path if step is None else None, specs)
            solids, stack_notes = await _stacked(d, solids, board2, pcb2, stack_gap, stack_dx, stack_dy, specs)
            r = frompcb.make(solids, st, specs, partsmod.from_board(pcb_path) if step is not None and pcb_path else None)
            r["notes"] = first_notes + stack_notes + r["notes"]
            j = r["fit"].to_json()
            return {"spec": asdict(r["spec"]), "notes": r["notes"], "fits": j["fits"], "errors": j["errors"],
                    "warnings": j["warnings"], "findings": j["findings"]}
    except (ValueError, RuntimeError) as e:
        _bad(e)


# ---------- Printer: slice with this computer's Bambu Studio and send it to the printer at home ----------

def _printer_pin(request: Request, control: bool = True) -> None:
    """Every call that touches the printer carries the PIN (BAMBU_PRINT_PIN) in X-Printer-Pin. Starting,
    stopping, status and the camera also need Developer Mode; copying a file does not."""
    from . import printer
    if not printer.copy_enabled():
        raise HTTPException(status_code=403, detail="the printer isn't set up on this server: set BAMBU_HOST, BAMBU_ACCESS_CODE "
                                                    "and BAMBU_PRINT_PIN")
    if control and not printer.control_enabled():
        raise HTTPException(status_code=403, detail="that needs the printer in Developer Mode (BAMBU_DEVELOPER_MODE=1 and BAMBU_SERIAL); "
                                                    "on the cloud, use Bambu Handy")
    if not printer.pin_ok(request.headers.get("x-printer-pin")):
        import time as _t
        _t.sleep(2)  # slows guessing
        raise HTTPException(status_code=401, detail="wrong printer PIN")


@app.get("/api/printer/info")
def printer_info(machine: str = ""):
    from . import bambu_slice, onshape_push, printer
    exe, _ = bambu_slice.find_studio()
    out = {"slicer": bool(exe), "printer": {"configured": printer.configured(), "copy": printer.copy_enabled(),
                                            "control": printer.control_enabled(), "developer_mode": printer.developer_mode(),
                                            "model": printer.model(), "name": printer.MODELS[printer.model()]},
           "onshape": onshape_push.mode(), "docks": printer.H3C_DOCKS if printer.model() == "h3c" else 16}
    if exe:
        out["presets"] = printer.presets(machine or None)
    return out


@app.post("/api/printer/slice")
async def printer_slice(request: Request, file: UploadFile | None = File(None), onshape_url: str = Form(""), plate: str = Form(""),
                        machine: str = Form(...), process: str = Form(...), filament: str = Form(...), orient: int = Form(0),
                        name: str = Form("")):
    """Start slicing: an uploaded model, an Onshape Part Studio, or the page's print plate (its JSON)."""
    from . import printer
    settings = {"machine": machine, "process": process, "filament": filament, "orient": bool(orient)}
    picked = [k for k, v in (("file", file is not None and file.filename), ("onshape", onshape_url.strip()), ("plate", plate.strip())) if v]
    if len(picked) != 1:
        _bad(ValueError("give one model: a file, an Onshape link or the print plate"))
    source = picked[0]
    bed = printer.machine_bed(machine)
    if source == "file":
        data = await file.read()
        job_id, d = printer.new_job(name or file.filename, "file", settings)
        fname = file.filename

        def make_input(folder):
            return printer.model_input(folder, fname, data, bed)
    elif source == "onshape":
        from . import onshape_push
        try:
            onshape_push.parse_link(onshape_url)
        except ValueError as e:
            _bad(e)
        conn = _os_conn(request)
        if conn is None:
            _bad(ValueError("Onshape isn't set up on this server"))
        if conn.oauth and conn.token.get("expires_at", 0) < __import__("time").time() + 900:
            try:  # a fresh token now, so the export in the background doesn't have to refresh it
                onshape_push.refresh(conn)
            except onshape_push.NeedLogin as e:
                raise HTTPException(status_code=401, detail=str(e)) from None
        job_id, d = printer.new_job(name or "onshape_part", "onshape", settings)
        url = onshape_url.strip()

        def make_input(folder):
            step = folder / "model.step"
            onshape_push.export_step(url, step, conn=conn)
            info = printer.step_to_3mf(step, folder / "model.3mf", bed)
            if info["notes"]:
                printer._update(folder, notes=info["notes"])
            return folder / "model.3mf"
        printer.start(job_id, d, make_input)
        out = JSONResponse({"job": printer.read_job(job_id)})
        _os_keep(conn, request, out)
        return out
    else:
        try:
            body = json.loads(plate)
            if not isinstance(body, dict):
                raise ValueError("the print plate didn't come through")
        except ValueError as e:
            _bad(e)
        job_id, d = printer.new_job(name or "print_plate", "plate", settings)

        def make_input(folder):
            from . import plate as platemod
            with _PART_LOCK:
                laid = platemod.make(_plate_items(body), bed)
            out = folder / "model.3mf"
            platemod.export_3mf(laid["plates"][0], out)
            left = sum(len(p) for p in laid["plates"][1:])
            notes = list(laid["checks"]) + ([f"{left} part{'s' if left != 1 else ''} didn't fit on one plate and were left off"] if left else [])
            if notes:
                printer._update(folder, notes=notes)
            return out
    printer.start(job_id, d, make_input)
    return {"job": printer.read_job(job_id)}


@app.get("/api/printer/jobs")
def printer_jobs():
    from . import printer
    return {"jobs": printer.list_jobs()}


def _job(job_id: str) -> dict:
    from . import printer
    try:
        return printer.read_job(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@app.get("/api/printer/jobs/{job_id}")
def printer_job(job_id: str):
    return _job(job_id)


@app.get("/api/printer/jobs/{job_id}/thumb")
def printer_job_thumb(job_id: str):
    from . import printer
    job = _job(job_id)
    try:
        return Response(printer.thumbnail(job), media_type="image/png", headers={"Cache-Control": "max-age=3600"})
    except (KeyError, OSError, TypeError, ValueError, zipfile.BadZipFile):
        raise HTTPException(status_code=404, detail="no picture for that job") from None


@app.get("/api/printer/jobs/{job_id}/file")
def printer_job_file(job_id: str):
    from . import printer
    job = _job(job_id)
    try:
        path = printer.sliced_path(job)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@app.get("/api/printer/jobs/{job_id}/log")
def printer_job_log(job_id: str):
    from . import printer
    _job(job_id)
    p = printer._job_dir(job_id) / "slice_log.txt"
    return Response(p.read_text(encoding="utf-8") if p.exists() else "", media_type="text/plain")


@app.post("/api/printer/jobs/{job_id}/print")
def printer_job_print(job_id: str, body: dict, request: Request):
    """Copy the sliced job to the printer and start it. body: {slots: {"1": 3}, plate_clear: true, timelapse, bed_leveling}."""
    from . import printer
    _printer_pin(request)
    _job(job_id)
    try:
        slots = {int(k): int(v) for k, v in (body.get("slots") or {}).items()}
        return printer.send(job_id, slots, body)
    except (ValueError, TypeError) as e:
        _bad(e if isinstance(e, ValueError) else ValueError(str(e)))
    except printer.PrinterError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


@app.post("/api/printer/jobs/{job_id}/copy")
def printer_job_copy(job_id: str, request: Request):
    """Copy the sliced job to the printer's storage without starting it: start it from Bambu Handy."""
    from . import printer
    _printer_pin(request, control=False)
    _job(job_id)
    try:
        return printer.copy(job_id)
    except ValueError as e:
        _bad(e)
    except printer.PrinterError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


@app.post("/api/printer/pin")
def printer_pin_check(request: Request):
    _printer_pin(request, control=False)
    return {"ok": True}


@app.get("/api/printer/status")
def printer_status(request: Request):
    from . import printer
    _printer_pin(request)
    try:
        return printer.status()
    except printer.PrinterError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


@app.post("/api/printer/control")
def printer_control(body: dict, request: Request):
    from . import printer
    _printer_pin(request)
    try:
        return printer.control(str(body.get("action") or ""))
    except ValueError as e:
        _bad(e)
    except printer.PrinterError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


@app.get("/api/printer/camera")
def printer_camera(request: Request):
    from . import printer
    _printer_pin(request)
    try:
        return Response(printer.camera_jpeg(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except (printer.PrinterError, OSError) as e:
        raise HTTPException(status_code=502, detail=str(e)) from None


@app.exception_handler(HTTPException)
def _errors(request, exc: HTTPException):
    return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)


def serve(host: str = "127.0.0.1", port: int = 8000):
    import uvicorn
    uvicorn.run(app, host=host, port=port)


if _PRINTQUOTE.is_dir():
    app.mount("/quote", StaticFiles(directory=_PRINTQUOTE, html=True), name="printquote")
else:
    @app.get("/quote/", include_in_schema=False, response_class=HTMLResponse)
    def printquote_missing():
        return ("<!doctype html><title>PrintQuote</title><p style='font-family:sans-serif;padding:2em'>PrintQuote is not "
                "bundled in this copy of EncloSURE. The Docker image builds it; to run it here, build "
                "<a href='https://github.com/ethanmarshall/printquote'>PrintQuote</a> and set PRINTQUOTE_DIST to its dist folder.</p>")
