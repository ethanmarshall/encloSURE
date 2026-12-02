"""Optimize a part for 3D printing: measure it, have an AI model recommend changes with a reason for
each, and apply the ones the person accepts.

The flow has three steps, each one usable on its own:

1. analyze(): the part (STL, OBJ, 3MF or STEP) is measured the way a slicer would see it: size,
   overhang area that needs support, bed contact, walls thinner than two lines, and for STEP files
   the holes and bottom edges. A handful of ways to lay it on the bed are scored, and two pictures
   are drawn with the overhangs in red.
2. recommend(): the numbers and pictures go to the model with a fixed list of operations this file
   can carry out (OPS). The model picks which to use, sets their values and says why. Its answer is
   checked: unknown operations are dropped and every value is clamped to the operation's range.
   Without an API key (or if the model fails), simple rules (rules()) make the same kind of list.
3. apply(): the accepted operations are carried out in a fixed order (turn it, repair, CAD edits,
   flatten, split) and the part is measured again, and sliced before and after when PrusaSlicer is
   here.

Mesh files can only be turned, repaired and cut. STEP files are edited as real CAD solids
(build123d), so they can also get a bottom chamfer, teardrop holes, hole compensation and rounded
corners. Everything is in millimetres with Z up.
"""

from __future__ import annotations

import base64
import io
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MAX_BYTES = 60 * 1024 * 1024
MAX_STEP_BYTES = 30 * 1024 * 1024
KINDS = {".stl": "stl", ".obj": "obj", ".3mf": "3mf", ".step": "step", ".stp": "step"}
OVERHANG_DEG = 45.0          # faces tipped further than this past vertical need support
COS_OVER = math.cos(math.radians(OVERHANG_DEG)) + 0.01   # a 45° chamfer prints fine: only past it
NOZZLE = 0.4
THIN = 2 * NOZZLE            # walls under two lines print badly or not at all
BRIDGE = 10.0                # a flat ceiling up to this wide prints as a bridge, no support
GOALS = {"balanced": "Balanced", "strength": "Strongest part", "speed": "Fastest print, least plastic",
         "looks": "Best looking surfaces", "support": "Least support", "material": "Least plastic, still strong enough"}
SLICE_LOCK = None             # the web server's lock around PrusaSlicer, set by web.py
BED_HEIGHT = {"prusa-mk4": 220, "prusa-mini": 180, "bambu-x1": 256, "bambu-h3c": 325, "ender-3": 250, "prusa-xl": 360, "voron-350": 340}

# What can be done to a part. "step": only for STEP files. Each parameter has a range the model's
# (or the person's) value is clamped to.
OPS: dict[str, dict] = {
    "orient": {"label": "Turn it on the bed", "step": False,
               "params": {"pose": {"type": "pose", "label": "Lay it"}}},
    "repair": {"label": "Repair the mesh", "step": False, "mesh_only": True, "params": {}},
    "chamfer_bottom": {"label": "Chamfer the bottom edges", "step": True,
                       "params": {"size": {"type": "number", "label": "Chamfer", "min": 0.2, "max": 2.0, "step": 0.1, "unit": "mm", "default": 0.4}}},
    "teardrop": {"label": "Teardrop the sideways holes", "step": True,
                 "params": {"max_d": {"type": "number", "label": "Holes up to", "min": 1, "max": 40, "step": 0.5, "unit": "mm", "default": 12}}},
    "hole_comp": {"label": "Open up the upright holes", "step": True,
                  "params": {"extra": {"type": "number", "label": "Add to diameter", "min": 0.05, "max": 0.8, "step": 0.05, "unit": "mm", "default": 0.2},
                             "max_d": {"type": "number", "label": "Holes up to", "min": 1, "max": 40, "step": 0.5, "unit": "mm", "default": 12}}},
    "fillet_vertical": {"label": "Round the upright corners", "step": True,
                        "params": {"radius": {"type": "number", "label": "Radius", "min": 0.5, "max": 10, "step": 0.5, "unit": "mm", "default": 2}}},
    "flatten": {"label": "Flatten the base", "step": False,
                "params": {"depth": {"type": "number", "label": "Cut off", "min": 0.1, "max": 5, "step": 0.1, "unit": "mm", "default": 0.6}}},
    "split": {"label": "Split into two pieces", "step": False,
              "params": {"axis": {"type": "choice", "label": "Cut across", "options": ["x", "y", "z"], "default": "z"},
                         "at": {"type": "number", "label": "At", "min": 0, "max": 2000, "step": 1, "unit": "mm from the low end", "default": 0}}},
    "layer": {"label": "Layer height", "setting": True,
              "params": {"value": {"type": "number", "label": "Layer height", "min": 0.08, "max": 0.32, "step": 0.02, "unit": "mm", "default": 0.2}}},
    "walls": {"label": "Wall count", "setting": True,
              "params": {"value": {"type": "number", "label": "Walls", "min": 1, "max": 8, "step": 1, "unit": "lines", "default": 2}}},
    "infill": {"label": "Infill", "setting": True,
               "params": {"value": {"type": "number", "label": "Infill", "min": 0, "max": 100, "step": 1, "unit": "%", "default": 15},
                          "pattern": {"type": "choice", "label": "Pattern", "options": ["grid", "gyroid", "cubic", "rectilinear", "honeycomb", "adaptivecubic", "lightning"], "default": "grid"}}},
    "shells": {"label": "Top and bottom layers", "setting": True,
               "params": {"top": {"type": "number", "label": "Top layers", "min": 0, "max": 12, "step": 1, "unit": "layers", "default": 4},
                          "bottom": {"type": "number", "label": "Bottom layers", "min": 0, "max": 12, "step": 1, "unit": "layers", "default": 3}}},
    "supports": {"label": "Supports", "setting": True,
                 "params": {"on": {"type": "bool", "label": "Use supports", "default": True}}},
    "brim": {"label": "Brim", "setting": True,
             "params": {"width": {"type": "number", "label": "Brim width", "min": 0, "max": 15, "step": 1, "unit": "mm", "default": 5}}},
    "note": {"label": "Change in your CAD", "advice": True, "params": {}},
}
ORDER = ["orient", "repair", "teardrop", "hole_comp", "fillet_vertical", "chamfer_bottom", "flatten", "split"]
DEFAULTS = {"layer": 0.2, "walls": 2, "infill": 15, "pattern": "grid", "supports": None, "brim": 0, "top": None, "bottom": None}
USED = {"walls": 2, "infill": 15, "pattern": "grid"}   # how the person printed it, when they don't say


# ---------------------------------------------------------------- loading

@dataclass
class Part:
    name: str
    kind: str             # stl, obj, 3mf, step
    mesh: object          # trimesh.Trimesh, mm, as uploaded
    shape: object = None  # build123d shape for STEP files


def _ext(name: str) -> str:
    return Path(name or "").suffix.lower()


def load(data: bytes, name: str) -> Part:
    """The file as a mesh (and, for STEP, a CAD solid), or ValueError with what's wrong."""
    import trimesh
    ext = _ext(name)
    if ext not in KINDS:
        raise ValueError("send an STL, OBJ, 3MF or STEP file")
    kind = KINDS[ext]
    if not data:
        raise ValueError("the file is empty")
    if len(data) > (MAX_STEP_BYTES if kind == "step" else MAX_BYTES):
        raise ValueError(f"the file is over {(MAX_STEP_BYTES if kind == 'step' else MAX_BYTES) // (1024 * 1024)} MB")
    shape = None
    if kind == "step":
        from build123d import import_step
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "part.step"
            p.write_bytes(data)
            try:
                shape = import_step(str(p))
            except Exception as e:
                raise ValueError(f"the STEP file couldn't be read ({str(e)[:120] or type(e).__name__})") from None
        if not shape.solids():
            raise ValueError("the STEP file has no solid bodies (only surfaces or wires)")
        mesh = mesh_of(shape)
    else:
        try:
            mesh = trimesh.load(io.BytesIO(data), file_type=kind, force="mesh")
        except Exception as e:
            raise ValueError(f"the {kind.upper()} file couldn't be read ({str(e)[:120] or type(e).__name__})") from None
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError("the file has no triangles in it")
    if not np.isfinite(mesh.vertices).all():
        raise ValueError("the file has invalid coordinates")
    ext_ = mesh.extents
    if max(ext_) < 0.5:
        raise ValueError(f"the part is only {max(ext_):.2f} mm across: was it saved in metres or inches? This tool reads millimetres")
    if max(ext_) > 3000:
        raise ValueError(f"the part is {max(ext_):.0f} mm across, more than any printer: was it saved in microns?")
    return Part(name=Path(name).name, kind=kind, mesh=mesh, shape=shape)


def mesh_of(shape):
    """A CAD shape as a trimesh, fine enough to measure and slice."""
    import trimesh
    from build123d import export_stl
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "part.stl"
        export_stl(shape, str(p), tolerance=0.02, angular_tolerance=0.2)
        return trimesh.load(str(p), file_type="stl", force="mesh")


def stl_bytes(mesh) -> bytes:
    return mesh.export(file_type="stl")


def preview_stl(mesh, faces: int = 150_000) -> bytes:
    """The mesh for the page's 3D view, thinned out if it's very fine."""
    if len(mesh.faces) > faces:
        try:
            mesh = mesh.simplify_quadric_decimation(face_count=faces)
        except Exception:
            pass
    return stl_bytes(mesh)


# ---------------------------------------------------------------- geometry helpers

def on_bed(mesh):
    """A copy resting on z = 0 with its footprint centred on the origin."""
    m = mesh.copy()
    lo, hi = m.bounds
    m.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    return m


def rot_to_down(n) -> np.ndarray:
    """The rotation that turns direction *n* to point straight down (-Z)."""
    a = np.asarray(n, float)
    a = a / np.linalg.norm(a)
    b = np.array([0.0, 0.0, -1.0])
    v, c = np.cross(a, b), float(a @ b)
    if c > 1 - 1e-9:
        return np.eye(3)
    if c < -1 + 1e-9:                      # pointing up: half a turn about X
        return np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1 / (1 + c))


def check_rot(r) -> np.ndarray:
    """A 3x3 rotation from a client, or ValueError."""
    try:
        m = np.asarray(r, float).reshape(3, 3)
    except (ValueError, TypeError):
        raise ValueError("orient: the rotation must be 3 x 3 numbers") from None
    if not np.isfinite(m).all() or not np.allclose(m @ m.T, np.eye(3), atol=1e-3) or abs(np.linalg.det(m) - 1) > 1e-3:
        raise ValueError("orient: that isn't a rotation")
    u, _, vt = np.linalg.svd(m)           # tidy the rounding
    return u @ vt


def rotated(mesh, r):
    m = mesh.copy()
    t = np.eye(4)
    t[:3, :3] = r
    m.apply_transform(t)
    return m


# ---------------------------------------------------------------- measuring

def measure(mesh, printer: str = "") -> dict:
    """What a slicer would see with the part resting on the bed as it is turned now."""
    from . import plate
    m = on_bed(mesh)
    n, area, c = m.face_normals, m.area_faces, m.triangles_center
    nz = n[:, 2]
    over = (nz < -COS_OVER) & (c[:, 2] > 0.25)
    bridged = bridges(m) & over
    over &= ~bridged
    proj = area[over] * -nz[over]
    contact = float(area[(nz < -0.999) & (c[:, 2] < 0.05)].sum())
    size = m.extents
    bed = plate.BEDS.get(printer)
    fits = True
    if bed:
        fits = ((size[0] <= bed[0] and size[1] <= bed[1]) or (size[1] <= bed[0] and size[0] <= bed[1])) and size[2] <= BED_HEIGHT.get(printer, 1e9)
    return {
        "size_mm": [round(float(x), 2) for x in size],
        "height_mm": round(float(size[2]), 2),
        "overhang_area_mm2": round(float(area[over].sum()), 1),
        "support_footprint_mm2": round(float(proj.sum()), 1),
        "support_volume_cm3": round(float((proj * c[over, 2]).sum()) / 1000, 2),   # upper bound: supports reaching down to the bed
        "bed_contact_mm2": round(contact, 1),
        "bridge_area_mm2": round(float(area[bridged].sum()), 1),
        "tip_ratio": round(float(size[2] / math.sqrt(contact)), 2) if contact > 1 else None,
        "fits_bed": bool(fits),
    }


def bridges(m) -> np.ndarray:
    """Faces of flat, downward ceilings narrow enough (BRIDGE) to print as bridges: per face, True/False."""
    import trimesh
    out = np.zeros(len(m.faces), bool)
    try:
        facets, normals = m.facets, m.facets_normal
    except Exception:
        return out
    for fs, nv in zip(facets, normals):
        if nv[2] > -0.999:
            continue
        pts = m.vertices[np.unique(m.faces[fs])][:, :2]
        if len(pts) < 3 or m.triangles_center[fs[0], 2] < 0.25:
            continue
        try:
            _, ext = trimesh.bounds.oriented_bounds_2D(pts)
        except Exception:
            continue
        if min(ext) <= BRIDGE:
            out[fs] = True
    # Single flat triangles aren't in any facet: treat a lone flat down-facing triangle by its own size.
    lone = np.ones(len(m.faces), bool)
    for fs in facets:
        lone[fs] = False
    flat = lone & (m.face_normals[:, 2] < -0.999) & (m.triangles_center[:, 2] > 0.25)
    for i in np.nonzero(flat)[0]:
        tri = m.triangles[i][:, :2]
        edges = np.linalg.norm(tri - np.roll(tri, 1, axis=0), axis=1)
        if 2 * m.area_faces[i] / max(edges.max(), 1e-9) <= BRIDGE:   # the triangle's height across its longest side
            out[i] = True
    return out


def thickness(mesh, samples: int = 2500, seed: int = 1) -> dict:
    """Wall thickness from points scattered over the surface: for a point, the nearest point on a
    face looking the other way, straight through the part. Reports the thin share of the surface."""
    import trimesh
    from scipy.spatial import cKDTree
    pts, fid = trimesh.sample.sample_surface(mesh, max(8000, samples * 8), seed=seed)
    nrm = mesh.face_normals[fid]
    tree = cKDTree(pts)
    rng = np.random.default_rng(seed)
    pick = rng.choice(len(pts), size=min(samples, len(pts)), replace=False)
    reach = 3.0
    found = []
    for i in pick:
        p, nv = pts[i], nrm[i]
        idx = tree.query_ball_point(p, reach)
        if len(idx) < 2:
            continue
        q, nq = pts[idx], nrm[idx]
        d = q - p
        t = -(d @ nv)                              # distance in through the wall
        lat = np.linalg.norm(d + np.outer(t, nv), axis=1)
        ok = (t > 0.02) & ((nq @ nv) < -0.7) & (lat < np.maximum(0.3, 0.35 * t))
        if ok.any():
            found.append(float(t[ok].min()))
    if not found:
        return {"min_mm": None, "thin_share": 0.0, "sampled": int(len(pick))}
    arr = np.array(found)
    return {"min_mm": round(float(arr.min()), 2), "thin_share": round(float((arr < THIN).sum()) / len(pick), 3),
            "sampled": int(len(pick)), "limit_mm": THIN}


def _direction_name(d) -> str:
    """Which side of the part (as uploaded) points along *d*."""
    names = {(0, 0, -1): "on its bottom", (0, 0, 1): "upside down", (0, -1, 0): "on its front",
             (0, 1, 0): "on its back", (-1, 0, 0): "on its left side", (1, 0, 0): "on its right side"}
    for k, v in names.items():
        if float(np.dot(d, k)) > 0.999:
            return v
    return "tilted"


def poses(mesh, printer: str = "", goal: str = "balanced", keep: int = 6) -> list[dict]:
    """Ways to lay the part on the bed: as uploaded, each side down, and its biggest flat faces down;
    scored for the goal and the best few kept (as uploaded is always kept)."""
    cands: list[tuple[str, np.ndarray]] = [("as uploaded", np.eye(3))]
    for d in [(0, 0, -1), (0, 0, 1), (0, -1, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0)]:
        cands.append((_direction_name(d), rot_to_down(d)))
    try:
        fa, fn = mesh.facets_area, mesh.facets_normal
        total = mesh.area
        for i in np.argsort(fa)[::-1][:8]:
            if fa[i] < 0.02 * total:
                break
            cands.append((f"on its flat face of {fa[i] / 100:.1f} cm²" + ("" if _direction_name(fn[i]) == "tilted" else f" ({_direction_name(fn[i])})"), rot_to_down(fn[i])))
    except Exception:
        pass
    out, seen = [], []
    for label, r in cands:
        down = r.T @ np.array([0, 0, -1.0])        # which way in the original part ends up facing the bed
        if any(float(down @ s) > 0.999 for s in seen):
            continue
        seen.append(down)
        m = measure(rotated(mesh, r), printer)
        out.append({"label": label, "rot": [[round(float(x), 9) for x in row] for row in r], "metrics": m,
                    "score": round(_score(m, goal), 3)})
    first = out[0]
    rest = sorted(out[1:], key=lambda p: p["score"])
    kept = [first] + rest[: keep - 1]
    kept.sort(key=lambda p: p["score"])
    for i, p in enumerate(kept):
        p["id"] = f"P{i + 1}"
    return kept


def _score(m: dict, goal: str) -> float:
    """Lower is better. Support volume and print height in comparable units, a penalty for a
    small footprint and a big one for not fitting the printer."""
    sup = m["support_volume_cm3"] + m["support_footprint_mm2"] / 400
    h = m["height_mm"] / 25
    tip = max(0.0, (m["tip_ratio"] or 12) - 3) * 0.4
    w = {"balanced": (1.0, 0.5, 1.0), "support": (2.0, 0.15, 0.6), "speed": (1.4, 0.8, 0.6),
         "looks": (1.6, 0.3, 0.6), "strength": (0.8, 1.2, 1.0), "material": (1.6, 0.4, 0.8)}.get(goal, (1.0, 0.5, 1.0))
    return w[0] * sup + w[1] * h + w[2] * tip + (0 if m["fits_bed"] else 1000)


def holes(shape, r=None) -> list[dict]:
    """Round holes in a CAD solid (full cylinders cut into material), grouped across split faces,
    with their axis in the print pose given by rotation *r*."""
    from build123d import GeomType
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    r = np.eye(3) if r is None else np.asarray(r, float)
    groups: dict[tuple, dict] = {}
    for f in shape.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        try:
            cyl = BRepAdaptor_Surface(f.wrapped).Cylinder()
        except Exception:
            continue
        ax = cyl.Axis()
        o = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()])
        d = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
        d /= np.linalg.norm(d)
        rad = cyl.Radius()
        # A hole if the face's normal points at the axis.
        try:
            p = f.position_at(0.5, 0.5)
            nn = f.normal_at(p)
        except Exception:
            continue
        pv = np.array([p.X, p.Y, p.Z])
        radial = (pv - o) - ((pv - o) @ d) * d
        if np.linalg.norm(radial) < 1e-9 or float(np.array([nn.X, nn.Y, nn.Z]) @ radial) >= 0:
            continue
        vs = np.array([[v.X, v.Y, v.Z] for v in f.vertices()]) if f.vertices() else pv[None, :]
        if d[np.argmax(np.abs(d))] < 0:
            d = -d
        base = o - (o @ d) * d                   # the axis line's point nearest the origin
        key = (round(rad, 3), *np.round(d, 3), *np.round(base, 2))
        g = groups.setdefault(key, {"r": rad, "o": base, "d": d, "t": [], "area": 0.0})
        g["t"] += [float(t) for t in (vs - base) @ d] + [float((pv - base) @ d)]
        g["area"] += f.area
    out = []
    for g in groups.values():
        t0, t1 = min(g["t"]), max(g["t"])
        length = max(t1 - t0, 1e-6)
        if g["area"] < 0.9 * 2 * math.pi * g["r"] * length:
            continue                              # a partial cylinder (a round inside corner, a slot end)
        dp = r @ g["d"]
        tilt = abs(float(dp[2]))
        out.append({"d": round(2 * g["r"], 3), "length": round(length, 2), "axis": [round(float(x), 4) for x in g["d"]],
                    "start": [round(float(x), 4) for x in g["o"] + t0 * g["d"]],
                    "way": "upright" if tilt > 0.98 else "sideways" if tilt < 0.05 else "angled"})
    return out


def bottom_edges(shape, tol: float = 0.01) -> list:
    z0 = shape.bounding_box().min.Z
    return [e for e in shape.edges() if all(v.Z < z0 + tol for v in e.vertices())]


def vertical_edges(shape) -> list:
    from build123d import GeomType
    out = []
    for e in shape.edges():
        if e.geom_type != GeomType.LINE:
            continue
        a, b = e @ 0, e @ 1
        v = np.array([b.X - a.X, b.Y - a.Y, b.Z - a.Z])
        if np.linalg.norm(v) > 1 and abs(v[2]) / np.linalg.norm(v) > 0.999:
            out.append(e)
    return out


# ---------------------------------------------------------------- pictures

def render(mesh, panel: int = 520) -> bytes:
    """Two views as one PNG, from above and from below, overhangs in red and the bed contact dark.

    Drawn by scattering points densely over the surface and keeping the nearest one per pixel (a
    depth buffer), with dark outlines where the depth jumps. Plain numpy, so it's quick and always
    gets front and back right, which a picture for the AI has to."""
    import trimesh
    from PIL import Image, ImageDraw
    m = on_bed(mesh)
    lo, hi = m.bounds
    mid = (lo + hi) / 2
    span = float(np.linalg.norm(hi - lo)) * 1.08 + 1e-6
    px = span / panel
    count = int(min(2_000_000, max(200_000, 3 * m.area / (px * px))))
    pts, fid = trimesh.sample.sample_surface(m, count, seed=3)
    n, c = m.face_normals[fid], m.triangles_center[fid]
    over = (n[:, 2] < -COS_OVER) & (c[:, 2] > 0.25)
    bridged = bridges(m)[fid]
    onbed = (n[:, 2] < -0.999) & (c[:, 2] < 0.05)
    base = np.where(over[:, None], [0.94, 0.27, 0.27], [0.08, 0.72, 0.65])
    base[bridged] = [0.96, 0.62, 0.04]
    base[onbed] = [0.22, 0.26, 0.34]
    # The bed: a light grid under the part, 10 mm squares.
    ext = max(hi[0] - lo[0], hi[1] - lo[1]) * 0.75 + 10
    g = np.arange(-ext, ext, px * 0.7)
    gx, gy = np.meshgrid(g + mid[0], g + mid[1])
    bed = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, -0.02)])
    line = (np.abs(((bed[:, 0] + 1000) % 10) - 5) > 4.6) | (np.abs(((bed[:, 1] + 1000) % 10) - 5) > 4.6)
    bed_col = np.where(line[:, None], [0.70, 0.73, 0.78], [0.88, 0.90, 0.93])
    panels = []
    for elev, azim, title, show_bed in [(30, -125, "From above, front left", True), (-35, 55, "From below, back right", False)]:
        e, a = math.radians(elev), math.radians(azim)
        v = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
        right = np.cross([0, 0, 1.0], v)
        right /= np.linalg.norm(right)
        up = np.cross(v, right)
        key = 0.55 * v + 0.45 * up + 0.3 * right
        key /= np.linalg.norm(key)
        nn = n * np.where((n @ v) < 0, -1, 1)[:, None]          # light both sides, so open meshes still read
        lit = base * (0.38 + 0.47 * np.clip(nn @ key, 0, 1) + 0.15 * np.clip(nn @ v, 0, 1))[:, None]
        allp, allc = (np.vstack([pts, bed]), np.vstack([lit, bed_col])) if show_bed else (pts, lit)
        q = allp - mid
        x = ((q @ right) / px + panel / 2).astype(int)
        y = (panel / 2 - (q @ up) / px).astype(int)
        d = q @ v
        img = np.ones((panel, panel, 3))
        depth = np.full((panel, panel), -np.inf)
        for ox, oy in ((0, 0), (1, 0), (0, 1), (1, 1)):     # 2 x 2 splats leave no pinholes
            xx, yy = x + ox, y + oy
            ok = (xx >= 0) & (xx < panel) & (yy >= 0) & (yy < panel)
            idx = yy[ok] * panel + xx[ok]
            dd, cc = d[ok], allc[ok]
            order = np.lexsort((dd, idx))
            idx, dd, cc = idx[order], dd[order], cc[order]
            last = np.r_[idx[1:] != idx[:-1], True]
            fi = idx[last]
            better = dd[last] > depth.ravel()[fi]
            depth.ravel()[fi[better]] = dd[last][better]
            img.reshape(-1, 3)[fi[better]] = cc[last][better]
        # Outlines where the depth jumps (edges and silhouettes).
        dep = np.where(np.isfinite(depth), depth, d.min() - span)
        jump = np.zeros_like(dep, bool)
        jump[:, 1:] |= np.abs(np.diff(dep, axis=1)) > 3 * px
        jump[1:, :] |= np.abs(np.diff(dep, axis=0)) > 3 * px
        img[jump] *= 0.35
        im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
        ImageDraw.Draw(im).text((10, 8), title, fill=(30, 41, 59))
        panels.append(im)
    out = Image.new("RGB", (panel * 2 + 10, panel + 26), (255, 255, 255))
    out.paste(panels[0], (0, 0))
    out.paste(panels[1], (panel + 10, 0))
    ImageDraw.Draw(out).text((10, panel + 7), "Red: overhangs past 45 degrees that need support. Amber: flat ceilings narrow enough to bridge. Dark: on the bed. "
                             "Z is up, as it would print; the grid is the bed (10 mm squares).", fill=(51, 65, 85))
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- step 1: analyze

def check_used(used: dict | None) -> dict:
    """How the person printed it (walls, infill %, pattern), checked."""
    u = dict(USED)
    for k, v in (used or {}).items():
        if k == "walls":
            u[k] = int(min(max(float(v), 1), 12))
        elif k == "infill":
            u[k] = float(min(max(float(v), 0), 100))
        elif k == "pattern" and v in OPS["infill"]["params"]["pattern"]["options"]:
            u[k] = v
    return u


def material_study(mesh, printer: str, material: str, used: dict, supports: bool) -> dict:
    """The part sliced the way it was printed and three lighter ways, with the grams in each feature
    (walls, infill, top and bottom skins, supports), so the recommendations rest on real numbers."""
    from contextlib import nullcontext

    from . import plate, quoteslice
    if not plate.slicer():
        return {"error": "PrusaSlicer isn't installed on this server, so the filament couldn't be measured."}
    w, i = int(used["walls"]), float(used["infill"])
    ways = [("How you printed it", {"walls": w, "infill": i, "pattern": used["pattern"], "top": None, "bottom": None}),
            ("Same walls, lighter gyroid infill", {"walls": w, "infill": max(5.0, round(i * 0.6)), "pattern": "gyroid", "top": 4, "bottom": 3}),
            ("Walls carry it, almost no infill", {"walls": max(3, w), "infill": 5.0, "pattern": "gyroid", "top": 4, "bottom": 3}),
            ("Lightest: 2 walls, lightning infill", {"walls": 2, "infill": 10.0, "pattern": "lightning", "top": 4, "bottom": 3})]
    stl = stl_bytes(on_bed(mesh))
    out, seen = [], set()
    for name, st in ways:
        key = tuple(sorted(st.items()))
        if key in seen:
            continue
        seen.add(key)
        try:
            with SLICE_LOCK or nullcontext():
                r = quoteslice.slice_stl(stl, printer=printer, material=material, layer=0.2, infill=st["infill"], perimeters=st["walls"],
                                         pattern=st["pattern"], top=st["top"], bottom=st["bottom"], supports=supports, breakdown=True)
        except (ValueError, RuntimeError) as e:
            out.append({"name": name, **st, "error": str(e)[:200]})
            continue
        out.append({"name": name, **st, "grams": r["grams"], "time": r["time"], "hours": r["hours"], "breakdown": r.get("breakdown", {})})
    base = out[0].get("grams")
    for v in out:
        if base and v.get("grams"):
            v["saving_pct"] = round(100 * (1 - v["grams"] / base), 1)
    solid = round(abs(mesh.volume) / 1000 * plate.DENSITY.get(material, 1.25), 1) if mesh.is_watertight else None
    return {"ways": out, "supports": supports, "solid_grams": solid}


def analyze(part: Part, printer: str = "bambu-h3c", goal: str = "balanced", material: str = "PETG", used: dict | None = None,
            study: bool | None = None) -> dict:
    """Measure the part. *study* (default: when the goal is least plastic) also slices it four ways for the filament use."""
    mesh = part.mesh
    pose_list = poses(mesh, printer, goal)
    best = pose_list[0]
    used = check_used(used)
    info = {
        "name": part.name, "kind": part.kind, "cad": part.shape is not None,
        "triangles": int(len(mesh.faces)), "watertight": bool(mesh.is_watertight),
        "bodies": int(len(part.shape.solids()) if part.shape is not None else len(mesh.split(only_watertight=False))) if len(mesh.faces) < 400000 else None,
        "volume_cm3": round(float(abs(mesh.volume)) / 1000, 2) if mesh.is_watertight else None,
        "as_uploaded": next(p for p in pose_list if p["label"] == "as uploaded")["metrics"],
        "poses": pose_list,
        "best_pose": best["id"],
        "walls": thickness(mesh),
        "printer": printer, "goal": goal, "used": used,
        "surface_cm2": round(float(mesh.area) / 100, 1),
        "mean_thickness_mm": round(2 * float(abs(mesh.volume)) / float(mesh.area), 2) if mesh.is_watertight and mesh.area > 0 else None,
    }
    if study if study is not None else goal == "material":
        bm = rotated(mesh, np.asarray(best["rot"]))
        info["material"] = material_study(bm, printer, material, used, best["metrics"]["support_footprint_mm2"] > 30)
    if part.shape is not None:
        r = np.asarray(best["rot"])
        hs = holes(part.shape, r)
        info["holes"] = hs
        info["holes_in_best_pose"] = {"sideways": sum(h["way"] == "sideways" for h in hs),
                                      "upright": sum(h["way"] == "upright" for h in hs),
                                      "angled": sum(h["way"] == "angled" for h in hs)}
        info["vertical_edges"] = len(vertical_edges(part.shape))
    return info


def ops_for(part_or_info) -> dict:
    """The operations this file can use, with their parameters."""
    cad = part_or_info.shape is not None if isinstance(part_or_info, Part) else bool(part_or_info.get("cad"))
    return {k: v for k, v in OPS.items() if (cad or not v.get("step")) and not (cad and v.get("mesh_only"))}


# ---------------------------------------------------------------- step 2: recommend

SYSTEM = """You are an experienced 3D printing engineer reviewing one part for FDM printing. You get measurements of
the part, the ways it could lie on the bed (poses, already scored), two pictures (red = overhangs that need support,
dark = touching the bed, Z up as it would print in the BEST pose shown), the printer, the plastic, the person's goal
and what the part is for.

Recommend the changes that matter for THIS part, using only the operations listed under OPERATIONS, as JSON:

{"summary": "<2 sentences: what this part is and the main printing problem>",
 "recommendations": [
   {"op": "<operation name>", "params": {<parameter: value>}, "title": "<at most 8 words>",
    "why": "<2 to 4 sentences. Cite the numbers you were given (mm, mm², cm³, counts). Explain the printing reason.>",
    "tradeoff": "<1 sentence: what it costs or when not to do it>", "impact": "high" | "medium" | "low"}
 ]}

Rules:
- Use each operation at most once, except "note" (up to 3). At most 9 recommendations, most important first.
- For "orient", "pose" is one of the pose ids given. Think about strength: layers are weakest when pulled apart,
  so a part loaded across its layers may be worth some extra support. Say so when it applies.
- Geometry operations are applied after the part is turned to the chosen pose, so "teardrop" and "hole_comp"
  act on holes as they lie in that pose, and "split" positions are measured in that pose from the low end.
- Only recommend "repair" if the mesh is not watertight. Only "split" if no pose fits the printer, or the part
  is clearly better as two pieces; give axis and position.
- Settings ops (layer, walls, infill, supports, brim) are print settings, not geometry. Recommend them when the goal,
  the purpose or the shape calls for something other than the defaults (0.2 mm layers, 2 walls, 15 % grid infill).
- "note" is for changes this tool can't make (thicken a wall, add a rib, change a fit, thin out a block that's thicker
  than it needs to be, add lightening pockets); put the specific advice in "why" (which feature, from what to what).
- "used" is how the person printed it. When "material" is present, the part was really sliced those ways: use its grams,
  times and per-feature breakdown (walls, infill, skins = top and bottom solid layers, supports) in your reasons.
  For the least-plastic goal, cut the biggest share first, keep enough walls for the purpose (walls carry most of a
  printed part's strength; infill mostly holds up the top skin), and only suggest lightning infill for parts not loaded
  through their middle. mean_thickness_mm is twice volume over area: a big number means a chunky, mostly solid shape.
- Don't recommend something whose effect is negligible. If the part is already fine, say so and recommend little.
- Plain, direct wording. Never use em dashes. Answer with the JSON only."""


def _brief(info: dict, ops: dict) -> str:
    keep = {k: v for k, v in info.items() if k not in ("poses", "holes")}
    keep["poses"] = [{"id": p["id"], "label": p["label"], **p["metrics"]} for p in info["poses"]]
    if info.get("holes"):
        keep["holes"] = [{"d_mm": h["d"], "length_mm": h["length"], "in_best_pose": h["way"]} for h in info["holes"][:40]]
    lines = []
    for name, op in ops.items():
        ps = ", ".join(f"{k} ({_param_text(p)})" for k, p in op["params"].items()) or "no parameters"
        lines.append(f"- {name}: {op['label']}. Parameters: {ps}.")
    return "PART:\n" + json.dumps(keep, indent=1) + "\n\nOPERATIONS:\n" + "\n".join(lines)


def _param_text(p: dict) -> str:
    if p["type"] == "number":
        return f"number {p['min']} to {p['max']} {p.get('unit', '')}".strip()
    if p["type"] == "choice":
        return "one of " + "/".join(p["options"])
    if p["type"] == "bool":
        return "true or false"
    return "a pose id"


def recommend(part: Part, info: dict, *, material: str = "PETG", purpose: str = "", ask_=None, image: bytes | None = None) -> dict:
    """The model's recommendations, checked; the rules' list when the model isn't available or fails."""
    from . import ask as ai
    ops = ops_for(part)
    if ask_ is None and not ai.configured():
        return {"source": "rules", "note": "The AI isn't switched on for this site (no ANTHROPIC_API_KEY), so these come from built-in rules.",
                **rules(info, material=material, purpose=purpose)}
    user = (f"Printer: {info['printer']}. Plastic: {material}. Goal: {GOALS.get(info['goal'], info['goal'])}. "
            f"Printed so far with: {info['used']['walls']} walls, {info['used']['infill']:g} % {info['used']['pattern']} infill.\n"
            f"What it's for: {purpose.strip()[:600] or 'not given'}\n\n" + _brief(info, ops))
    img = image if image is not None else render(rotated(part.mesh, np.asarray(next(p for p in info["poses"] if p["id"] == info["best_pose"])["rot"])))
    try:
        text = (ask_ or _ask_image)(SYSTEM, user, img)
        got = _parse(text)
        recs = clean(got.get("recommendations"), info, ops)
        if not recs and not got.get("summary"):
            raise ValueError("no recommendations")
        return {"source": "ai", "summary": str(got.get("summary", ""))[:600], "recommendations": recs}
    except (ValueError, RuntimeError) as e:
        out = rules(info, material=material, purpose=purpose)
        return {"source": "rules", "note": f"The AI couldn't be used ({e}), so these come from built-in rules.", **out}


def _ask_image(system: str, user: str, png: bytes) -> str:
    """One question with one picture, through ask.py's connection."""
    from . import ask as ai
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode()}},
               {"type": "text", "text": user}]
    return ai.ask(system, content, max_tokens=4000)


def _parse(text: str) -> dict:
    from . import ask as ai
    return ai._json(text)


def clean(recs, info: dict, ops: dict) -> list[dict]:
    """The model's list made safe: known operations only, each once (notes up to three), values in range."""
    if not isinstance(recs, list):
        return []
    out, used, notes = [], set(), 0
    pose_ids = [p["id"] for p in info["poses"]]
    for r in recs[:14]:
        if not isinstance(r, dict):
            continue
        op = str(r.get("op", ""))
        if op not in ops:
            continue
        if op == "note":
            if notes >= 3:
                continue
            notes += 1
        elif op in used:
            continue
        used.add(op)
        params = fix_params(op, r.get("params") if isinstance(r.get("params"), dict) else {}, info, pose_ids)
        if op == "orient" and params.get("pose") is None:
            continue
        out.append({"id": f"r{len(out) + 1}", "op": op, "params": params,
                    "title": _txt(r.get("title"), 80) or OPS[op]["label"], "why": _txt(r.get("why"), 900),
                    "tradeoff": _txt(r.get("tradeoff"), 300),
                    "impact": r.get("impact") if r.get("impact") in ("high", "medium", "low") else "medium"})
        if len(out) >= 9 + 3:
            break
    return out


def _txt(v, n: int) -> str:
    return str(v or "").replace("—", ", ").replace("–", "-").strip()[:n]


def fix_params(op: str, given: dict, info: dict | None = None, pose_ids: list | None = None) -> dict:
    """Every parameter of *op* present and inside its range."""
    out = {}
    for k, p in OPS[op]["params"].items():
        v = given.get(k, p.get("default"))
        if p["type"] == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = float(p["default"])
            if not math.isfinite(v):
                v = float(p["default"])
            v = min(max(v, p["min"]), p["max"])
            v = round(round(v / p["step"]) * p["step"], 4)
            if p["step"] >= 1:
                v = int(v)
        elif p["type"] == "choice":
            v = v if v in p["options"] else p["default"]
        elif p["type"] == "bool":
            v = bool(v) if isinstance(v, (bool, int)) else str(v).lower() in ("1", "true", "yes", "on")
        elif p["type"] == "pose":
            ids = pose_ids or []
            v = v if v in ids else (info or {}).get("best_pose") if ids else v
        out[k] = v
    if op == "split" and info:
        best = next((p for p in info["poses"] if p["id"] == (info.get("best_pose"))), info["poses"][0])
        span = best["metrics"]["size_mm"]["xyz".index(out["axis"])]
        if not 0 < out["at"] < span:
            out["at"] = round(span / 2, 1)
    return out


def rules(info: dict, *, material: str = "PETG", purpose: str = "") -> dict:
    """Plain rules for when the model isn't available. Each recommendation still says why."""
    recs: list[dict] = []
    poses_ = info["poses"]
    best = poses_[0]
    up = next(p for p in poses_ if p["label"] == "as uploaded")
    bm, um = best["metrics"], up["metrics"]
    goal = info.get("goal", "balanced")

    def add(op, params, title, why, tradeoff, impact="medium"):
        recs.append({"op": op, "params": params, "title": title, "why": why, "tradeoff": tradeoff, "impact": impact})

    if best["id"] != up["id"] and (not um["fits_bed"] or bm["support_volume_cm3"] < 0.7 * um["support_volume_cm3"] - 0.05
                                   or (um["tip_ratio"] or 99) > 2 * (bm["tip_ratio"] or 99)):
        why = (f"Laid as \"{best['label']}\", it needs about {bm['support_footprint_mm2']:.0f} mm² of support area against "
               f"{um['support_footprint_mm2']:.0f} mm² as uploaded, and stands {bm['height_mm']:.0f} mm tall instead of {um['height_mm']:.0f} mm.")
        if not um["fits_bed"]:
            why += " As uploaded it doesn't fit the printer."
        add("orient", {"pose": best["id"]}, "Lay it the way that needs least support", why,
            "Layers run a different way, so check that the direction it gets loaded in isn't across the layers.", "high")
    use = best if recs and recs[0]["op"] == "orient" else up
    m = use["metrics"]
    if not info.get("watertight") and not info.get("cad"):
        add("repair", {}, "Repair the mesh first", "The mesh has holes or flipped triangles, so it isn't a closed solid. "
            "Slicers guess at the inside of an open mesh, which can leave gaps or missing walls.",
            "Repair fills small gaps only; a badly broken file is better fixed in the CAD it came from.", "high")
    if info.get("cad"):
        hs = holes_counts(info, use)
        if hs["sideways"]:
            add("teardrop", {"max_d": 12}, "Teardrop the sideways holes",
                f"{hs['sideways']} hole(s) run sideways in this pose. The top of a sideways hole is a flat overhang that sags; "
                "a 45° point on top prints without support and keeps the hole round where a screw or pin bears.",
                "The hole gets a small pointed top, which shows on visible faces.", "medium")
        if hs["upright"]:
            add("hole_comp", {"extra": 0.2, "max_d": 12}, "Open up the upright holes by 0.2 mm",
                f"{hs['upright']} hole(s) stand upright. Printed holes come out undersize because the outline is made of straight "
                "segments and the plastic squeezes inward; 0.2 mm extra on the diameter usually brings them back to size.",
                "Skip it if the holes are meant for a tight press fit or will be drilled out.", "low")
        add("chamfer_bottom", {"size": 0.4}, "Chamfer the bottom edges 0.4 mm",
            "The first layer is squashed onto the bed and bulges out (elephant's foot), which spoils fits and edges at the base. "
            "A small chamfer on the bottom edges hides the bulge.", "The bottom edge is no longer sharp.", "low")
    if 0 < m["bed_contact_mm2"] < 40 and m["height_mm"] > 5:
        add("flatten", {"depth": 0.6}, "Flatten the base 0.6 mm",
            f"Only {m['bed_contact_mm2']:.0f} mm² touches the bed, so it can come loose mid-print. Cutting 0.6 mm off the bottom gives it a flat patch to stand on.",
            "The part gets 0.6 mm shorter.", "medium")
    if not m["fits_bed"] and not any(p["metrics"]["fits_bed"] for p in poses_):
        ax = int(np.argmax(m["size_mm"]))
        add("split", {"axis": "xyz"[ax], "at": round(m["size_mm"][ax] / 2, 1)}, "Split it in two to fit the printer",
            f"It's {max(m['size_mm']):.0f} mm long, more than the printer takes in any pose. Two halves can be glued or pinned.",
            "A joint is weaker than solid plastic; put it where the load is low.", "high")
    hole_top = 0.0                                # the overhanging tops of sideways holes, which teardrops fix
    if info.get("cad"):
        r_ = np.asarray(use["rot"])
        for h_ in info.get("holes") or []:
            if abs(float((r_ @ np.asarray(h_["axis"]))[2])) < 0.05 and h_["d"] <= 12:
                hole_top += 0.71 * h_["d"] * h_["length"]
    if m["support_footprint_mm2"] > 30 and m["support_footprint_mm2"] - hole_top <= 30:
        add("supports", {"on": False}, "No supports once the holes are teardropped",
            f"The {m['support_footprint_mm2']:.0f} mm² of overhang here is almost all the tops of sideways holes. With the teardrops "
            "they print without support, so supports would only add time, plastic and marks inside the holes.",
            "Without the teardrops, the hole tops will sag a little.", "medium")
    elif m["support_footprint_mm2"] > 30:
        add("supports", {"on": True}, "Print with supports",
            f"About {m['support_footprint_mm2']:.0f} mm² of overhang past 45° remains in this pose; it would sag or fail without support.",
            "Supports add time and plastic and leave marks where they touch.", "high")
    elif m["support_footprint_mm2"] <= 5:
        add("supports", {"on": False}, "No supports needed",
            "Nothing in this pose overhangs more than 45° over a meaningful area, so supports would only add time and marks.",
            "A slicer may still flag tiny overhangs; they print fine as bridges.", "low")
    if (m["tip_ratio"] or 0) > 4 or (material in ("ABS", "ASA") and max(m["size_mm"][:2]) > 120):
        add("brim", {"width": 5}, "Add a 5 mm brim",
            "It's tall for its footprint" + (f" (height over footprint ratio {m['tip_ratio']})" if m["tip_ratio"] else "")
            + (f" and {material} shrinks and lifts at the corners" if material in ("ABS", "ASA") else "") + "; a brim holds it down.",
            "The brim has to be peeled or trimmed off.", "medium")
    if goal == "material":
        _material_rules(info, add, recs)
    if goal == "strength":
        add("walls", {"value": 4}, "Four walls instead of two", "Most of a printed part's strength is in its walls, not its infill; "
            "four 0.4 mm walls roughly double the bending strength of the outer skin.", "More time and plastic.", "medium")
        add("infill", {"value": 40, "pattern": "gyroid"}, "40 % gyroid infill", "Gyroid is equally strong in every direction and "
            "40 % backs the walls up well for a working part.", "More time and plastic than 15 %.", "medium")
    elif goal == "speed":
        add("infill", {"value": 10, "pattern": "grid"}, "10 % infill", "For a part that isn't loaded, less infill saves time and plastic.",
            "Weaker, and large flat tops may sag a little over sparse infill.", "low")
        add("layer", {"value": 0.28}, "0.28 mm layers", "Thicker layers cut the layer count by about a third.", "Coarser steps on curved and sloped faces.", "medium")
    elif goal == "looks":
        add("layer", {"value": 0.12}, "0.12 mm layers", "Thinner layers make the steps on curved and sloped faces much less visible.",
            "Prints take noticeably longer.", "medium")
    w = info.get("walls") or {}
    if w.get("min_mm") is not None and w.get("thin_share", 0) > 0.01:
        recs.append({"op": "note", "params": {}, "title": "Thicken the thin walls in CAD",
                     "why": f"About {w['thin_share'] * 100:.0f} % of the surface sits on walls under {THIN} mm (the thinnest found is {w['min_mm']} mm). "
                            f"With a {NOZZLE} mm nozzle that's less than two lines, so those walls print weak or get left out.",
                     "tradeoff": "Thicker walls use a little more plastic.", "impact": "medium"})
    if not recs:
        return {"summary": "This part already prints well as it is: little overhang, a good footprint and it fits the printer.", "recommendations": []}
    rank = {"high": 0, "medium": 1, "low": 2}
    if goal == "material":                       # the filament savings first
        mat = {"infill", "walls", "shells"}
        recs.sort(key=lambda r: (r["op"] not in mat and not (r["op"] == "note"), rank[r["impact"]]))
    else:
        recs.sort(key=lambda r: (r["op"] != "orient", rank[r["impact"]]))
    summary = f"{info['name']}: {m['size_mm'][0]:.0f} × {m['size_mm'][1]:.0f} × {m['size_mm'][2]:.0f} mm in the pose used below."
    return {"summary": summary, "recommendations": clean(recs, info, ops_for(info))}


FEATURE_NAMES = {"walls": "walls", "infill": "infill", "skins": "top and bottom skins", "supports": "supports",
                 "brim": "brim and skirt", "other": "other"}


def _material_rules(info: dict, add, recs: list) -> None:
    """Least plastic: settings from the sliced study, and CAD advice for a chunky shape."""
    used = info.get("used") or USED
    study = info.get("material") or {}
    ways = [w for w in study.get("ways", []) if w.get("grams")]
    if len(ways) >= 2:
        base = ways[0]
        bd = base.get("breakdown") or {}
        big = max(bd.items(), key=lambda kv: kv[1]) if bd else None
        cand = [w for w in ways[1:] if w["pattern"] != "lightning"]
        pick = min(cand, key=lambda w: w["grams"]) if cand else None
        if pick and pick.get("saving_pct", 0) > 3:
            lead = f"Sliced the way you printed it, it takes {base['grams']:g} g"
            if big:
                lead += f", and {big[1]:.0f} g of that ({100 * big[1] / base['grams']:.0f} %) is {FEATURE_NAMES.get(big[0], big[0])}"
            add("infill", {"value": pick["infill"], "pattern": pick["pattern"]}, f"{pick['infill']:g} % {pick['pattern']} infill",
                lead + f". With {pick['walls']} walls and {pick['infill']:g} % {pick['pattern']} infill it takes {pick['grams']:g} g, "
                f"{pick['saving_pct']:.0f} % less, in {pick['time']} instead of {base['time']}. Gyroid is about as strong in every direction, "
                "so less of it still backs the walls up evenly.",
                "Less infill means less to hold up the top skin and less crush strength through the middle of the part.", "high")
            if pick["walls"] != used["walls"]:
                add("walls", {"value": pick["walls"]}, f"{pick['walls']} walls",
                    f"With almost no infill, the walls carry the load: {pick['walls']} walls keep the outside strong while the inside goes light. "
                    "Walls are where a printed part's bending and twisting strength comes from.",
                    "More walls is more plastic on the outside, but it's the plastic doing the work.", "medium")
            add("shells", {"top": 4, "bottom": 3}, "4 top and 3 bottom layers",
                "With light infill, 4 top layers are enough to close over it cleanly; 3 bottom layers sit on the bed and need no infill under them. "
                f"Top and bottom skins were {bd.get('skins', 0):.0f} g of the print as you printed it.",
                "Fewer top layers over very sparse infill can show pillowing on large flat tops.", "low")
        light = next((w for w in ways if w["pattern"] == "lightning"), None)
        if light and light.get("saving_pct", 0) > 3:
            recs.append({"op": "note", "params": {}, "title": "Lightning infill if it isn't loaded inside",
                         "why": f"Lightning infill only builds up under the top surfaces. Sliced with 2 walls and lightning it takes {light['grams']:g} g, "
                                f"{light['saving_pct']:.0f} % less than now, in {light['time']}. Set Infill to lightning above if this part only takes load through its outer walls.",
                         "tradeoff": "Almost nothing supports the inside, so it crushes and flexes more easily.", "impact": "low"})
    elif study.get("error"):
        add("infill", {"value": 10, "pattern": "gyroid"}, "10 % gyroid infill",
            "Infill is usually the biggest share of a chunky part's filament, and 10 % gyroid is enough to back up the walls of most parts "
            f"(you printed it at {used['infill']:g} %). " + study["error"], "Weaker through the middle.", "medium")
    t = info.get("mean_thickness_mm")
    if t and t > 6:
        recs.append({"op": "note", "params": {}, "title": "Thin out the chunky parts in CAD",
                     "why": f"On average the part is {t:.0f} mm thick (twice its volume over its surface), so most of it is inside, where only infill goes. "
                            "Settings can only make that inside lighter; making the solid blocks thinner, or cutting pockets where no load passes, "
                            "removes walls and skins too. Keep 3 to 4 mm around holes, rails and anything that takes a screw.",
                     "tradeoff": "It's a CAD change, so you'll need to edit and re-export the model.", "impact": "medium"})


def holes_counts(info: dict, pose: dict) -> dict:
    r = np.asarray(pose["rot"])
    out = {"sideways": 0, "upright": 0, "angled": 0}
    for h in info.get("holes") or []:
        tilt = abs(float((r @ np.asarray(h["axis"]))[2]))
        out["upright" if tilt > 0.98 else "sideways" if tilt < 0.05 else "angled"] += 1
    return out


# ---------------------------------------------------------------- step 3: apply

def _rot_shape(shape, r):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*r[0], 0.0, *r[1], 0.0, *r[2], 0.0)
    return shape.__class__(BRepBuilderAPI_Transform(shape.wrapped, t, True).Shape())


def _to_bed(shape):
    from build123d import Pos
    bb = shape.bounding_box()
    return Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * shape


def _teardrops(shape, max_d: float):
    """Cut a 45° point on top of every sideways round hole up to *max_d*."""
    from build123d import Plane, Polygon, Vector, extrude
    n = 0
    for h in holes(shape):
        if h["way"] != "sideways" or h["d"] > max_d:
            continue
        r = h["d"] / 2
        d = np.asarray(h["axis"], float)
        x = np.cross(d, [0, 0, 1.0])
        x /= np.linalg.norm(x)
        y = np.cross(d, x)                       # in the hole's plane, pointing up
        if y[2] < 0:
            y, x = -y, -x
        k = r / math.sqrt(2)
        start = np.asarray(h["start"]) - 0.02 * d
        pl = Plane(origin=Vector(*start), x_dir=Vector(*x), z_dir=Vector(*np.cross(x, y)))
        tri = Polygon((-k, k * 0.9), (k, k * 0.9), (0, r * math.sqrt(2)), align=None)
        shape = shape - extrude(pl * tri, amount=h["length"] + 0.04)   # the plane's normal x × y is the axis
        n += 1
    return shape, n


def _hole_comp(shape, extra: float, max_d: float):
    from build123d import Cylinder, Plane, Vector, Align
    n = 0
    for h in holes(shape):
        if h["way"] != "upright" or h["d"] > max_d:
            continue
        d = np.asarray(h["axis"], float)
        start = np.asarray(h["start"]) - 0.02 * d
        pl = Plane(origin=Vector(*start), z_dir=Vector(*d))
        shape = shape - pl * Cylinder(h["d"] / 2 + extra / 2, h["length"] + 0.04, align=(Align.CENTER, Align.CENTER, Align.MIN))
        n += 1
    return shape, n


def _edges_op(shape, edges, fn, size):
    """fillet/chamfer all of *edges*; if that fails, one at a time, skipping the ones that won't go."""
    if not edges:
        return shape, 0, 0
    try:
        return fn(edges, size), len(edges), 0
    except Exception:
        pass
    done = failed = 0
    for e in edges:
        try:
            match = [x for x in shape.edges() if (x.center() - e.center()).length < 1e-4]
            if not match:
                failed += 1
                continue
            shape = fn(match[:1], size)
            done += 1
        except Exception:
            failed += 1
    return shape, done, failed


def apply(part: Part, ops: list[dict], *, printer: str = "bambu-h3c", material: str = "PETG", slice_: bool = True,
          used: dict | None = None) -> dict:
    """Carry out the accepted operations. Returns the new part (STL, and STEP for CAD files), what was
    done to it, and its numbers before and after."""
    if material not in ("PETG", "PLA", "ABS", "ASA", "nylon"):
        raise ValueError("material: PETG, PLA, ABS, ASA or nylon")
    allowed = ops_for(part)
    chosen: dict[str, dict] = {}
    notes: list[str] = []
    for o in ops if isinstance(ops, list) else []:
        if not isinstance(o, dict):
            continue
        op = str(o.get("op", ""))
        if op not in allowed:
            if op in OPS:
                notes.append(f"{OPS[op]['label']}: needs a STEP file, so it was skipped.")
            continue
        if op == "note":
            continue
        p = o.get("params") if isinstance(o.get("params"), dict) else {}
        chosen[op] = {**fix_params(op, p), **({"rot": p.get("rot")} if op == "orient" else {})}

    done: list[dict] = []
    r = np.eye(3)
    if "orient" in chosen:
        r = check_rot(chosen["orient"].get("rot"))
        done.append({"op": "orient", "ok": True, "say": "Turned to the chosen pose."})
    settings = dict(DEFAULTS)
    for k in ("layer", "walls", "supports", "brim"):
        if k in chosen:
            settings[k] = chosen[k]["width" if k == "brim" else "on" if k == "supports" else "value"]
    used = check_used(used)
    settings["walls"], settings["infill"], settings["pattern"] = used["walls"], used["infill"], used["pattern"]
    if "walls" in chosen:
        settings["walls"] = chosen["walls"]["value"]
    if "infill" in chosen:
        settings["infill"], settings["pattern"] = chosen["infill"]["value"], chosen["infill"]["pattern"]
    if "shells" in chosen:
        settings["top"], settings["bottom"] = chosen["shells"]["top"], chosen["shells"]["bottom"]

    pieces = 1
    step_out = None
    if part.shape is not None:
        shape = _to_bed(_rot_shape(part.shape, r))
        if "teardrop" in chosen:
            try:
                shape, n = _teardrops(shape, chosen["teardrop"]["max_d"])
                done.append({"op": "teardrop", "ok": n > 0, "say": f"Teardropped {n} sideways hole(s)." if n else "No sideways holes in range in this pose."})
            except Exception as e:
                done.append({"op": "teardrop", "ok": False, "say": f"Couldn't cut the teardrops ({_err(e)})."})
        if "hole_comp" in chosen:
            try:
                shape, n = _hole_comp(shape, chosen["hole_comp"]["extra"], chosen["hole_comp"]["max_d"])
                done.append({"op": "hole_comp", "ok": n > 0, "say": f"Opened up {n} upright hole(s) by {chosen['hole_comp']['extra']} mm." if n else "No upright holes in range in this pose."})
            except Exception as e:
                done.append({"op": "hole_comp", "ok": False, "say": f"Couldn't open up the holes ({_err(e)})."})
        if "fillet_vertical" in chosen:
            from build123d import fillet
            shape, n, bad = _edges_op(shape, vertical_edges(shape), fillet, chosen["fillet_vertical"]["radius"])
            done.append({"op": "fillet_vertical", "ok": n > 0, "say": f"Rounded {n} upright edge(s)" + (f"; {bad} were too short or tight for that radius." if bad else ".")})
        if "chamfer_bottom" in chosen:
            from build123d import chamfer
            shape, n, bad = _edges_op(shape, bottom_edges(shape), chamfer, chosen["chamfer_bottom"]["size"])
            done.append({"op": "chamfer_bottom", "ok": n > 0, "say": f"Chamfered {n} bottom edge(s)" + (f"; {bad} couldn't take that size." if bad else ".")})
        if "flatten" in chosen:
            from build123d import Keep, Plane, Pos, split
            dz = chosen["flatten"]["depth"]
            try:
                shape = Pos(0, 0, -dz) * split(shape, bisect_by=Plane.XY.offset(dz), keep=Keep.TOP)
                done.append({"op": "flatten", "ok": True, "say": f"Cut {dz} mm off the bottom."})
            except Exception as e:
                done.append({"op": "flatten", "ok": False, "say": f"Couldn't flatten it ({_err(e)})."})
        if "split" in chosen:
            shape, pieces, say = _split_shape(shape, chosen["split"])
            done.append({"op": "split", "ok": pieces > 1, "say": say})
        shape = _to_bed(shape)
        step_out = _step_bytes(shape)
        out_mesh = mesh_of(shape)
    else:
        mesh = rotated(part.mesh, r)
        if "repair" in chosen:
            before = mesh.is_watertight
            mesh = _repair(mesh)
            done.append({"op": "repair", "ok": True, "say": "Mesh repaired: it's now a closed solid." if mesh.is_watertight
                         else ("Mesh tidied, but it still has gaps a repair can't close." if not before else "It was already closed; tidied duplicate and broken triangles.")})
        mesh = on_bed(mesh)
        if "flatten" in chosen:
            dz = chosen["flatten"]["depth"]
            try:
                mf_ = _manifold(mesh).trim_by_plane([0, 0, 1], float(dz))
                mesh = _from_manifold(mf_)
                mesh.apply_translation([0, 0, -dz])
                done.append({"op": "flatten", "ok": True, "say": f"Cut {dz} mm off the bottom."})
            except ValueError as e:
                done.append({"op": "flatten", "ok": False, "say": str(e)})
        if "split" in chosen:
            try:
                mesh, pieces, say = _split_mesh(mesh, chosen["split"])
                done.append({"op": "split", "ok": pieces > 1, "say": say})
            except ValueError as e:
                done.append({"op": "split", "ok": False, "say": str(e)})
        out_mesh = on_bed(mesh)

    for k in ("layer", "walls", "infill", "shells", "supports", "brim"):
        if k in chosen:
            done.append({"op": k, "ok": True, "say": "Print setting: " + _setting_text(k, settings)})

    before = measure(part.mesh, printer)
    after = measure(out_mesh, printer)
    if pieces > 1:
        after["pieces"] = pieces
    stl = stl_bytes(out_mesh)
    res = {"stl": base64.b64encode(stl).decode(), "step": base64.b64encode(step_out).decode() if step_out else None,
           "before": before, "after": after, "done": done, "skipped": notes, "settings": settings, "pieces": pieces,
           "triangles": int(len(out_mesh.faces)), "volume_cm3": round(float(abs(out_mesh.volume)) / 1000, 2) if out_mesh.is_watertight else None}
    if slice_:
        res["slice"] = slice_both(part.mesh, out_mesh, settings, printer, material, before, after, used)
    return res


def _setting_text(k: str, s: dict) -> str:
    return {"layer": f"{s['layer']} mm layers", "walls": f"{s['walls']} walls", "infill": f"{s['infill']:g} % {s['pattern']} infill",
            "shells": f"{s['top']} top and {s['bottom']} bottom layers",
            "supports": "supports on" if s["supports"] else "supports off", "brim": f"{s['brim']} mm brim" if s["brim"] else "no brim"}[k]


def _err(e: Exception) -> str:
    return (str(e) or type(e).__name__)[:120]


def _step_bytes(shape) -> bytes:
    from build123d import export_step
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "part.step"
        export_step(shape, str(p))
        return p.read_bytes()


def _split_shape(shape, p: dict):
    from build123d import Compound, Keep, Plane, Pos, split
    ax = "xyz".index(p["axis"])
    bb = shape.bounding_box()
    lo = [bb.min.X, bb.min.Y, bb.min.Z][ax]
    span = [bb.size.X, bb.size.Y, bb.size.Z][ax]
    at = float(p["at"])
    if not 0 < at < span:
        return shape, 1, f"The split position has to be inside the part (0 to {span:.0f} mm)."
    plane = [Plane.YZ, Plane.XZ, Plane.XY][ax].offset(lo + at)
    try:
        a = split(shape, bisect_by=plane, keep=Keep.BOTTOM)
        b = split(shape, bisect_by=plane, keep=Keep.TOP)
    except Exception as e:
        return shape, 1, f"Couldn't split it ({_err(e)})."
    a, b = _to_bed(a), _to_bed(b)
    w = a.bounding_box().size.X
    b = Pos(w / 2 + 10 + b.bounding_box().size.X / 2, 0, 0) * b
    return Compound([a, b]), 2, f"Split across {p['axis'].upper()} at {at:g} mm into two pieces, laid side by side."


def _manifold(mesh):
    import manifold3d as mf
    m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32), tri_verts=np.asarray(mesh.faces, np.uint32)))
    if m.status() != mf.Error.NoError or m.is_empty():
        raise ValueError("The mesh isn't a closed solid, so it can't be cut. Accept \"Repair the mesh\" too, or fix it in the program that made it.")
    return m


def _from_manifold(m):
    import trimesh
    mm = m.to_mesh()
    return trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts))


def _split_mesh(mesh, p: dict):
    import trimesh
    ax = "xyz".index(p["axis"])
    lo, hi = mesh.bounds
    at = float(p["at"])
    if not 0 < at < hi[ax] - lo[ax]:
        raise ValueError(f"The split position has to be inside the part (0 to {hi[ax] - lo[ax]:.0f} mm).")
    nrm = [0.0, 0.0, 0.0]
    nrm[ax] = 1.0
    pos, neg = _manifold(mesh).split_by_plane(nrm, float(lo[ax] + at))
    a, b = on_bed(_from_manifold(neg)), on_bed(_from_manifold(pos))
    b.apply_translation([a.extents[0] / 2 + 10 + b.extents[0] / 2, 0, 0])
    return trimesh.util.concatenate([a, b]), 2, f"Split across {p['axis'].upper()} at {at:g} mm into two pieces, laid side by side."


def _repair(mesh):
    import trimesh
    m = mesh.copy()
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()
    trimesh.repair.fix_winding(m)
    trimesh.repair.fix_inversion(m)
    trimesh.repair.fill_holes(m)
    trimesh.repair.fix_normals(m)
    return m


def slice_both(mesh_before, mesh_after, settings: dict, printer: str, material: str, before: dict, after: dict,
               used: dict | None = None) -> dict:
    """PrusaSlicer's time and grams, with the grams per feature, for the file as uploaded (the way it was
    printed, supports where needed) and for the result with the accepted settings."""
    from . import plate, quoteslice
    if not plate.slicer():
        return {"error": "PrusaSlicer isn't installed on this server, so there are no sliced times."}
    out = {}
    u = check_used(used)
    jobs = [("before", mesh_before, {"layer": 0.2, "infill": u["infill"], "perimeters": u["walls"], "pattern": u["pattern"],
                                     "supports": before["support_footprint_mm2"] > 30}),
            ("after", mesh_after, {"layer": settings["layer"], "infill": settings["infill"], "perimeters": int(settings["walls"]),
                                   "pattern": settings["pattern"], "top": settings["top"], "bottom": settings["bottom"],
                                   "supports": after["support_footprint_mm2"] > 30 if settings["supports"] is None else bool(settings["supports"])})]
    from contextlib import nullcontext
    for name, m, s in jobs:
        try:
            with SLICE_LOCK or nullcontext():
                got = quoteslice.slice_stl(stl_bytes(on_bed(m)), printer=printer, material=material, breakdown=True, **s)
            out[name] = {**got, "supports": s["supports"]}
        except (ValueError, RuntimeError) as e:
            out[name] = {"error": str(e)}
    return out


# ---------------------------------------------------------------- the sample for the tour

SAMPLE_NAME = "battery-adapter-sample.step"
_sample_cache: dict = {}


def sample_adapter() -> bytes:
    """A generic cordless-tool battery adapter, drawn chunky on purpose: a solid block with a rail
    channel the battery slides into (with undercut grooves for its rails), two terminal slots, a
    latch pocket, a sideways wire exit and a screw-down flange. Printed as drawn it's far stronger
    than it needs to be, which is what the Optimize tour shows."""
    if "step" in _sample_cache:
        return _sample_cache["step"]
    from build123d import Align, Axis, Box, Cylinder, Pos, Rot, fillet
    lo = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Box(80, 60, 34, align=lo)
    body = fillet(body.edges().filter_by(Axis.Z), 5)
    flange = Box(110, 60, 6, align=lo)
    flange = fillet(flange.edges().filter_by(Axis.Z), 5)
    part = body + flange
    # The rail channel, open at the front (-Y), closed by a 10 mm end stop at the back.
    part -= Pos(0, -5, 34 - 9) * Box(48, 50.02, 9.02, align=lo)
    # Undercut grooves the battery's rails slide into: 3 mm out from each side, 3 mm tall, 2 mm below the top.
    for sx in (-1, 1):
        part -= Pos(sx * (24 + 1.5), -5, 34 - 5) * Box(3.02, 50.02, 3, align=lo)
    # Terminal slots near the end stop, and the latch pocket at the front.
    for x in (-10, 10):
        part -= Pos(x, 12, 34 - 9 - 12) * Box(2.5, 9, 12.02, align=lo)
    part -= Pos(0, -22, 34 - 9 - 4) * Box(18, 8, 4.02, align=lo)
    # Wire exit: a sideways 7 mm hole from the back face into the terminal area.
    part -= Pos(0, 30, 17) * Rot(90, 0, 0) * Cylinder(3.5, 26, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # Four M4 clearance holes through the flange.
    for x in (-48, 48):
        for y in (-20, 20):
            part -= Pos(x, y, 0) * Cylinder(2.25, 6.02, align=lo)
    _sample_cache["step"] = _step_bytes(part)
    return _sample_cache["step"]
