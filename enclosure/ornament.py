"""Christmas ornaments: a flat shape (ball, star, tree, bell, heart, stocking, circle or a generated
snowflake) with raised or cut-through text, decorations, an optional raised rim and a hanging tab,
in as many colours as the printer has filaments.

It's drawn on a fine pixel grid like the stencils (stencil.py), and reuses their text layout, fonts,
bridges and tracing. Every part has its own colour:

- the body, and *inlays*: regions of the body in another colour through its whole thickness (a
  ball's cap, a tree's trunk and the star on top, a stocking's cuff, heel and toe, a snowflake's
  centre and tips);
- *raised* parts on top: the rim, decorations (bands, an inner outline, baubles, garland, stripes,
  a dotted ring, sprinkles of dots, stars or snowflakes) and each line of text.

Raised parts that overlap are settled by priority (text over sprinkles over decorations over the
rim), so no two colours claim the same spot. Parts of the same colour are merged into one body per
filament, which goes in a 3MF as the parts of one object (filament 1, 2, ...), in a ZIP as one STL
each, and joined into one STL. Everything is in millimetres.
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
          "stocking": "Stocking", "snowflake": "Snowflake", "circle": "Circle", "gingerbread": "Gingerbread",
          "gift": "Gift", "santahat": "Santa hat", "bulb": "Light bulb", "snowglobe": "Snow globe",
          "candycane": "Candy cane", "mitten": "Mitten", "snowman": "Snowman", "gnome": "Gnome", "ball3d": "3D ball"}
# Each shape's decorations: key, label, inlay (through the body) or raised, on by default.
DECOS = {
    "ball": [("cap", "Cap", "inlay", True), ("bands", "Bands", "raised", True), ("zigzag", "Zig-zag", "raised", False),
             ("dotrows", "Rows of dots", "raised", False)],
    "star": [("inner", "Inner star", "raised", True)],
    "tree": [("trunk", "Trunk", "inlay", True), ("topper", "Star on top", "inlay", True), ("baubles", "Baubles", "raised", True),
             ("garland", "Garland", "raised", False), ("icing", "Icing stripes", "raised", False)],
    "bell": [("clapper", "Clapper", "inlay", True), ("band", "Band", "raised", True)],
    "heart": [("inner", "Inner heart", "raised", True)],
    "stocking": [("cuff", "Cuff", "inlay", True), ("heel", "Heel and toe", "inlay", True), ("stripes", "Stripes", "raised", False)],
    "circle": [("ring", "Dotted ring", "raised", False)],
    "snowflake": [("centre", "Centre", "inlay", True), ("tips", "Tips", "inlay", True)],
    "gingerbread": [("hat", "Santa hat", "inlay", True), ("brim", "Hat trim", "inlay", True), ("pompom", "Pom-pom", "inlay", True),
                    ("eyes", "Eyes", "raised", True), ("cheeks", "Cheeks", "raised", True), ("smile", "Smile", "raised", True),
                    ("icing", "Icing", "raised", True), ("buttons", "Buttons", "raised", False)],
    "gift": [("ribbon", "Ribbon", "inlay", True), ("bow", "Bow", "inlay", True)],
    "santahat": [("trim", "Fluffy trim", "inlay", True), ("pompom", "Pom-pom", "inlay", True)],
    "bulb": [("cap", "Screw cap", "inlay", True), ("threads", "Cap lines", "raised", True), ("shine", "Shine", "raised", False)],
    "snowglobe": [("base", "Base", "inlay", True), ("snow", "Snowy ground", "inlay", True), ("scene", "Tree inside", "inlay", True),
                  ("topstar", "Star on the tree", "raised", True), ("plate", "Name plate", "raised", True)],
    "candycane": [("stripes", "Stripes", "inlay", True)],
    "mitten": [("cuff", "Cuff", "inlay", True), ("zigzag", "Zig-zag on the cuff", "raised", False), ("heart", "Little heart", "raised", False)],
    "snowman": [("hatband", "Hat band", "inlay", True), ("hat", "Top hat", "inlay", True), ("scarf", "Scarf", "inlay", True),
                ("eyes", "Eyes", "raised", True), ("nose", "Carrot nose", "raised", True), ("buttons", "Buttons", "raised", False)],
    "gnome": [("nose", "Nose", "inlay", True), ("pompom", "Pom-pom", "inlay", True), ("hat", "Hat", "inlay", True),
              ("beard", "Beard", "inlay", True), ("boots", "Boots", "inlay", True)],
    "ball3d": [("cap", "Cap", "raised", True)],
}
BODY = {"tree": "#1f6f43", "star": "#f5c542", "snowflake": "#e8f1fb", "stocking": "#c0262d", "gingerbread": "#b8692e",
        "gift": "#1f6f43", "snowglobe": "#cfe3f5", "candycane": "#f8f4e8", "snowman": "#f8f4e8", "gnome": "#1f6f43"}
COLOURS = {"ornament": "#c0262d", "rim": "#f8f4e8", "text": "#f8f4e8", "cap": "#d4af37", "bands": "#f8f4e8",
           "inner": "#c0262d", "trunk": "#6b3e1f", "topper": "#f5c542", "bauble 1": "#c0262d", "bauble 2": "#f5c542",
           "bauble 3": "#1d4ed8", "garland": "#f8f4e8", "clapper": "#d4af37", "band": "#1f6f43", "cuff": "#f8f4e8",
           "heel": "#f8f4e8", "stripes": "#f8f4e8", "ring": "#f5c542", "centre": "#1d4ed8", "tips": "#1d4ed8",
           "sprinkle 1": "#f8f4e8", "sprinkle 2": "#f5c542", "sprinkle 3": "#1f6f43", "zigzag": "#f8f4e8", "dotrows": "#f5c542",
           "icing": "#f8f4e8", "hat": "#c0262d", "brim": "#f8f4e8", "pompom": "#f8f4e8", "eyes": "#1a1a1a", "cheeks": "#e8677a",
           "smile": "#1a1a1a", "buttons": "#c0262d", "ribbon": "#c0262d", "bow": "#c0262d", "trim": "#f8f4e8", "threads": "#7a5c14",
           "shine": "#f8f4e8", "base": "#c0262d", "snow": "#f8f4e8", "scene": "#1f6f43", "topstar": "#f5c542", "plate": "#f8f4e8",
           "scarf": "#c0262d", "hatband": "#c0262d", "nose": "#e8782a", "beard": "#f8f4e8", "boots": "#5a3a22",
           "border": "#1a1a1a", "outlines": "#1a1a1a", "fins": "", "loop": ""}
# Colours that differ by shape.
SHAPE_COLOURS = {"snowman": {"hat": "#1a1a1a", "buttons": "#1a1a1a"}, "gnome": {"nose": "#e8b894"},
                 "tree": {"icing": "#c0262d"}, "mitten": {"zigzag": "#c0262d", "heart": "#c0262d"},
                 "candycane": {"stripes": "#c0262d"}}
# Where the words sit on a light part of the shape, and the colour they take there.
TEXT_ON = {"stocking": ("cuff", "#c0262d"), "santahat": ("trim", "#c0262d"), "snowglobe": ("base", "#f8f4e8"),
           "snowflake": ("centre", "#f8f4e8")}
LABELS = {"ornament": "Ornament", "rim": "Rim", "cap": "Cap", "bands": "Bands", "inner": "Inner outline", "trunk": "Trunk",
          "topper": "Star on top", "garland": "Garland", "clapper": "Clapper", "band": "Band", "cuff": "Cuff",
          "heel": "Heel and toe", "stripes": "Stripes", "ring": "Dotted ring", "centre": "Centre", "tips": "Tips",
          "zigzag": "Zig-zag", "dotrows": "Rows of dots", "icing": "Icing", "hat": "Hat", "brim": "Hat trim", "pompom": "Pom-pom",
          "eyes": "Eyes", "cheeks": "Cheeks", "smile": "Smile", "buttons": "Buttons", "ribbon": "Ribbon", "bow": "Bow",
          "trim": "Fluffy trim", "threads": "Cap lines", "shine": "Shine", "base": "Base", "snow": "Snowy ground",
          "scene": "Tree inside", "topstar": "Star on the tree", "plate": "Name plate", "scarf": "Scarf", "hatband": "Hat band",
          "nose": "Nose", "beard": "Beard", "boots": "Boots", "heart": "Heart", "border": "Outline", "outlines": "Lines between colours",
          "fins": "Fins", "loop": "Loop"}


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
    decos: dict = field(default_factory=dict)     # decoration key -> on/off (missing: its default)
    sprinkles: str = "none"             # none | dots | stars | snowflakes
    sprinkle_count: int = 24
    colors: dict = field(default_factory=dict)    # part -> "#rrggbb" ("ornament", "rim", "line 1", "cap", "bauble 2", ...)
    slots: int = 9                      # filaments the printer can hold
    flake: str = "classic"              # snowflake style: classic | lacy | petal
    border: float = 0.0                 # a dark outline round the whole ornament, mm wide (0 = none)
    outlines: bool = False              # thin lines between the colours, like a sticker
    outline_width: float = 0.8
    fins: str = "ribs"                  # 3D ball: smooth | ribs | twist | lattice | wave
    fin_count: int = 16
    fin_height: float = 4.0
    fin_width: float = 1.2
    twist: float = 90.0                 # degrees the fins turn from bottom to top
    fin_cover: str = "full"             # full | top (fins on the top half only)
    color: str = ""                     # older requests: the body colour
    accent: str = ""                    # older requests: the rim and text colour
    printer: str = "bambu-h3c"
    material: str = "PLA"


LIMITS = {"size": (30, 250), "base": (0.8, 8), "raised": (0, 5), "line_spacing": (0.5, 3), "letter_spacing": (-0.2, 1),
          "text_size": (20, 100), "text_y": (-100, 100), "rim_width": (0.8, 6), "hole": (2, 10), "seed": (0, 10**9),
          "branches": (1, 5), "stroke": (1.0, 8), "center": (0, 70), "bridge": (0.6, 5), "sprinkle_count": (1, 80), "slots": (1, 16),
          "border": (0, 6), "outline_width": (0.4, 3), "fin_count": (0, 72), "fin_height": (0.4, 15), "fin_width": (0.6, 4),
          "twist": (-360, 360)}
CHOICES = {"shape": tuple(SHAPES), "align": ("left", "center", "right", "justify"), "text_style": ("raised", "cut", "none"),
           "hang": ("tab", "hole", "none"), "font": tuple(S.FONTS) + ("upload",), "sprinkles": ("none", "dots", "stars", "snowflakes", "dashes"),
           "flake": ("classic", "lacy", "petal"), "fins": ("smooth", "ribs", "twist", "lattice", "wave"), "fin_cover": ("full", "top")}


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
        if k == "decos":
            if not isinstance(v, dict):
                raise ValueError("decos: an object of decoration: true or false")
            o.decos = {str(a): bool(b) for a, b in list(v.items())[:30]}
            continue
        if k == "colors":
            if not isinstance(v, dict):
                raise ValueError("colors: an object of part: \"#rrggbb\"")
            for a, b in list(v.items())[:80]:
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(b)):
                    raise ValueError(f"colors: {a} needs a colour like #c0262d")
            o.colors = {str(a)[:40]: str(b).lower() for a, b in list(v.items())[:80]}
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
            if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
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


def _wave(yc, half, amp=0.012, freq=30, x0=-0.6, x1=0.6):
    xs = np.linspace(x0, x1, 120)
    top = [(x, yc + half + amp * math.sin(x * freq)) for x in xs]
    bot = [(x, yc - half + amp * math.sin(x * freq)) for x in xs[::-1]]
    return top + bot


def _star(cx, cy, r, inner=0.45, n=5):
    return [(cx + (r if k % 2 == 0 else r * inner) * math.cos(math.radians(90 + 180 / n * k)),
             cy + (r if k % 2 == 0 else r * inner) * math.sin(math.radians(90 + 180 / n * k))) for k in range(2 * n)]


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _capsule(p, q, r, n=24):
    """A stadium: the line p-q thickened to radius r with round ends."""
    (x0, y0), (x1, y1) = p, q
    a = math.atan2(y1 - y0, x1 - x0)
    pts = [(x1 + r * math.cos(t), y1 + r * math.sin(t)) for t in np.linspace(a - math.pi / 2, a + math.pi / 2, n)]
    pts += [(x0 + r * math.cos(t), y0 + r * math.sin(t)) for t in np.linspace(a + math.pi / 2, a + 3 * math.pi / 2, n)]
    return pts


def _ellipse(cx, cy, rx, ry, rot=0.0, n=72):
    c, s_ = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return [(cx + rx * math.cos(t) * c - ry * math.sin(t) * s_, cy + rx * math.cos(t) * s_ + ry * math.sin(t) * c)
            for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]


def _thick(pts, w):
    """A smooth path thickened to width w, as one polygon (its ends get rounded with the corners)."""
    P = np.asarray(pts, float)
    d = np.gradient(P, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    nrm = np.stack([-d[:, 1], d[:, 0]], axis=1) * w / 2
    return [tuple(x) for x in P + nrm] + [tuple(x) for x in (P - nrm)[::-1]]


def _squiggle(c, d, half, amp, waves=2.5, n=60):
    """A wavy icing line across a limb: centred on c, running along the unit vector d's normal."""
    dx, dy = d
    nx, ny = -dy, dx
    out = []
    for t in np.linspace(-half, half, n):
        a = amp * math.sin(t / half * math.pi * waves)
        out.append((c[0] + nx * t + dx * a, c[1] + ny * t + dy * a))
    return out


def _zig(y, amp, step, x0=-0.6, x1=0.6):
    xs = np.arange(x0, x1 + step, step)
    return [(x, y + (amp if i % 2 else -amp)) for i, x in enumerate(xs)]


def _arc(cx, cy, r, a0, a1, n=30):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in np.linspace(a0, a1, n)]


def _heart(cx, cy, s):
    t = np.linspace(0, 2 * math.pi, 80, endpoint=False)
    x = 16 * np.sin(t) ** 3
    y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
    return list(zip(cx + x / 33 * s * 2, cy + (y + 2) / 33 * s * 2))


def _mirror(pts):
    return [(-x, y) for x, y in pts]


# The newer shapes: their polygons, text box, corner rounding and decorations in one place.
def _gingerbread():
    arm = _capsule((0.1, 0.06), (0.42, 0.13), 0.1)
    leg = _capsule((0.08, -0.2), (0.24, -0.52), 0.11)
    hat = [(-0.2, 0.4), (0.2, 0.4), (0.3, 0.5), (0.36, 0.58), (0.28, 0.63), (0.1, 0.64), (-0.08, 0.6), (-0.17, 0.5)]
    brim = _capsule((-0.19, 0.41), (0.19, 0.41), 0.06)
    pom = _circle(0.37, 0.57, 0.07, 60)
    polys = [_circle(0, 0.3, 0.2), _capsule((0, 0.12), (0, -0.18), 0.21), arm, _mirror(arm), leg, _mirror(leg), hat, brim, pom]
    da = np.array([0.32, 0.07]) / np.hypot(0.32, 0.07)
    dl = np.array([0.16, -0.32]) / np.hypot(0.16, -0.32)
    icing = []
    for sx in (1, -1):
        icing.append(_squiggle((sx * 0.34, 0.1125), (sx * da[0], da[1]), 0.085, 0.022))
        icing.append(_squiggle((sx * 0.2, -0.44), (sx * dl[0], dl[1]), 0.095, 0.022))
    deco = {"hat": {"polys": [hat]}, "brim": {"polys": [brim]}, "pompom": {"polys": [pom]},
            "eyes": {"dots": [(-0.07, 0.31, 0.028), (0.07, 0.31, 0.028)]},
            "cheeks": {"dots": [(-0.125, 0.255, 0.026), (0.125, 0.255, 0.026)]},
            "smile": {"lines": [_arc(0, 0.29, 0.065, 215, 325)], "width": 0.016},
            "icing": {"lines": icing, "width": 0.024},
            "buttons": {"dots": [(0, 0.08, 0.026), (0, -0.04, 0.026), (0, -0.16, 0.026)]}}
    return polys, (0, -0.06, 0.36, 0.24), 1.0, deco


def _gift():
    box, lid = _rect(-0.42, -0.5, 0.42, 0.2), _rect(-0.48, 0.18, 0.48, 0.34)
    loops = [_ellipse(-0.15, 0.44, 0.15, 0.085, 20), _ellipse(0.15, 0.44, 0.15, 0.085, -20), _circle(0, 0.4, 0.06, 40)]
    deco = {"ribbon": {"polys": [_rect(-0.07, -0.5, 0.07, 0.34)]}, "bow": {"polys": loops}}
    return [box, lid] + loops, (0, -0.15, 0.76, 0.5), 1.5, deco


def _santahat():
    hat = [(-0.42, -0.22), (-0.33, 0.12), (-0.15, 0.34), (0.08, 0.42), (0.3, 0.36), (0.45, 0.18), (0.52, 0.06),
           (0.4, 0.1), (0.3, 0.18), (0.32, -0.22)]
    trim = _capsule((-0.42, -0.3), (0.42, -0.3), 0.13)
    pom = _circle(0.52, 0.04, 0.12, 60)
    return [hat, trim, pom], (0, -0.3, 0.8, 0.19), 2.0, {"trim": {"polys": [trim]}, "pompom": {"polys": [pom]}}


def _bulb():
    pts = [(0.4 * math.cos(t), -0.05 + 0.47 * math.sin(t)) for t in np.linspace(math.pi, 2 * math.pi, 60)]
    pts += [(0.2 + 0.2 * math.cos((y + 0.05) / 0.47 * math.pi / 2), y) for y in np.linspace(-0.05, 0.42, 30)]
    pts += [(-x, y) for x, y in reversed(pts[60:])]
    cap = [(-0.21, 0.38), (0.21, 0.38), (0.21, 0.62), (0.16, 0.68), (-0.16, 0.68), (-0.21, 0.62)]
    deco = {"cap": {"polys": [cap]},
            "threads": {"lines": [[(-0.22, y), (0.22, y)] for y in (0.46, 0.53, 0.6)], "width": 0.018},
            "shine": {"lines": [_arc(0, -0.05, 0.3, 150, 200)], "width": 0.04}}
    return [pts, cap], (0, -0.06, 0.64, 0.42), 1.0, deco


def _snowglobe():
    globe = _circle(0, 0.1, 0.44)
    base = [(-0.46, -0.62), (0.46, -0.62), (0.46, -0.56), (0.39, -0.5), (0.39, -0.3), (0.33, -0.25), (-0.33, -0.25),
            (-0.39, -0.3), (-0.39, -0.5), (-0.46, -0.56)]
    xs = np.linspace(-0.5, 0.5, 60)
    snow = [(x, -0.17 + 0.03 * math.sin(x * 9)) for x in xs] + [(0.5, -0.4), (-0.5, -0.4)]
    tree = [[(0, 0.38), (0.13, 0.2), (-0.13, 0.2)], [(0, 0.28), (0.19, 0.03), (-0.19, 0.03)], [(0, 0.14), (0.24, -0.15), (-0.24, -0.15)]]
    plate = [(-0.3, -0.35), (0.3, -0.35), (0.3, -0.52), (-0.3, -0.52), (-0.3, -0.35)]
    deco = {"base": {"polys": [base]}, "snow": {"polys": [snow]}, "scene": {"polys": tree},
            "topstar": {"polys": [_star(0, 0.41, 0.055)]}, "plate": {"lines": [plate], "width": 0.016}}
    return [globe, base], (0, -0.435, 0.52, 0.13), 1.0, deco


def _candycane():
    path = [(0.12, -0.62 + t) for t in np.linspace(0, 0.84, 30)]
    path += _arc(-0.06, 0.22, 0.18, 0, 180, 40)[1:]
    path += [(-0.24, 0.22 - t) for t in np.linspace(0.02, 0.16, 6)]
    stripes = [[(-0.7, -0.7 + c), (0.7, 0.7 + c), (0.7, 0.76 + c), (-0.7, -0.64 + c)] for c in np.arange(-1.5, 1.5, 0.14)]
    return [_thick(path, 0.17)], None, 3.0, {"stripes": {"polys": stripes}}


def _mitten():
    hand = [(-0.27, -0.3), (-0.3, 0.2)] + _arc(0, 0.2, 0.3, 180, 0, 40) + [(0.3, -0.3)]
    thumb = _ellipse(0.33, -0.05, 0.1, 0.19, -25)
    cuff = [(-0.33, -0.58), (0.33, -0.58), (0.35, -0.28), (-0.35, -0.28)]
    deco = {"cuff": {"polys": [cuff]}, "zigzag": {"lines": [_zig(-0.43, 0.045, 0.07, -0.33, 0.33)], "width": 0.022},
            "heart": {"polys": [_heart(0, 0.33, 0.075)]}}
    return [hand, thumb, cuff], (0, -0.03, 0.48, 0.3), 2.0, deco


def _snowman():
    body, head = _circle(0, -0.25, 0.33), _circle(0, 0.2, 0.22)
    brim, top = _rect(-0.26, 0.36, 0.26, 0.42), _rect(-0.16, 0.41, 0.16, 0.66)
    deco = {"hatband": {"polys": [_rect(-0.16, 0.42, 0.16, 0.49)]}, "hat": {"polys": [brim, top]},
            "scarf": {"polys": [_rect(-0.32, -0.0, 0.32, 0.07), _rect(0.07, -0.2, 0.17, 0.03)]},
            "eyes": {"dots": [(-0.07, 0.25, 0.026), (0.07, 0.25, 0.026)]},
            "nose": {"polys": [[(0, 0.215), (0, 0.175), (0.15, 0.19)]]},
            "buttons": {"dots": [(0, -0.13, 0.03), (0, -0.26, 0.03), (0, -0.39, 0.03)]}}
    return [body, head, brim, top], (0, -0.28, 0.46, 0.28), 1.0, deco


def _gnome():
    hat = [(-0.42, 0.02), (0.42, 0.02), (0.22, 0.34), (0.08, 0.58), (0.0, 0.68), (-0.12, 0.5), (-0.26, 0.28)]
    beard = [(-0.32, 0.04), (0.32, 0.04), (0.3, -0.12), (0.2, -0.3), (0.08, -0.44), (0, -0.5), (-0.08, -0.44), (-0.2, -0.3), (-0.3, -0.12)]
    body = [(-0.4, 0.02), (0.4, 0.02), (0.42, -0.3), (0.36, -0.46), (-0.36, -0.46), (-0.42, -0.3)]
    nose, pom = _circle(0, 0.0, 0.1, 50), _circle(0.0, 0.7, 0.07, 40)
    boots = [_circle(-0.2, -0.5, 0.12, 50), _circle(0.2, -0.5, 0.12, 50)]
    deco = {"nose": {"polys": [nose]}, "pompom": {"polys": [pom]}, "hat": {"polys": [hat]}, "beard": {"polys": [beard]},
            "boots": {"polys": boots}}
    return [hat, beard, body, nose, pom] + boots, (0, 0.2, 0.5, 0.17), 2.0, deco


NEW_SHAPES = {"gingerbread": _gingerbread, "gift": _gift, "santahat": _santahat, "bulb": _bulb, "snowglobe": _snowglobe,
              "candycane": _candycane, "mitten": _mitten, "snowman": _snowman, "gnome": _gnome}


def _decor(name: str) -> dict:
    """Each decoration's geometry in the shape's units: {"polys": [...]} areas, {"lines": [...]}
    strokes (width as a share of the size), {"dots": [(x, y, r), ...]} or {"outline": scale}."""
    if name == "ball":
        return {"cap": {"polys": [[(-0.13, 0.44), (0.13, 0.44), (0.13, 0.565), (-0.13, 0.565)]]},
                "bands": {"polys": [_wave(0.36, 0.022), _wave(-0.36, 0.022)]},
                "zigzag": {"lines": [_zig(0.0, 0.05, 0.1)], "width": 0.024},
                "dotrows": {"dots": [(x, y, 0.022) for y in (0.27, -0.27) for x in np.arange(-0.52, 0.53, 0.08)]}}
    if name == "star":
        return {"inner": {"outline": 0.62}}
    if name == "heart":
        return {"inner": {"outline": 0.78}}
    if name == "tree":
        b = [(0.17, 0.33), (-0.17, 0.33), (0.29, 0.07), (-0.29, 0.07), (0.41, -0.31), (-0.41, -0.31),
             (0.0, 0.47), (-0.1, 0.17), (0.12, 0.2), (0.02, 0.0), (-0.2, -0.05), (0.21, -0.06)]
        return {"trunk": {"polys": [[(-0.08, -0.36), (0.08, -0.36), (0.08, -0.52), (-0.08, -0.52)]]},
                "topper": {"polys": [_star(0, 0.66, 0.11)]},
                "baubles": {"dots": [(x, y, 0.034) for x, y in b]},
                "garland": {"lines": [[(-0.21, 0.36), (0.2, 0.29)], [(-0.33, 0.12), (0.33, 0.03)], [(-0.45, -0.17), (0.44, -0.27)]], "width": 0.018},
                "icing": {"lines": [[(x, y0 + 0.09 * (x / 0.5) ** 2 - 0.09) for x in np.linspace(-0.6, 0.6, 50)] for y0 in (0.46, 0.28, 0.1, -0.08, -0.26)],
                          "width": 0.03}}
    if name == "bell":
        return {"clapper": {"polys": [_circle(0, -0.45, 0.08, 60)]}, "band": {"polys": [[(-0.6, -0.3), (0.6, -0.3), (0.6, -0.355), (-0.6, -0.355)]]}}
    if name == "stocking":
        stripes = []
        for k in range(-3, 5):
            y = 0.25 - k * 0.1
            stripes.append([(-0.4, y), (0.4, y - 0.2), (0.4, y - 0.245), (-0.4, y - 0.045)])
        return {"cuff": {"polys": [[(-0.28, 0.32), (0.19, 0.32), (0.19, 0.5), (-0.28, 0.5)]]},
                "heel": {"polys": [_circle(-0.17, -0.39, 0.13, 60), _circle(0.48, -0.33, 0.14, 60)]},
                "stripes": {"polys": stripes}}
    if name == "circle":
        return {"ring": {"dots": [(0.41 * math.cos(a), 0.41 * math.sin(a), 0.018) for a in np.linspace(0, 2 * math.pi, 28, endpoint=False)]}}
    if name in NEW_SHAPES:
        return NEW_SHAPES[name]()[3]
    return {}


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
    if name in NEW_SHAPES:
        return NEW_SHAPES[name]()[:3]
    raise ValueError(f"shape: one of {', '.join(SHAPES)}")


def _shape_box(name: str):
    return _shape(name)[1]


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
    style = o.flake

    def loop(x, y, r):                                     # an open ring, the lacy look
        d.ellipse((x - r, y - r, x + r, y + r), outline=255, width=w)

    def hollow(q):                                         # a polygon drawn as its outline
        for i in range(len(q)):
            line(q[i], q[(i + 1) % len(q)])
    ring_r = rng.uniform(0.32, 0.5)
    twig = o.branches >= 4

    for k in range(6):
        a = math.radians(90 + 60 * k)
        ux, uy = math.cos(a), -math.sin(a)                  # image y runs down
        vx, vy = -uy, ux
        P = lambda s, t=0.0: (cx + R * (s * ux + t * vx), cy + R * (s * uy + t * vy))
        if style == "petal":                               # each arm a long hollow petal round a spine
            hollow([P(0.12), P(0.42, 0.13), P(0.9), P(0.42, -0.13)])
            line(P(0.12), P(0.78))
            line(P(0.9), P(1.0))
            for side in (-1, 1):
                line(P(0.62, side * 0.05), P(0.78, side * 0.2))
            loop(*P(1.0), max(w, R * 0.05))
            continue
        line(P(0), P(1))
        for t, L, an in zip(ts, lens, angs):
            for side in (-1, 1):
                e = (t + L * math.cos(an), side * L * math.sin(an))
                line(P(t), P(*e))
                if twig:
                    m = (t + 0.55 * L * math.cos(an), side * 0.55 * L * math.sin(an))
                    line(P(*m), P(m[0] + 0.1, m[1] + side * 0.02))
        if style == "lacy":                                # open loops on the branch ends and the tip
            for t, L, an in zip(ts, lens, angs):
                for side in (-1, 1):
                    loop(*P(t + L * math.cos(an), side * L * math.sin(an)), max(w * 1.6, R * 0.05))
            hollow([P(0.82), P(0.93, 0.07), P(1.04), P(0.93, -0.07)])
        elif tip == "fork":
            for side in (-1, 1):
                line(P(0.9), P(1.0, side * 0.08))
        elif tip == "diamond":
            q = [P(0.86), P(0.95, 0.06), P(1.04), P(0.95, -0.06)]
            d.polygon(q, fill=255)
        if ring:
            b = math.radians(90 + 60 * (k + 1))
            q = (cx + R * ring_r * math.cos(b), cy - R * ring_r * math.sin(b))
            line(P(ring_r), q)
    if style == "lacy":                                    # a ring of little loops round the middle
        for k in range(12):
            a = math.radians(15 + 30 * k)
            loop(cx + R * 0.28 * math.cos(a), cy - R * 0.28 * math.sin(a), max(w * 1.5, R * 0.05))
    if style == "petal":
        d.ellipse((cx - R * 0.2, cy - R * 0.2, cx + R * 0.2, cy + R * 0.2), outline=255, width=w)
    if o.center > 0:
        rc = R * o.center / 100
        d.polygon([(cx + rc * math.cos(math.radians(30 + 60 * k)), cy - rc * math.sin(math.radians(30 + 60 * k))) for k in range(6)], fill=255)


# ---------------------------------------------------------------- making it

def decos_for(o: Ornament) -> dict:
    """Which of the shape's decorations are on."""
    return {k: o.decos.get(k, on) for k, _, _, on in DECOS.get(o.shape, [])}


def _light(hexc: str) -> bool:
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b > 0.72


def colour_of(o: Ornament, part: str) -> str:
    c = o.colors.get(part)
    if c:
        return c
    if part == "ornament":
        return o.color or BODY.get(o.shape, COLOURS["ornament"])
    if part.startswith("line "):
        if o.colors.get("text") or o.accent:
            return o.colors.get("text") or o.accent
        on_ = TEXT_ON.get(o.shape)
        if on_ and decos_for(o).get(on_[0]):              # the name sits on a light part
            return on_[1]
        return "#c0262d" if _light(colour_of(o, "ornament")) else COLOURS["text"]
    if part == "rim":
        if o.accent:
            return o.accent
        return "#c0262d" if _light(colour_of(o, "ornament")) else COLOURS["rim"]
    if part == "inner" and o.shape == "heart":
        return "#f8f4e8"
    if part == "fins":
        return colour_of(o, "ornament")
    if part == "loop":
        return colour_of(o, "cap")
    c = SHAPE_COLOURS.get(o.shape, {}).get(part) or COLOURS.get(part)
    return c or "#f8f4e8"


def default_colour(o: Ornament, part: str) -> str:
    """The colour a part has with nothing chosen."""
    from dataclasses import replace
    return colour_of(replace(o, colors={}, color="", accent=""), part)


def make(o: Ornament, font_data: bytes | None = None, files: bool = False) -> dict:
    """The ornament: one STL per colour (for the 3D view), a picture, the parts and their colours,
    the filaments it needs and warnings. With *files*, also the downloads: one joined STL, the 3MF
    with a part per filament, and a ZIP of one STL per filament."""
    from PIL import Image, ImageDraw
    from scipy import ndimage

    from . import plate as platemod
    if o.shape == "ball3d":
        from .ornament3d import make as make3d
        return make3d(o, files)
    warnings: list[str] = []
    on = decos_for(o)
    px = max(0.05, o.size * 1.5 / 2000)                    # mm per pixel
    pad = round((o.hole + 9 + o.border) / px)
    inlay: dict[str, np.ndarray] = {}                         # part -> mask through the body
    raised_deco: dict[str, np.ndarray] = {}                   # part -> raised mask
    outlines: dict[str, float] = {}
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
        yy, xx = np.ogrid[:H, :W]
        rr = np.hypot(xx - cx, yy - cy)
        if on.get("centre") and o.center > 0:
            hexm = Image.new("L", (W, H), 0)
            ImageDraw.Draw(hexm).polygon([(cx + rc * math.cos(math.radians(30 + 60 * k)), cy - rc * math.sin(math.radians(30 + 60 * k))) for k in range(6)], fill=255)
            inlay["centre"] = np.asarray(hexm) > 127
        if on.get("tips"):
            inlay["tips"] = shape & (rr > 0.84 * R)
        to_px = None
    else:
        polys, _, corner = _shape(o.shape)
        deco = _decor(o.shape)
        if o.shape == "tree" and on.get("topper"):
            polys = polys + deco["topper"]["polys"]
        allp = np.vstack([np.asarray(p) for p in polys])
        x0, y0 = allp.min(axis=0)
        x1, y1 = allp.max(axis=0)
        k = o.size / max(x1 - x0, y1 - y0) / px              # pixels per unit: size is the longer side
        W, H = round((x1 - x0) * k) + 2 * pad, round((y1 - y0) * k) + 2 * pad
        to_px = lambda x, y: ((x - x0) * k + pad, (y1 - y) * k + pad)

        def raster(ps):
            im = Image.new("L", (W, H), 0)
            dd = ImageDraw.Draw(im)
            for p in ps:
                dd.polygon([to_px(x, y) for x, y in p], fill=255)
            return np.asarray(im) > 127
        shape = raster(polys)
        tb = _shape_box(o.shape)
        if tb is None:
            tbox = None
        else:
            bx, by, bw, bh = tb
            bcx, bcy = to_px(bx, by)
            tbox = (bcx, bcy, bw * k, bh * k)
        for key, g in deco.items():
            if not on.get(key):
                continue
            kind = next(kd for kk, _, kd, _ in DECOS[o.shape] if kk == key)
            if "polys" in g:
                m = raster(g["polys"])
            elif "dots" in g:
                im = Image.new("L", (W, H), 0)
                dd = ImageDraw.Draw(im)
                for x, y, r in g["dots"]:
                    (u, v), rp = to_px(x, y), max(r * k, 1.0 / px)
                    dd.ellipse((u - rp, v - rp, u + rp, v + rp), fill=255)
                m = np.asarray(im) > 127
                if key == "baubles":                         # three colours, in turn
                    lab, n = ndimage.label(m)
                    for c in range(3):
                        raised_deco[f"bauble {c + 1}"] = np.isin(lab, np.arange(1 + c, n + 1, 3))
                    continue
            elif "lines" in g:
                im = Image.new("L", (W, H), 0)
                dd = ImageDraw.Draw(im)
                wpx = max(2, round(max(g["width"] * k, 1.4 / px)))
                for line_ in g["lines"]:
                    q = [to_px(*pt) for pt in line_]
                    dd.line(q, fill=255, width=wpx, joint="curve")
                    for u, v in (q[0], q[-1]):
                        dd.ellipse((u - wpx / 2, v - wpx / 2, u + wpx / 2, v + wpx / 2), fill=255)
                m = np.asarray(im) > 127
            elif "outline" in g:
                outlines[key] = g["outline"]
                continue
            (inlay if kind == "inlay" else raised_deco)[key] = m
    if corner > 0:                                           # round the points a little
        r = corner / px
        shape = ndimage.distance_transform_edt(~(ndimage.distance_transform_edt(shape) > r)) <= r
    for key, scale in outlines.items():                      # an inner outline: the shape shrunk, as a line
        cyx = np.array(ndimage.center_of_mass(shape))
        yy_, xx_ = np.mgrid[0:H, 0:W]
        sy = np.clip(np.round(cyx[0] + (yy_ - cyx[0]) / scale).astype(int), 0, H - 1)
        sx = np.clip(np.round(cyx[1] + (xx_ - cyx[1]) / scale).astype(int), 0, W - 1)
        small = shape[sy, sx]
        lw = max(1.6, o.size * 0.022) / px
        raised_deco[key] = small & (ndimage.distance_transform_edt(small) <= lw)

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
    ring = np.zeros_like(shape)
    if o.border > 0:                                         # the sticker outline, round the edge and the hole
        bw_ = o.border / px
        ring = (ndimage.distance_transform_edt(~shape) <= bw_) & ~shape
        if holes.any():
            ring |= shape & ~holes & (ndimage.distance_transform_edt(~holes) <= min(bw_, 1.2 / px))
        inlay = {"border": ring, **inlay}
    plate_area = (shape | ring) & ~holes
    inside_mm = ndimage.distance_transform_edt(plate_area & ~ring) * px
    inner = inside_mm > (o.rim_width + 0.6 if o.rim and o.shape != "snowflake" else 0.8)

    # Text, laid out by the stencil's layout and fitted into the shape's text box, a mask per line.
    ink = np.zeros_like(shape)
    line_ink: dict[str, np.ndarray] = {}
    letter = None
    if o.text_style != "none" and o.text.strip():
        if tbox is None:
            warnings.append("This snowflake has no centre plate for text; raise \"Centre plate\" to add one." if o.shape == "snowflake"
                            else f"A {SHAPES[o.shape].lower()} has no room for words, so the text is left off.")
        else:
            st = S.Stencil(text=o.text, font=o.font, align=o.align, line_spacing=o.line_spacing,
                           letter_spacing=o.letter_spacing, lines=o.lines)
            grey, cap_px, missing, singles = S._grey_text(st, font_data, per_line=True)
            if missing:
                warnings.append(f"This font has no {' '.join(missing[:12])}; pick another font or retype them.")
            a = np.asarray(grey) < 128
            ys, xs = np.nonzero(a)
            box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
            gw, gh = box[2] - box[0], box[3] - box[1]
            tcx, tcy, tw, th = tbox
            f = o.text_size / 100
            sc = min(tw * f / gw, th * f / gh)
            nw, nh = max(1, round(gw * sc)), max(1, round(gh * sc))
            left = int(round(tcx - nw / 2))
            topy = int(round(tcy - nh / 2 - o.text_y / px))
            ys0, xs0, ys1, xs1 = max(0, topy), max(0, left), min(H, topy + nh), min(W, left + nw)

            def place(im):
                g = np.asarray(im.crop(box).resize((nw, nh), Image.LANCZOS)) < 128
                out = np.zeros_like(shape)
                if ys1 > ys0 and xs1 > xs0:
                    out[ys0:ys1, xs0:xs1] = g[ys0 - topy: ys1 - topy, xs0 - left: xs1 - left]
                return out
            ink = place(grey)
            for n_, one in singles:
                line_ink[f"line {n_ + 1}"] = place(one)
            if cap_px:
                letter = round(cap_px * sc * px, 1)
                if letter < 4:
                    warnings.append(f"Capital letters come out {letter} mm tall; under about 4 mm they lose detail. Use fewer words or a bigger ornament.")
            if (ink & ~inner).sum() * px * px > 1.0:
                warnings.append("Some of the text runs off the ornament (or into the rim). Make the text smaller or move it.")
            ink &= inner
            for kk in line_ink:
                line_ink[kk] &= inner

    # Sprinkles: little dots, stars or snowflakes scattered where nothing else is.
    if o.sprinkles != "none" and o.shape != "snowflake":
        taken = ndimage.distance_transform_edt(~(ink | np.any(list(raised_deco.values()) or [np.zeros_like(shape)], axis=0))) * px
        free = inner & (taken > 2.0)
        for v in inlay.values():
            free &= ndimage.distance_transform_edt(~v) * px > 1.5
        rng = np.random.default_rng(int(o.seed) + 1)
        rs = max(1.4, o.size * 0.022)
        room = ndimage.distance_transform_edt(free) * px
        cand = np.argwhere(room > rs + 0.8)
        placed: list = []
        ims = [Image.new("L", (W, H), 0) for _ in range(3)]
        tries = 0
        while len(placed) < o.sprinkle_count and len(cand) and tries < o.sprinkle_count * 40:
            tries += 1
            yv, xv = cand[rng.integers(len(cand))]
            if any((yv - a_) ** 2 + (xv - b_) ** 2 < ((2 * rs + 2.5) / px) ** 2 for a_, b_ in placed):
                continue
            placed.append((yv, xv))
            dd = ImageDraw.Draw(ims[len(placed) % 3])
            r = rs / px
            if o.sprinkles == "dots":
                dd.ellipse((xv - r, yv - r, xv + r, yv + r), fill=255)
            elif o.sprinkles == "dashes":
                an = rng.uniform(0, math.pi)
                w_ = max(2, round(max(0.9, rs * 0.55) / px))
                dd.line([(xv - r * math.cos(an), yv - r * math.sin(an)), (xv + r * math.cos(an), yv + r * math.sin(an))], fill=255, width=w_)
            elif o.sprinkles == "stars":
                dd.polygon([(xv + (r if q % 2 == 0 else r * 0.45) * math.cos(math.radians(90 + 36 * q)),
                             yv - (r if q % 2 == 0 else r * 0.45) * math.sin(math.radians(90 + 36 * q))) for q in range(10)], fill=255)
            else:
                w_ = max(2, round(1.1 / px))
                for q in range(3):
                    an = math.radians(90 + 60 * q)
                    dd.line([(xv - r * math.cos(an), yv + r * math.sin(an)), (xv + r * math.cos(an), yv - r * math.sin(an))], fill=255, width=w_)
        for c in range(3):
            m = np.asarray(ims[c]) > 127
            if m.any():
                raised_deco[f"sprinkle {c + 1}"] = m

    # The body, and the inlays cut into it.
    base = plate_area.copy()
    if o.text_style == "cut" and ink.any():
        base &= ~ink
        ys_, xs_ = np.nonzero(base)
        k_ = int(np.argmin(xs_))
        base, _, tied, dropped, stranded = S._bridge(base, (int(ys_[k_]), int(xs_[k_])), S.Stencil(bridge=o.bridge, min_island=1.0), px)
        if stranded:
            warnings.append(f"{stranded} piece(s) of the letters couldn't be bridged and will fall out.")
    if o.shape == "snowflake" and o.stroke < 1.6:
        warnings.append(f"Snowflake lines {o.stroke} mm wide are fragile; 2 mm or more is sturdier.")

    taken = np.zeros_like(shape)
    parts: list[tuple[str, str, np.ndarray]] = []             # (part, layer, mask)
    for key, m in inlay.items():
        m = m & base & ~taken
        taken |= m
        parts.append((key, "inlay", m))
    parts.insert(0, ("ornament", "body", base & ~taken))
    # Raised parts: text first (it wins), then sprinkles, decorations, the rim.
    if o.raised > 0:
        order: list[tuple[str, np.ndarray]] = []
        if o.text_style == "raised":
            order += list(line_ink.items())
        if ring.any():
            order.append(("border", ring & base))
        if o.outlines:                                       # thin lines where colours meet, and round raised decorations
            lw = o.outline_width / px / 2
            lab = np.zeros(shape.shape, np.int16)
            for i, (k_, layer, m) in enumerate(parts, start=1):
                if k_ != "border":
                    lab[m] = i
            edge = np.zeros_like(shape)
            for i in np.unique(lab[lab > 0]):
                near = ndimage.distance_transform_edt(lab != i) <= lw
                edge |= near & (lab > 0) & (lab != i)
            for k_, m in raised_deco.items():
                if not k_.startswith("sprinkle"):
                    edge |= (ndimage.distance_transform_edt(~m) <= 2 * lw) & ~m
            edge &= ~ndimage.binary_dilation(ring, iterations=1) & inner
            order.append(("outlines", edge))
        order += [(k_, v) for k_, v in raised_deco.items() if k_.startswith("sprinkle")]
        order += [(k_, v) for k_, v in raised_deco.items() if not k_.startswith("sprinkle")]
        if o.rim and o.shape != "snowflake":
            order.append(("rim", plate_area & (inside_mm <= o.rim_width)))
        up = np.zeros_like(shape)
        for key, m in order:
            m = m & base & ~up
            up |= m
            parts.append((key, "raised", m))
    parts = [(k_, layer, m) for k_, layer, m in parts if m.sum() * px * px > 0.3 or k_ == "ornament"]

    # One body per colour, in the order colours first appear (the body's colour is filament 1).
    import manifold3d as mf
    colours: list[str] = []
    for k_, _, _ in parts:
        c = colour_of(o, k_)
        if c not in colours:
            colours.append(c)
    base_cs = S._trace(base, px)
    if base_cs.is_empty():
        raise ValueError("nothing was left of the ornament")
    bx0, by0, bx1, by1 = base_cs.bounds()
    shift = [-(bx0 + bx1) / 2, -(by0 + by1) / 2]
    bodies = []
    for c in colours:
        flat = np.zeros_like(shape)
        top = np.zeros_like(shape)
        names = []
        for k_, layer, m in parts:
            if colour_of(o, k_) != c:
                continue
            if k_ not in names:
                names.append(k_)
            (top if layer == "raised" else flat).__ior__(m)
        solid = None
        if flat.any():
            cs = S._trace(flat, px).translate(shift)
            if not cs.is_empty():
                solid = mf.Manifold.extrude(cs, o.base)
        if top.any():
            cs = S._trace(top, px).translate(shift)
            if not cs.is_empty():
                t_ = mf.Manifold.extrude(cs, o.raised).translate([0, 0, o.base])
                solid = t_ if solid is None else solid + t_
        if solid is not None and not solid.is_empty():
            bodies.append({"color": c, "parts": names, "solid": solid})
    density = platemod.DENSITY.get(o.material, 1.25)
    # The one-piece file: the whole body, and everything raised, as two layers (joining the colours
    # one by one can leave pinches where two meet at a single corner).
    whole = mf.Manifold.extrude(base_cs.translate(shift), o.base)
    up_all = np.zeros_like(shape)
    for _, layer, m in parts:
        if layer == "raised":
            up_all |= m
    if up_all.any():
        cs = S._trace(up_all, px).translate(shift)
        if not cs.is_empty():
            whole = whole + mf.Manifold.extrude(cs, o.raised).translate([0, 0, o.base])
    grams = round(whole.volume() / 1000 * density, 1)
    has_top = any(layer == "raised" for _, layer, _ in parts)
    size = [round(bx1 - bx0, 2), round(by1 - by0, 2), round(o.base + (o.raised if has_top else 0), 2)]
    bed = platemod.BEDS.get(o.printer)
    if bed and (size[0] > bed[0] or size[1] > bed[1]) and (size[1] > bed[0] or size[0] > bed[1]):
        warnings.append(f"At {size[0]:.0f} × {size[1]:.0f} mm it's bigger than the printer's bed.")
    if len(bodies) > o.slots:
        warnings.append(f"This uses {len(bodies)} colours, but the printer holds {o.slots}. Give some parts the same colour.")
    flat_cols = {colour_of(o, k_) for k_, layer, _ in parts if layer != "raised"}
    top_cols = {colour_of(o, k_) for k_, layer, _ in parts if layer == "raised"}
    swap = None
    if len(flat_cols) == 1 and len(top_cols) == 1 and flat_cols != top_cols:
        swap = {"mm": round(o.base, 2), "layer": int(round(o.base / 0.2)) + 1}
    label = lambda k_: LABELS.get(k_) or k_.capitalize()
    out = {
        "bodies": [{"filament": i + 1, "color": b_["color"], "parts": [label(n) for n in b_["parts"]],
                    "stl": base64.b64encode(_stl(b_["solid"])).decode()} for i, b_ in enumerate(bodies)],
        "parts": _part_list(o, parts, label),
        "decos": [{"key": k_, "label": lb, "kind": kd, "on": on.get(k_, False)} for k_, lb, kd, _ in DECOS.get(o.shape, [])],
        "preview": _preview(shape, holes, parts, o, colour_of),
        "size_mm": size, "grams": grams, "letter_mm": letter, "warnings": warnings, "filaments": len(bodies),
        "swap_mm": swap["mm"] if swap else None, "swap_layer": swap["layer"] if swap else None,
    }
    if files:
        out["files"] = {
            "stl": _stl(whole),
            "3mf": _threemf([(f"Filament {i + 1} {b_['color']} ({', '.join(label(n) for n in b_['parts'])})", b_["solid"]) for i, b_ in enumerate(bodies)]),
            "zip": _zip(bodies, label, o),
        }
    return out


def _part_list(o: Ornament, parts, label) -> list:
    out, seen = [], set()
    for k_, layer, _ in parts:
        if k_ in seen:
            continue
        seen.add(k_)
        out.append({"key": k_, "label": label(k_), "layer": layer, "color": colour_of(o, k_), "default": default_colour(o, k_)})
    return out


def _zip(bodies, label, o: Ornament) -> bytes:
    buf = io.BytesIO()
    lines = ["Christmas ornament, one STL per filament. They share one origin, so load them all at once",
             "and say yes to loading them as one object with several parts; then give each part its filament.", ""]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, b_ in enumerate(bodies):
            name = f"filament-{i + 1}-{b_['color'].lstrip('#')}.stl"
            z.writestr(name, _stl(b_["solid"]))
            lines.append(f"Filament {i + 1}: {b_['color']}  ({', '.join(label(n) for n in b_['parts'])})  -> {name}")
        z.writestr("README.txt", "\n".join(lines) + "\n")
    return buf.getvalue()


def _stl(m) -> bytes:
    import trimesh
    mm = m.to_mesh()
    t = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=False)
    return t.export(file_type="stl")


def _threemf(parts: list, name: str = "Ornament") -> bytes:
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
             f'<object id="1" type="model" name="{name}"><mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh></object>'
             '</resources><build><item objectid="1"/></build></model>')
    vols = "".join(
        f'<volume firstid="{a}" lastid="{b}"><metadata type="volume" key="name" value="{name}"/>'
        f'<metadata type="volume" key="volume_type" value="ModelPart"/><metadata type="volume" key="extruder" value="{k}"/></volume>'
        for k, (name, a, b) in enumerate(ranges, start=1))
    config = ('<?xml version="1.0" encoding="UTF-8"?>\n<config><object id="1" instances_count="1">'
              f'<metadata type="object" key="name" value="{name}"/>' + vols + '</object></config>')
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


def _preview(shape, holes, parts, o: Ornament, colour_of) -> str:
    """A flat PNG in the chosen colours, with a soft shadow beside the raised parts."""
    from PIL import Image
    from scipy import ndimage
    H, W = shape.shape
    rgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.uint8)
    img = np.zeros((H, W, 4), np.uint8)
    for k_, layer, m in parts:
        if layer != "raised":
            img[m] = (*rgb(colour_of(o, k_)), 255)
    up = np.zeros((H, W), bool)
    for k_, layer, m in parts:
        if layer == "raised":
            up |= m
    shade = (ndimage.shift(up.astype(float), (3, 3), order=0) > 0.5) & ~up & (img[..., 3] > 0)
    img[shade, :3] = (img[shade, :3] * 0.7).astype(np.uint8)
    for k_, layer, m in parts:
        if layer == "raised":
            img[m] = (*rgb(colour_of(o, k_)), 255)
    ys, xs = np.nonzero(img[..., 3])
    im = Image.fromarray(img[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1], "RGBA")
    im.thumbnail((700, 700), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()
