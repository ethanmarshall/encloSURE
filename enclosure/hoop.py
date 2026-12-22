"""Embroidery hoop helpers: flat discs sized to a hoop, for tracing a design onto the fabric and for
finishing the hoop afterwards.

Kinds:

- ``template``: a disc the size of the hoop with the design on it, the lines in one colour and the
  rest in another (both through the whole thickness, so it is flat on both faces), or the lines raised
  a layer for a one-colour printer. Lay it under the fabric (on a light box or a window) and trace.
  The design is text, or a picture. A picture can be a drawing that already has the hoop's circle in
  it: the circle is found and scaled to the hoop's size, like a hand-drawn template.
- ``blank``: a plain disc the size of the hoop.
- ``backing``: a disc a little smaller than the hoop, to trace onto felt or card for the back of a
  finished hoop. It sits inside the inner ring.
- ``fabric``: a disc bigger than the hoop by a cutting allowance, with a line where the hoop sits,
  for cutting the fabric so there is enough to gather or glue round the back.

Sizes are the hoop's nominal size (the 4 in. printed on a 4 in. hoop), which is about the inside of
the inner ring. Everything is drawn on a fine pixel grid like the stencils and ornaments, traced back
to outlines and extruded. Everything is in millimetres except the hoop size, which is in inches.
"""

from __future__ import annotations

import base64
import io
import math
import re
import zipfile
from dataclasses import dataclass, field, fields

import numpy as np

from . import stencil as S

KINDS = {"template": "Tracing template", "blank": "Plain disc", "backing": "Backing disc (finishing)",
         "fabric": "Fabric cutting guide (finishing)"}
SIZES = [3, 4, 5, 6, 7, 8, 9, 10, 12, 14]          # common hoop sizes, inches


@dataclass
class Hoop:
    kind: str = "template"
    hoop: float = 4.0                   # nominal hoop size, inches
    custom_mm: float = 0.0              # a size in mm instead (0 = use the hoop size)
    layers: int = 3                     # thickness in layers (1 layer tears coming off the bed)
    layer_height: float = 0.2
    copies: int = 1
    style: str = "inlay"                # inlay (two colours, flat) | raised (lines a layer up, one colour is fine)
    design: str = "text"                # text | picture | none
    ring: bool = True                   # a line round the edge (template) or where the hoop sits (fabric)
    ring_width: float = 0.8
    text: str = "Your Name\n2027"
    font: str = "dancing-script"
    align: str = "center"
    line_spacing: float = 1.1
    letter_spacing: float = 0.0
    lines: list = field(default_factory=list)
    text_size: float = 80.0             # % of the room inside the ring
    text_y: float = 0.0                 # mm up (+) or down (-)
    picture_fit: str = "drawing"        # drawing (the picture has the hoop's circle in it) | inside (fit inside the ring)
    picture_circle: int = 1             # with several circles in the drawing: 1 = the biggest, 2 = the next...
    threshold: int = -1                 # picture: 0-255, -1 = automatic
    invert: bool = False                # picture: light lines on a dark background
    thicken: float = 0.0                # widen every line by this much (mm), for fine pens
    backing_gap: float = 3.0            # backing disc: this much smaller across than the hoop (mm)
    allowance: float = 25.0             # fabric guide: extra fabric past the hoop, each side (mm)
    line_color: str = "#111111"
    back_color: str = "#ffffff"
    printer: str = "bambu-h3c"
    material: str = "PLA"


LIMITS = {"hoop": (2, 24), "custom_mm": (0, 620), "layers": (1, 20), "layer_height": (0.08, 0.4), "copies": (1, 12),
          "ring_width": (0.4, 4), "line_spacing": (0.5, 3), "letter_spacing": (-0.2, 1), "text_size": (20, 100),
          "text_y": (-150, 150), "picture_circle": (1, 6), "threshold": (-1, 255), "thicken": (0, 2),
          "backing_gap": (0, 20), "allowance": (5, 80)}
CHOICES = {"kind": tuple(KINDS), "style": ("inlay", "raised"), "design": ("text", "picture", "none"),
           "picture_fit": ("drawing", "inside"), "align": ("left", "center", "right", "justify"), "font": tuple(S.FONTS) + ("upload",)}


def options(given: dict | None) -> Hoop:
    """Options from a request, checked and clamped like the ornament's."""
    o = Hoop()
    names = {f.name for f in fields(Hoop)}
    for k, v in (given or {}).items():
        if k not in names or v is None or (v == "" and k != "text"):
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
        elif k in ("line_color", "back_color"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                raise ValueError(f"{k}: a colour like #111111")
            v = str(v).lower()
        else:
            v = str(v)
        setattr(o, k, v)
    o.text = o.text.replace("\r\n", "\n")[:300]
    return o


def hoop_mm(o: Hoop) -> float:
    return o.custom_mm if o.custom_mm > 0 else o.hoop * 25.4


def diameter(o: Hoop) -> float:
    """The disc's diameter for its kind."""
    d = hoop_mm(o)
    if o.kind == "backing":
        return d - o.backing_gap
    if o.kind == "fabric":
        return d + 2 * o.allowance
    return d


def _inches(mm: float) -> str:
    return f"{mm / 25.4:.2f} in"


# ---------------------------------------------------------------- the design

def _find_circles(ink: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Ring-like marks in a drawing, biggest first, as (x0, y0, x1, y1) boxes: pieces whose box is
    about square, a good part of the picture across, and mostly empty inside."""
    from scipy import ndimage
    lab, n = ndimage.label(ink)
    if not n:
        return []
    side = min(ink.shape)
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if min(w, h) < 0.25 * side or not 0.85 <= w / h <= 1.18:
            continue
        fill = (lab[sl] == i).sum() / (w * h)
        if fill > 0.35:
            continue
        out.append((sl[1].start, sl[0].start, sl[1].stop, sl[0].stop))
    out.sort(key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
    return out


def _picture_ink(o: Hoop, data: bytes, name: str, warnings: list) -> tuple[np.ndarray, bool]:
    """The picture's lines (True = line) and whether it is a drawing cropped to its circle."""
    st = S.Stencil(mode="picture", threshold=o.threshold, invert=o.invert)
    grey = S._grey_picture(data, name or "picture.png", st)
    a = np.asarray(grey, dtype=np.uint8)
    t = S.otsu(a) if o.threshold < 0 else o.threshold
    ink = (a > t) if o.invert else (a <= t)
    if not ink.any() or ink.all():
        raise ValueError("the picture is all one shade at this threshold. Move the threshold or tick Light lines on dark")
    drawing = False
    if o.picture_fit == "drawing":
        circles = _find_circles(ink)
        if not circles:
            warnings.append("No circle was found in the picture, so it is fitted inside the hoop's ring instead.")
        else:
            k = min(o.picture_circle, len(circles)) - 1
            if len(circles) > 1:
                warnings.append(f"The picture has {len(circles)} circles; this uses circle {k + 1} (1 is the biggest). "
                                "Change \"Which circle\" for another, and make each one separately.")
            x0, y0, x1, y1 = circles[k]
            ink = ink[y0:y1, x0:x1]
            drawing = True
    if not drawing:
        ys, xs = np.nonzero(ink)
        ink = ink[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    return ink, drawing


def _resize(mask: np.ndarray, w: int, h: int) -> np.ndarray:
    from PIL import Image
    im = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8))
    return np.asarray(im.resize((max(1, w), max(1, h)), Image.LANCZOS)) < 128


def _paste(canvas: np.ndarray, m: np.ndarray, left: int, top: int) -> None:
    H, W = canvas.shape
    h, w = m.shape
    ys0, xs0, ys1, xs1 = max(0, top), max(0, left), min(H, top + h), min(W, left + w)
    if ys1 > ys0 and xs1 > xs0:
        canvas[ys0:ys1, xs0:xs1] |= m[ys0 - top: ys1 - top, xs0 - left: xs1 - left]


# ---------------------------------------------------------------- the disc

def make(o: Hoop, data: bytes | None = None, name: str = "", font_data: bytes | None = None, files: bool = False) -> dict:
    """The disc: one STL per colour (for the 3D view), a picture, the numbers and warnings. With
    *files*, also the downloads: a 3MF with every copy (a part per colour), a ZIP of one STL per
    colour, and one joined STL."""
    from scipy import ndimage

    from . import ornament as orn
    from . import plate as platemod
    warnings: list[str] = []
    D = diameter(o)
    if D < 20:
        raise ValueError("that disc would be under 20 mm across; make the hoop bigger or the backing gap smaller")
    px = max(0.04, D / 2400)                              # mm per pixel
    pad = 4
    N = round(D / px) + 2 * pad
    c = N / 2
    yy, xx = np.ogrid[:N, :N]
    rr = np.hypot(xx - c + 0.5, yy - c + 0.5)
    R = D / 2 / px
    disc = rr <= R
    ink = np.zeros_like(disc)
    letter = None

    lined = o.kind in ("template", "fabric")
    ring_r = (hoop_mm(o) / 2 / px) if o.kind == "fabric" else R
    rw = o.ring_width / px
    drawing = False
    if lined and o.design == "picture":
        if not data:
            raise ValueError("choose a picture of the design")
        pic, drawing = _picture_ink(o, data, name, warnings)
        if drawing:                                       # the drawing's circle becomes the ring
            side = round(2 * ring_r)
            m = _resize(pic, side, side)
            _paste(ink, m, round(c - side / 2), round(c - side / 2))
    ringm = (rr <= ring_r) & (rr > ring_r - rw) if lined and o.ring and not drawing else np.zeros_like(disc)
    inner_r = ring_r - (rw if o.ring or drawing else 0) - 1.0 / px
    box_w, box_h = 1.45 * inner_r, 1.1 * inner_r
    f = o.text_size / 100
    if lined and o.design == "picture" and not drawing:
        sc = min(box_w * f / pic.shape[1], box_h * f / pic.shape[0])
        w, h = round(pic.shape[1] * sc), round(pic.shape[0] * sc)
        _paste(ink, _resize(pic, w, h), round(c - w / 2), round(c - h / 2 - o.text_y / px))
    elif lined and o.design == "text" and o.text.strip():
        st = S.Stencil(text=o.text, font=o.font, align=o.align, line_spacing=o.line_spacing,
                       letter_spacing=o.letter_spacing, lines=o.lines)
        grey, cap_px, missing = S._grey_text(st, font_data)
        if missing:
            warnings.append(f"This font has no {' '.join(missing[:12])}; pick another font or retype them.")
        a = np.asarray(grey) < 128
        ys, xs = np.nonzero(a)
        a = a[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
        sc = min(box_w * f / a.shape[1], box_h * f / a.shape[0])
        w, h = round(a.shape[1] * sc), round(a.shape[0] * sc)
        _paste(ink, _resize(a, w, h), round(c - w / 2), round(c - h / 2 - o.text_y / px))
        if cap_px:
            letter = round(cap_px * sc * px, 1)
    if o.thicken > 0 and ink.any():
        ink = ndimage.distance_transform_edt(~ink) <= o.thicken / 2 / px
    if ink.any() and not drawing:
        spill = ink & ~(rr <= ring_r - (rw if o.ring else 0) - 0.3 / px)
        if spill.sum() * px * px > 1.0:
            warnings.append("Some of the design runs into the ring or off the disc. Make it smaller or move it.")
    ink = (ink | ringm) & disc
    if ink.any():
        # The narrowest strokes: the thickest point of each piece of line, doubled.
        lab, n = ndimage.label(ink)
        if n:
            dist = ndimage.distance_transform_edt(ink)
            widest = ndimage.maximum(dist, lab, index=np.arange(1, n + 1)) * 2 * px
            thin = int((widest < 0.42).sum())
            if thin:
                warnings.append(f"{thin} piece(s) of the lines are under 0.42 mm wide and may not print with a 0.4 mm nozzle. "
                                "Raise \"Widen lines\" a little.")

    # Parts and their colours.
    lh = o.layer_height
    base_t = o.layers * lh
    if o.layers < 2:
        warnings.append("One layer is fragile and tends to tear coming off the bed; 3 or more is sturdier.")
    inlay = o.style == "inlay"
    parts = [("disc", "body", disc & ~ink if inlay else disc)]
    if ink.any():
        parts.append(("lines", "inlay" if inlay else "raised", ink))
    colour = {"disc": o.back_color, "lines": o.line_color}

    import manifold3d as mf
    shift = [-c * px, -(N - c) * px]

    def solid(mask, t, z=0.0):
        cs = S._trace(mask, px).translate(shift)
        return None if cs.is_empty() else mf.Manifold.extrude(cs, t).translate([0, 0, z])

    bodies = []
    for key, layer, m in parts:
        sld = solid(m, lh if layer == "raised" else base_t, base_t if layer == "raised" else 0.0)
        if sld is not None and not sld.is_empty():
            bodies.append({"key": key, "color": colour[key], "solid": sld})
    if not bodies:
        raise ValueError("nothing was left of the disc")
    whole = solid(disc, base_t)
    if not inlay and ink.any():
        whole = whole + solid(ink, lh, base_t)
    thick = round(base_t + (lh if not inlay and ink.any() else 0), 2)
    density = platemod.DENSITY.get(o.material, 1.25)
    grams = round(whole.volume() / 1000 * density, 1)

    # Copies on the bed.
    bed = platemod.BEDS.get(o.printer, (250, 250))
    gap = 6.0
    cols = max(1, int((bed[0] + gap) // (D + gap)))
    rows_fit = max(1, int((bed[1] + gap) // (D + gap)))
    if D > min(bed):
        warnings.append(f"At {D:.0f} mm across it's bigger than the printer's bed.")
    elif o.copies > cols * rows_fit:
        warnings.append(f"{o.copies} copies don't fit on the bed at once; {cols * rows_fit} do. The rest are laid out past the edge.")
    places = []
    for i in range(o.copies):
        r_, c_ = divmod(i, cols)
        places.append((c_ * (D + gap), -r_ * (D + gap)))
    if places:
        mx = (max(p[0] for p in places) + min(p[0] for p in places)) / 2
        my = (max(p[1] for p in places) + min(p[1] for p in places)) / 2
        places = [(x - mx, y - my) for x, y in places]

    label = {"disc": "Disc", "lines": "Lines"}
    names = {"template": "Hoop template", "blank": "Hoop disc", "backing": "Hoop backing", "fabric": "Fabric guide"}
    swap = None
    if not inlay and ink.any():
        swap = {"mm": round(base_t, 2), "layer": o.layers + 1}
    out = {
        "bodies": [{"filament": i + 1, "color": b["color"], "parts": [label[b["key"]]],
                    "stl": base64.b64encode(orn._stl(b["solid"])).decode()} for i, b in enumerate(bodies)],
        "preview": orn._preview(disc, np.zeros_like(disc), parts, o, lambda _o, k: colour[k]),
        "diameter_mm": round(D, 2), "diameter_in": round(D / 25.4, 3), "hoop_mm": round(hoop_mm(o), 2),
        "thickness_mm": thick, "layers": o.layers, "grams": round(grams * o.copies, 1), "grams_each": grams,
        "copies": o.copies, "letter_mm": letter, "filaments": len(bodies), "warnings": warnings,
        "swap_mm": swap["mm"] if swap else None, "swap_layer": swap["layer"] if swap else None,
        "found_drawing": drawing,
    }
    if files:
        objects = []
        for i, (x, y) in enumerate(places, start=1):
            objects.append((f"{names[o.kind]} {i}", [(f"{label[b['key']]} {b['color']}", b["solid"].translate([x, y, 0]), k)
                                                    for k, b in enumerate(bodies, start=1)]))
        joined = None
        for x, y in places:
            m = whole.translate([x, y, 0])
            joined = m if joined is None else joined + m
        per_colour = []
        for k, b in enumerate(bodies, start=1):
            s_ = None
            for x, y in places:
                m = b["solid"].translate([x, y, 0])
                s_ = m if s_ is None else s_ + m
            per_colour.append((k, b, s_))
        out["files"] = {"stl": orn._stl(joined), "3mf": _threemf(objects), "zip": _zip(per_colour, label, names[o.kind])}
    return out


def _zip(per_colour, label, title: str) -> bytes:
    buf = io.BytesIO()
    lines = [f"{title}, one STL per filament. They share one origin, so load them all at once and say yes to",
             "loading them as one object with several parts; then give each part its filament.", ""]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, b, s_ in per_colour:
            nm = f"filament-{k}-{label[b['key']].lower()}-{b['color'].lstrip('#')}.stl"
            from .ornament import _stl
            z.writestr(nm, _stl(s_))
            lines.append(f"Filament {k}: {b['color']}  ({label[b['key']]})  -> {nm}")
        z.writestr("README.txt", "\n".join(lines) + "\n")
    return buf.getvalue()


def _threemf(objects: list) -> bytes:
    """A 3MF with one object per copy, each made of its colour parts, in the layout PrusaSlicer writes
    (Metadata/Slic3r_PE_model.config says which triangles are which part and which filament each
    uses), like the ornament's. Bambu Studio, OrcaSlicer and PrusaSlicer open each copy as one object."""
    res, cfg, build = [], [], []
    for oid, (oname, parts) in enumerate(objects, start=1):
        verts, tris, ranges, base, first = [], [], [], 0, 0
        for pname, m, ext in parts:
            mm = m.to_mesh()
            v = np.asarray(mm.vert_properties)[:, :3]
            t = np.asarray(mm.tri_verts) + base
            verts.append(v)
            tris.append(t)
            ranges.append((pname, first, first + len(t) - 1, ext))
            first += len(t)
            base += len(v)
        V, T = np.vstack(verts), np.vstack(tris)
        vx = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in V)
        tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in T)
        res.append(f'<object id="{oid}" type="model" name="{oname}"><mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh></object>')
        build.append(f'<item objectid="{oid}"/>')
        vols = "".join(
            f'<volume firstid="{a}" lastid="{b}"><metadata type="volume" key="name" value="{pn}"/>'
            f'<metadata type="volume" key="volume_type" value="ModelPart"/><metadata type="volume" key="extruder" value="{ext}"/></volume>'
            for pn, a, b, ext in ranges)
        cfg.append(f'<object id="{oid}" instances_count="1"><metadata type="object" key="name" value="{oname}"/>{vols}</object>')
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<metadata name="Application">EncloSURE hoop</metadata><resources>' + "".join(res) +
             '</resources><build>' + "".join(build) + '</build></model>')
    config = '<?xml version="1.0" encoding="UTF-8"?>\n<config>' + "".join(cfg) + '</config>'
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
