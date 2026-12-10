"""Christmas ornaments: a flat shape (ball, star, tree, bell, heart, stocking, circle or a generated
snowflake) with raised or cut-through text, an optional raised rim and a hanging tab.

It's drawn on a fine pixel grid like the stencils (stencil.py), and reuses their text layout, fonts,
bridges and tracing. The base and the raised parts (text and rim) come out as separate bodies too,
so a multi-colour printer can print them in two colours, plus one STL with both joined, a 3MF with
the two as parts of one object, and the height to change filament at on a one-colour printer.
Everything is in millimetres.
"""

from __future__ import annotations

import base64
import io
import math
import zipfile
from dataclasses import dataclass, field, fields
from datetime import date

import numpy as np

from . import stencil as S

SHAPES = {"ball": "Ball", "star": "Star", "tree": "Tree", "bell": "Bell", "heart": "Heart",
          "stocking": "Stocking", "snowflake": "Snowflake", "circle": "Circle"}


def _year() -> int:
    return date.today().year


@dataclass
class Ornament:
    shape: str = "ball"
    size: float = 80.0                  # overall width, mm
    base: float = 2.4                   # plate thickness
    raised: float = 1.2                 # height of the raised text and rim above the plate
    text: str = field(default_factory=lambda: f"Merry\nChristmas\n{_year()}")
    font: str = "lobster"
    align: str = "center"
    line_spacing: float = 1.1
    letter_spacing: float = 0.0
    lines: list = field(default_factory=list)
    text_style: str = "raised"          # raised | cut (through, with bridges) | none
    text_size: float = 90.0             # % of the room the shape has for text
    text_y: float = 0.0                 # mm up (+) or down (-) from where the shape puts text
    rim: bool = True
    rim_width: float = 2.0
    hang: str = "tab"                   # tab (a round tab on top with a hole) | hole (a hole in the shape) | none
    hole: float = 4.0                   # hanging hole diameter
    seed: int = 7                       # snowflake
    branches: int = 3
    stroke: float = 2.6                 # snowflake line width
    center: float = 45.0                # snowflake centre plate, % of its radius (0 = none)
    bridge: float = 1.2                 # for cut-through text
    color: str = "#c0262d"              # for the pictures only
    accent: str = "#f8f4e8"
    printer: str = "bambu-h3c"
    material: str = "PLA"


LIMITS = {"size": (30, 250), "base": (0.8, 8), "raised": (0, 5), "line_spacing": (0.5, 3), "letter_spacing": (-0.2, 1),
          "text_size": (20, 100), "text_y": (-100, 100), "rim_width": (0.8, 6), "hole": (2, 10), "seed": (0, 10**9),
          "branches": (1, 5), "stroke": (1.0, 8), "center": (0, 70), "bridge": (0.6, 5)}
CHOICES = {"shape": tuple(SHAPES), "align": ("left", "center", "right", "justify"), "text_style": ("raised", "cut", "none"),
           "hang": ("tab", "hole", "none"), "font": tuple(S.FONTS) + ("upload",)}


def options(given: dict | None) -> Ornament:
    """Options from a request, checked like the stencil's."""
    import re
    o = Ornament()
    names = {f.name for f in fields(Ornament)}
    for k, v in (given or {}).items():
        if k not in names or v is None or (v == "" and k != "text"):   # empty text is a choice: no words
            continue
        if k == "lines":
            o.lines = S._line_specs(v)
            continue
        cur = getattr(o, k)
        if isinstance(cur, bool):
            v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
        elif isinstance(cur, (int, float)):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k}: a number") from None
            if not math.isfinite(v):
                raise ValueError(f"{k}: a number")
            lo, hi = LIMITS.get(k, (-1e9, 1e9))
            v = min(max(v, lo), hi)
            v = int(round(v)) if isinstance(cur, int) else v
        elif k in CHOICES:
            if v not in CHOICES[k]:
                raise ValueError(f"{k}: one of {', '.join(CHOICES[k])}")
        elif k in ("color", "accent"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                raise ValueError(f"{k}: a colour like #c0262d")
        else:
            v = str(v)
        setattr(o, k, v)
    o.text = o.text.replace("\r\n", "\n")[:300]
    return o


# ---------------------------------------------------------------- shapes, in units about 1 wide, y up

def _circle(cx, cy, r, n=180):
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return list(zip(cx + r * np.cos(a), cy + r * np.sin(a)))


def _shape(name: str):
    """The shape's polygons (unioned) and the box its text goes in: (cx, cy, w, h). Also how round
    its corners should be, in mm."""
    if name in ("ball", "circle"):
        polys = [_circle(0, 0, 0.5)]
        if name == "ball":
            polys.append([(-0.13, 0.44), (0.13, 0.44), (0.13, 0.565), (-0.13, 0.565)])
        return polys, (0, 0, 0.78, 0.6), 1.0
    if name == "star":
        pts = []
        for k in range(10):
            a = math.radians(90 + 36 * k)
            r = 0.5 if k % 2 == 0 else 0.5 * 0.45
            pts.append((r * math.cos(a), r * math.sin(a)))
        return [pts], (0, -0.02, 0.4, 0.24), 2.0
    if name == "tree":
        polys = [[(0, 0.62), (0.25, 0.27), (-0.25, 0.27)], [(0, 0.43), (0.38, 0.0), (-0.38, 0.0)],
                 [(0, 0.2), (0.5, -0.37), (-0.5, -0.37)], [(-0.08, -0.36), (0.08, -0.36), (0.08, -0.52), (-0.08, -0.52)]]
        return polys, (0, -0.2, 0.58, 0.2), 1.5
    if name == "bell":
        right = [(0.2 * math.cos(a), 0.3 + 0.2 * math.sin(a)) for a in np.linspace(math.pi / 2, 0, 20)]
        for y in np.linspace(0.3, -0.32, 30):
            right.append((0.2 + 0.28 * ((0.3 - y) / 0.62) ** 2.0, y))
        right += [(0.5, -0.4), (0.0, -0.4)]
        pts = right + [(-x, y) for x, y in reversed(right[1:-1])]
        return [pts, _circle(0, -0.45, 0.08, 60)], (0, -0.12, 0.56, 0.28), 1.5
    if name == "heart":
        t = np.linspace(0, 2 * math.pi, 240, endpoint=False)
        x = 16 * np.sin(t) ** 3
        y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
        x, y = x / 33, (y + 2) / 33
        return [list(zip(x, y))], (0, 0.03, 0.56, 0.34), 1.0
    if name == "stocking":
        leg = [(-0.22, 0.34), (0.13, 0.34), (0.13, -0.02), (0.4, -0.13), (0.5, -0.25), (0.48, -0.37), (0.38, -0.45),
               (0.03, -0.45), (-0.15, -0.37), (-0.22, -0.2)]
        cuff = [(-0.28, 0.32), (0.19, 0.32), (0.19, 0.5), (-0.28, 0.5)]
        return [leg, cuff], (-0.045, 0.41, 0.42, 0.14), 3.0
    raise ValueError(f"shape: one of {', '.join(SHAPES)}")


def _snowflake(o: Ornament, img, cx: float, cy: float, R: float, px: float) -> None:
    """Draw a six-armed snowflake from *o.seed*: each arm a line with side branches at 45 or 60
    degrees (mirrored), a tip, sometimes a ring joining the arms, and a hexagonal plate in the middle."""
    from PIL import ImageDraw
    rng = np.random.default_rng(int(o.seed))
    d = ImageDraw.Draw(img)
    w = max(2, round(o.stroke / px))

    def line(p, q):
        d.line([p, q], fill=255, width=w)
        for x, y in (p, q):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)

    ts = np.sort(rng.uniform(0.25, 0.86, o.branches))
    for i in range(1, len(ts)):                      # keep branches apart
        ts[i] = max(ts[i], ts[i - 1] + 0.1)
    ts = ts[ts < 0.92]
    lens = [rng.uniform(0.2, 0.4) * (1.05 - t * 0.55) for t in ts]
    angs = [math.radians(rng.choice([45, 60])) for _ in ts]
    tip = rng.choice(["fork", "diamond", "plain"])
    ring = rng.uniform() < 0.5
    ring_r = rng.uniform(0.32, 0.5)
    twig = o.branches >= 4

    for k in range(6):
        a = math.radians(90 + 60 * k)
        ux, uy = math.cos(a), -math.sin(a)                  # image y runs down
        vx, vy = -uy, ux
        P = lambda s, t=0.0: (cx + R * (s * ux + t * vx), cy + R * (s * uy + t * vy))
        line(P(0), P(1))
        for t, L, an in zip(ts, lens, angs):
            for side in (-1, 1):
                e = (t + L * math.cos(an), side * L * math.sin(an))
                line(P(t), P(*e))
                if twig:
                    m = (t + 0.55 * L * math.cos(an), side * 0.55 * L * math.sin(an))
                    line(P(*m), P(m[0] + 0.1, m[1] + side * 0.02))
        if tip == "fork":
            for side in (-1, 1):
                line(P(0.9), P(1.0, side * 0.08))
        elif tip == "diamond":
            q = [P(0.86), P(0.95, 0.06), P(1.04), P(0.95, -0.06)]
            d.polygon(q, fill=255)
        if ring:
            b = math.radians(90 + 60 * (k + 1))
            q = (cx + R * ring_r * math.cos(b), cy - R * ring_r * math.sin(b))
            line(P(ring_r), q)
    if o.center > 0:
        rc = R * o.center / 100
        d.polygon([(cx + rc * math.cos(math.radians(30 + 60 * k)), cy - rc * math.sin(math.radians(30 + 60 * k))) for k in range(6)], fill=255)


# ---------------------------------------------------------------- making it

def make(o: Ornament, font_data: bytes | None = None) -> dict:
    from PIL import Image, ImageDraw
    from scipy import ndimage

    from . import plate as platemod
    warnings: list[str] = []
    px = max(0.05, o.size * 1.5 / 2000)                    # mm per pixel
    pad = round((o.hole + 9) / px)
    if o.shape == "snowflake":
        W = H = round(o.size / px) + 2 * pad
        img = Image.new("L", (W, H), 0)
        R = o.size / 2 / px - (o.stroke / px) / 2
        cx, cy = W / 2, H / 2
        _snowflake(o, img, cx, cy, R, px)
        shape = np.asarray(img) > 127
        rc = R * o.center / 100
        tbox = (cx, cy, 1.3 * rc, 0.95 * rc) if o.center > 0 else None
        corner = 0.0
    else:
        polys, (bx, by, bw, bh), corner = _shape(o.shape)
        allp = np.vstack([np.asarray(p) for p in polys])
        x0, y0 = allp.min(axis=0)
        x1, y1 = allp.max(axis=0)
        k = o.size / (x1 - x0) / px                          # pixels per unit
        W, H = round((x1 - x0) * k) + 2 * pad, round((y1 - y0) * k) + 2 * pad
        to_px = lambda x, y: ((x - x0) * k + pad, (y1 - y) * k + pad)
        img = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(img)
        for p in polys:
            d.polygon([to_px(x, y) for x, y in p], fill=255)
        shape = np.asarray(img) > 127
        bcx, bcy = to_px(bx, by)
        tbox = (bcx, bcy, bw * k, bh * k)
    if corner > 0:                                           # round the points a little
        r = corner / px
        shape = ndimage.distance_transform_edt(~(ndimage.distance_transform_edt(shape) > r)) <= r

    holes = np.zeros_like(shape)
    yy, xx = np.ogrid[:H, :W]
    if o.hang != "none":
        cols = np.nonzero(shape.any(axis=0))[0]
        mid = int(round((cols.min() + cols.max()) / 2))
        band = shape[:, max(0, mid - 3): mid + 4].any(axis=1)
        top = int(np.nonzero(band)[0].min())
        rh = o.hole / 2 / px
        hang = o.hang
        if hang == "hole":
            cyh = top + (o.hole / 2 + 2.2) / px
            inside = ndimage.distance_transform_edt(shape)
            if inside[int(cyh), mid] * px < o.hole / 2 + 1.2:
                warnings.append("The shape is too narrow at the top for a hole inside it, so it has a tab instead.")
                hang = "tab"
            else:
                holes |= (xx - mid) ** 2 + (yy - cyh) ** 2 <= rh * rh
        if hang == "tab":
            rt = rh + 2.4 / px
            cyt = top - rh - 0.8 / px
            shape = shape | ((xx - mid) ** 2 + (yy - cyt) ** 2 <= rt * rt) | ((np.abs(xx - mid) <= rt) & (yy >= cyt) & (yy <= top + rt))
            holes |= (xx - mid) ** 2 + (yy - cyt) ** 2 <= rh * rh
    plate_area = shape & ~holes

    # Text, laid out by the stencil's layout and fitted into the shape's text box.
    ink = np.zeros_like(shape)
    letter = None
    if o.text_style != "none" and o.text.strip():
        if tbox is None:
            warnings.append("This snowflake has no centre plate for text; raise \"Centre plate\" to add one.")
        else:
            st = S.Stencil(text=o.text, font=o.font, align=o.align, line_spacing=o.line_spacing,
                           letter_spacing=o.letter_spacing, lines=o.lines)
            grey, cap_px, missing = S._grey_text(st, font_data)
            if missing:
                warnings.append(f"This font has no {' '.join(missing[:12])}; pick another font or retype them.")
            a = np.asarray(grey) < 128
            ys, xs = np.nonzero(a)
            grey = grey.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
            tcx, tcy, tw, th = tbox
            f = o.text_size / 100
            sc = min(tw * f / grey.width, th * f / grey.height)
            nw, nh = max(1, round(grey.width * sc)), max(1, round(grey.height * sc))
            g = np.asarray(grey.resize((nw, nh), Image.LANCZOS)) < 128
            left = int(round(tcx - nw / 2))
            topy = int(round(tcy - nh / 2 - o.text_y / px))
            ys0, xs0 = max(0, topy), max(0, left)
            ys1, xs1 = min(H, topy + nh), min(W, left + nw)
            if ys1 > ys0 and xs1 > xs0:
                ink[ys0:ys1, xs0:xs1] = g[ys0 - topy: ys1 - topy, xs0 - left: xs1 - left]
            if cap_px:
                letter = round(cap_px * sc * px, 1)
                if letter < 4:
                    warnings.append(f"Capital letters come out {letter} mm tall; under about 4 mm they lose detail. Use fewer words or a bigger ornament.")
            inner = ndimage.distance_transform_edt(plate_area) * px > (o.rim_width + 0.6 if o.rim else 0.8)
            if (ink & ~inner).sum() * px * px > 1.0:
                warnings.append("Some of the text runs off the ornament (or into the rim). Make the text smaller or move it.")
            ink &= inner

    # The two parts: the plate, and what's raised on it.
    base = plate_area.copy()
    raised = np.zeros_like(shape)
    if o.text_style == "cut" and ink.any():
        base &= ~ink
        ys_, xs_ = np.nonzero(base)
        k_ = int(np.argmin(xs_))
        base, _, tied, dropped, stranded = S._bridge(base, (int(ys_[k_]), int(xs_[k_])), S.Stencil(bridge=o.bridge, min_island=1.0), px)
        if stranded:
            warnings.append(f"{stranded} piece(s) of the letters couldn't be bridged and will fall out.")
    elif o.text_style == "raised":
        raised |= ink
    if o.rim and o.raised > 0 and o.shape != "snowflake":       # a rim would cover a snowflake's thin lines
        raised |= plate_area & (ndimage.distance_transform_edt(plate_area) * px <= o.rim_width)
    raised &= base
    if o.raised <= 0:
        raised[:] = False
    if o.shape == "snowflake" and o.stroke < 1.6:
        warnings.append(f"Snowflake lines {o.stroke} mm wide are fragile; 2 mm or more is sturdier.")

    import manifold3d as mf
    cs_base = S._trace(base, px)
    if cs_base.is_empty():
        raise ValueError("nothing was left of the ornament")
    bx0, by0, bx1, by1 = cs_base.bounds()
    shift = [-(bx0 + bx1) / 2, -(by0 + by1) / 2]
    cs_base = cs_base.translate(shift)
    m_base = mf.Manifold.extrude(cs_base, o.base)
    m_raised = None
    if raised.any():
        cs_r = S._trace(raised, px).translate(shift)
        if not cs_r.is_empty():
            m_raised = mf.Manifold.extrude(cs_r, o.raised).translate([0, 0, o.base])
    whole = m_base + m_raised if m_raised is not None else m_base
    density = platemod.DENSITY.get(o.material, 1.25)
    grams = round(whole.volume() / 1000 * density, 1)
    size = [round(bx1 - bx0, 2), round(by1 - by0, 2), round(o.base + (o.raised if m_raised is not None else 0), 2)]
    bed = platemod.BEDS.get(o.printer)
    if bed and (size[0] > bed[0] or size[1] > bed[1]) and (size[1] > bed[0] or size[0] > bed[1]):
        warnings.append(f"At {size[0]:.0f} × {size[1]:.0f} mm it's bigger than the printer's bed.")
    stl_base, stl_raised = _stl(m_base), _stl(m_raised) if m_raised is not None else None
    layer = 0.2
    return {
        "stl": base64.b64encode(_stl(whole)).decode(),
        "base_stl": base64.b64encode(stl_base).decode(),
        "raised_stl": base64.b64encode(stl_raised).decode() if stl_raised else None,
        "threemf": base64.b64encode(_threemf([("ornament", m_base)] + ([("raised", m_raised)] if m_raised is not None else []))).decode(),
        "preview": _preview(shape, holes, base, raised, o),
        "size_mm": size, "grams": grams, "letter_mm": letter, "warnings": warnings,
        "swap_mm": round(o.base, 2) if m_raised is not None else None,
        "swap_layer": int(round(o.base / layer)) + 1 if m_raised is not None else None,
    }


def _stl(m) -> bytes:
    import trimesh
    mm = m.to_mesh()
    t = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=False)
    return t.export(file_type="stl")


def _threemf(parts: list) -> bytes:
    """A 3MF holding one object made of the parts, in the layout PrusaSlicer writes (one mesh, with
    Metadata/Slic3r_PE_model.config saying which triangles belong to which part and which filament
    each uses). PrusaSlicer, OrcaSlicer and Bambu Studio open it as one ornament with the parts
    stacked as designed; each part can then get its own filament."""
    verts, tris, ranges, base = [], [], [], 0
    for name, m in parts:
        mm = m.to_mesh()
        v = np.asarray(mm.vert_properties)[:, :3]
        t = np.asarray(mm.tri_verts) + base
        first = sum(len(x) for x in tris)
        verts.append(v)
        tris.append(t)
        ranges.append((name, first, first + len(t) - 1))
        base += len(v)
    V, T = np.vstack(verts), np.vstack(tris)
    vx = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in V)
    tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in T)
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<metadata name="Application">EncloSURE ornament</metadata><resources>'
             f'<object id="1" type="model" name="Ornament"><mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh></object>'
             '</resources><build><item objectid="1"/></build></model>')
    vols = "".join(
        f'<volume firstid="{a}" lastid="{b}"><metadata type="volume" key="name" value="{name}"/>'
        f'<metadata type="volume" key="volume_type" value="ModelPart"/><metadata type="volume" key="extruder" value="{k}"/></volume>'
        for k, (name, a, b) in enumerate(ranges, start=1))
    config = ('<?xml version="1.0" encoding="UTF-8"?>\n<config><object id="1" instances_count="1">'
              '<metadata type="object" key="name" value="Ornament"/>' + vols + '</object></config>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/Slic3r_PE_model.config", config)
    return buf.getvalue()


def _preview(shape, holes, base, raised, o: Ornament) -> str:
    """A flat PNG in the chosen colours, with a soft shadow on the raised parts."""
    from PIL import Image
    from scipy import ndimage
    H, W = shape.shape
    hexrgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    img = np.empty((H, W, 4), np.uint8)
    img[:] = (0, 0, 0, 0)
    img[base] = (*hexrgb(o.color), 255)
    shade = ndimage.shift(raised.astype(float), (3, 3), order=0) > 0.5
    img[base & shade & ~raised] = (np.array(hexrgb(o.color)) * 0.7).astype(np.uint8).tolist() + [255]
    img[raised] = (*hexrgb(o.accent), 255)
    ys, xs = np.nonzero(base)
    im = Image.fromarray(img[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1], "RGBA")
    im.thumbnail((700, 700), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()
