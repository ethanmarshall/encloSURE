"""Round 3D ornaments: a ball with thin fins standing off its surface (straight ribs, a twist, a
lattice of crossing fins or S-shaped waves), a ribbed cap and a loop on top, and a small flat foot
so it stands on the bed and prints without supports.

The fins are thin swept strips laid along curves on the sphere and joined to it with manifold3d.
Each part (ball, fins, cap, loop) can have its own colour; parts of one colour become one body,
the same way as the flat ornaments (ornament.py). Sizes are in millimetres; size is the diameter.
"""

from __future__ import annotations

import base64
import io
import math

import numpy as np

FOOT = 0.78        # the foot is cut at this share of the radius below the centre
CAP = 0.4          # the cap's radius as a share of the ball's: wide enough that the top isn't too flat to print


def _strip(path: np.ndarray, R: float, heights: np.ndarray, w: float):
    """A fin: a thin strip along *path* (unit vectors on the sphere), from just inside the ball out to
    R + height, w wide. Returns a manifold."""
    import manifold3d as mf
    n = len(path)
    t = np.gradient(path, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    side = np.cross(path, t)
    side /= np.linalg.norm(side, axis=1, keepdims=True)
    r_in = (R - 0.8)
    r_out = (R + heights)[:, None]
    corners = [r_in * path - side * w / 2, r_in * path + side * w / 2, r_out * path + side * w / 2, r_out * path - side * w / 2]
    V = np.stack(corners, axis=1).reshape(-1, 3)
    F = []
    for i in range(n - 1):
        for a in range(4):
            b = (a + 1) % 4
            p, q, r, s = 4 * i + a, 4 * i + b, 4 * (i + 1) + b, 4 * (i + 1) + a
            F += [(p, q, r), (p, r, s)]
    F += [(0, 2, 1), (0, 3, 2)]
    e = 4 * (n - 1)
    F += [(e, e + 1, e + 2), (e, e + 2, e + 3)]
    F = np.array(F, np.uint32)
    m = mf.Manifold(mf.Mesh(vert_properties=V.astype(np.float32), tri_verts=F))
    if m.is_empty() or m.volume() <= 0:
        m = mf.Manifold(mf.Mesh(vert_properties=V.astype(np.float32), tri_verts=F[:, ::-1].copy()))
    return m


def _fins(o, R: float, lat_lo: float, lat_hi: float):
    import manifold3d as mf
    if o.fins == "smooth" or o.fin_count < 1:
        return None
    n = 120
    s = np.linspace(0, 1, n)
    lat = lat_lo + s * (lat_hi - lat_lo)
    T = math.radians(o.twist)
    taper = np.minimum(1.0, (1 - s) / 0.12) * 0.7 + 0.3          # thinner where they run into the cap
    if o.fin_cover == "top":
        taper = np.minimum(taper, np.minimum(1.0, s / 0.12) * 0.9 + 0.1)
    h = o.fin_height * np.clip(taper, 0.1, 1.0)
    curves = []
    for k in range(int(o.fin_count)):
        p0 = 2 * math.pi * k / o.fin_count
        if o.fins == "ribs":
            curves.append(p0 + 0 * s)
        elif o.fins == "twist":
            curves.append(p0 + T * s)
        elif o.fins == "lattice":
            curves += [p0 + T * s, p0 - T * s]
        elif o.fins == "wave":
            curves.append(p0 + T / 2 * np.sin(2 * math.pi * s))
    strips = []
    for phi in curves:
        path = np.stack([np.cos(lat) * np.cos(phi), np.cos(lat) * np.sin(phi), np.sin(lat)], axis=1)
        strips.append(_strip(path, R, h, o.fin_width))
    return mf.Manifold.batch_boolean(strips, mf.OpType.Add)


def make(o, files: bool = False) -> dict:
    import manifold3d as mf

    from . import ornament as O
    from . import plate as platemod
    warnings: list[str] = []
    R = o.size / 2
    z_foot = -FOOT * R
    rc = CAP * R
    zc0 = math.sqrt(R * R - rc * rc)
    ball = mf.Manifold.sphere(R, 192)
    lat_lo = math.asin(FOOT) * -1 - 0.04 if o.fin_cover == "full" else 0.0
    lat_hi = math.asin(zc0 / R) + 0.02
    fins = _fins(o, R, lat_lo, lat_hi)
    parts: list[tuple[str, object]] = [("ornament", ball)]
    if fins is not None:
        parts.append(("fins", fins - ball))
    top = R
    cap_on = O.decos_for(o).get("cap", True)
    cap = None
    if cap_on:
        ch = 0.13 * R
        top = R + ch
        cap = mf.Manifold.cylinder(top - zc0 + 0.5, rc, rc, 96).translate([0, 0, zc0 - 0.5])
        rs = max(0.6, rc * 0.06)
        nr = max(12, int(2 * math.pi * rc / (2.8 * rs)))
        flutes = [mf.Manifold.cylinder(top - zc0 - 0.3, rs, rs, 16).translate([rc * math.cos(a), rc * math.sin(a), zc0 + 0.2])
                  for a in np.linspace(0, 2 * math.pi, nr, endpoint=False)]
        cap = mf.Manifold.batch_boolean([cap] + flutes, mf.OpType.Add) - ball
        if fins is not None:
            parts[1] = ("fins", parts[1][1] - cap)
        parts.append(("cap", cap))
    if o.hang != "none":
        rt = max(1.4, 0.045 * R)
        rl = max(o.hole / 2 + rt, 0.12 * R)
        ring = mf.Manifold.revolve(mf.CrossSection.circle(rt, 32).translate([rl, 0]), 64)
        ring = ring.rotate([90, 0, 0]).translate([0, 0, top + rl - 0.2 * rt])
        under = cap if cap is not None else ball
        parts.append(("loop", ring - under))
    # The flat foot: everything below it goes, and it sits on the bed.
    parts = [(k, m.trim_by_plane([0, 0, 1], z_foot).translate([0, 0, -z_foot])) for k, m in parts]
    parts = [(k, m) for k, m in parts if not m.is_empty()]

    colours: list[str] = []
    for k, _ in parts:
        c = O.colour_of(o, k)
        if c not in colours:
            colours.append(c)
    bodies = []
    for c in colours:
        ms = [m for k, m in parts if O.colour_of(o, k) == c]
        names = [k for k, _ in parts if O.colour_of(o, k) == c]
        solid = ms[0] if len(ms) == 1 else mf.Manifold.batch_boolean(ms, mf.OpType.Add)
        bodies.append({"color": c, "parts": names, "solid": solid})
    whole = mf.Manifold.batch_boolean([m for _, m in parts], mf.OpType.Add)
    if fins is not None and O.colour_of(o, "fins") != O.colour_of(o, "ornament"):
        warnings.append("Fins in another colour than the ball change filament on every layer: slow, and a lot of purged plastic. "
                        "The same colour for both is usual.")
    if o.fin_width < 0.9 and fins is not None:
        warnings.append(f"Fins {o.fin_width} mm thin are only two lines wide; 1 mm or more prints cleaner.")
    if o.fins == "lattice" and abs(o.twist) < 20:
        warnings.append("A lattice needs some twist (40 degrees or more) for the fins to cross.")
    density = platemod.DENSITY.get(o.material, 1.25)
    area = whole.surface_area()
    shell = area * 0.85                                       # two walls of about 0.42 mm
    grams = round((shell + max(0.0, whole.volume() - shell) * 0.1) * density / 1000, 1)
    lo, hi = np.array(whole.bounding_box()[:3]), np.array(whole.bounding_box()[3:])
    size = [round(float(x), 2) for x in hi - lo]
    label = lambda k: O.LABELS.get(k) or k.capitalize()
    out = {
        "bodies": [{"filament": i + 1, "color": b["color"], "parts": [label(n) for n in b["parts"]],
                    "stl": base64.b64encode(O._stl(b["solid"])).decode()} for i, b in enumerate(bodies)],
        "parts": [{"key": k, "label": label(k), "layer": "3d", "color": O.colour_of(o, k), "default": O.default_colour(o, k)} for k, _ in parts],
        "decos": [{"key": k, "label": lb, "kind": kd, "on": O.decos_for(o).get(k, False)} for k, lb, kd, _ in O.DECOS["ball3d"]],
        "preview": _preview(bodies),
        "size_mm": size, "grams": grams, "letter_mm": None, "warnings": warnings, "filaments": len(bodies),
        "swap_mm": None, "swap_layer": None, "three_d": True,
    }
    if len(bodies) > o.slots:
        warnings.append(f"This uses {len(bodies)} colours, but the printer holds {o.slots}. Give some parts the same colour.")
    if files:
        out["files"] = {
            "stl": O._stl(whole),
            "3mf": O._threemf([(f"Filament {i + 1} {b['color']} ({', '.join(label(n) for n in b['parts'])})", b["solid"]) for i, b in enumerate(bodies)]),
            "zip": O._zip(bodies, label, o),
        }
    return out


def _preview(bodies, size: int = 300) -> str:
    """A shaded picture, seen from the front and a little above: points scattered over the
    surface, the nearest kept per pixel (a depth buffer), lit from the upper left."""
    from PIL import Image
    rng = np.random.default_rng(1)
    meshes = []
    for b in bodies:
        mm = b["solid"].to_mesh()
        V = np.asarray(mm.vert_properties)[:, :3].astype(float)
        F = np.asarray(mm.tri_verts)
        A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        cr = np.cross(B - A, C - A)
        ar = np.linalg.norm(cr, axis=1)
        meshes.append((A, B, C, ar, cr / np.maximum(ar, 1e-12)[:, None], b["color"]))
    total = sum(m[3].sum() for m in meshes)
    P, Nn, Cc = [], [], []
    for A, B, C, ar, nrm, colr in meshes:
        k = int(900_000 * ar.sum() / total) + 1
        idx = rng.choice(len(ar), size=k, p=ar / ar.sum())
        u, v = rng.random(k), rng.random(k)
        flip = u + v > 1
        u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
        P.append(A[idx] + (B[idx] - A[idx]) * u[:, None] + (C[idx] - A[idx]) * v[:, None])
        Nn.append(nrm[idx])
        Cc.append(np.tile([int(colr[i:i + 2], 16) for i in (1, 3, 5)], (k, 1)))
    P, Nn, Cc = np.vstack(P), np.vstack(Nn), np.vstack(Cc).astype(float)
    tilt = math.radians(-18)                                   # look down a little; the camera looks along +y
    rot = np.array([[1, 0, 0], [0, math.cos(tilt), math.sin(tilt)], [0, -math.sin(tilt), math.cos(tilt)]])
    Q = (P - P.mean(axis=0)) @ rot.T
    Nr = Nn @ rot.T
    span = np.ptp(Q[:, [0, 2]], axis=0).max() * 1.04
    px = span / size
    sx = np.clip((Q[:, 0] / px + size / 2).astype(int), 0, size - 1)
    sy = np.clip((size / 2 - Q[:, 2] / px).astype(int), 0, size - 1)
    order = np.argsort(-Q[:, 1])                              # far first, so the near ones overwrite
    L = np.array([-0.45, -0.6, 0.66])
    L /= np.linalg.norm(L)
    shade = 0.3 + 0.7 * np.clip(Nr @ L, 0, 1)
    rgb = np.clip(Cc * shade[:, None], 0, 255).astype(np.uint8)
    img = np.zeros((size, size, 4), np.uint8)
    img[sy[order], sx[order], :3] = rgb[order]
    img[sy[order], sx[order], 3] = 255
    # Where a far point shows through a gap between near ones, take the nearest neighbour's colour.
    from scipy import ndimage
    dep = np.full((size, size), np.inf)
    dep[sy[order], sx[order]] = Q[order, 1]
    near = ndimage.minimum_filter(dep, size=3)
    with np.errstate(invalid="ignore"):
        gap = np.isfinite(dep) & (dep - near > 1.0)
    if gap.any():
        src = np.where(np.isfinite(dep), dep, 1e9)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                sh = np.roll(np.roll(src, dy, 0), dx, 1)
                take = gap & (np.abs(sh - near) < 1e-9)
                img[take, :3] = np.roll(np.roll(img[..., :3], dy, 0), dx, 1)[take]
    filled = img[..., 3] > 0                                  # pixels no point landed on, inside the outline
    holes = ndimage.binary_fill_holes(filled) & ~filled
    if holes.any():
        _, (iy, ix) = ndimage.distance_transform_edt(~filled, return_indices=True)
        img[holes] = img[iy[holes], ix[holes]]
    ys, xs = np.nonzero(img[..., 3])
    im = Image.fromarray(img[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1], "RGBA")
    im = im.resize((im.width * 3 // 2, im.height * 3 // 2), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()
