"""Flush hinged boxes, ammo-box style: a base and a lid whose hinge and latch sit inside the box's own
outline, nothing sticking out, plus removable bins to drop in.

- The hinge: along the back, knuckles on the lid interleave with pillars on the base. Each lid knuckle
  carries a ball on both sides; each pillar face it meets has a socket for it and, below that, a shallow
  groove the ball rides in. The lid goes on by sliding its knuckles up the grooves from under the base
  until the balls click into the sockets; then it turns on them. Pillars and knuckles are rounded about
  the hinge axis, which lies at the seam.
- The latch: a pocket in the front of both halves, across the seam, holds a separate tab flush with the
  front. The tab is the hinged case's latch (case.tab): it pivots on balls in sockets in the lid's pocket
  walls, and sprung arms carry catch balls that click into sockets in the base's pocket walls, set a
  little low so the latch pulls the lid down. A finger recess under it lets you flick it open.
- The seam: a bead along the top of the base's walls, into a groove in the lid's.
- Sizes: the standard ones match a popular modular ammo box's outside and inside (76 or 152 mm wide,
  165 long or 94 for the mini, base heights in 10 mm tiers, a 14 mm lid), so bins and inserts made for
  either fit the other. Any inside size works too. One hinge set and one latch per 76 mm of width.
- Bins: ammo trays with a cup per round, compartment trays, or open bins in mixed sizes on a grid.

Coordinates: X across the width (centred), Y from the front face (y = 0) back, Z up from the base's
underside. The lid is built closed, in place; files lay each part as it prints.
"""

from __future__ import annotations

import math

import numpy as np
from dataclasses import dataclass, field
from pathlib import Path

from build123d import Align, Box, Circle, Cylinder, Plane, Polygon, Pos, Rectangle, RectangleRounded, Rot, Sketch, Sphere, chamfer, extrude, mirror, Axis

from . import case as C

WALL = 3.0          # side walls
FLOOR = 3.0         # the base's floor and the lid's top
FRONT = 11.0        # the front, where the latch pocket is
BACK = 3.5          # the back wall, behind the cavity
HINGE_OUT = 9.5     # the hinge stands this far behind the back wall
AXIS_IN = 5.0       # the hinge axis is this far behind the back wall, at the seam
KNUCKLE_R = 4.5     # pillars and knuckles are rounded to this about the axis
LID_H = 14.0        # the lid, seam to top
CORNER = 6.0        # outside corner radius
MODULE = 76.0       # one hinge set and one latch per this much width
PLAY = 0.25         # between a bin and the cavity, each side
BALL = (3.5, 1.0)   # hinge balls: sphere radius, how far each stands out of its knuckle
GAP = 0.4           # between a knuckle and the pillars each side of it
TRACK = 0.25        # depth of the groove the balls slide up
POCKET_D = 6.6      # latch pocket depth (the tab is C.TAB_T thick)
BEAD = (1.0, 0.5)   # the seam bead's width and height; the lid's groove is a little bigger
GROOVE = (1.4, 0.7)

# Standard sizes: outside width and length (hinge included), and the base's height to the seam by tier.
SIZES = {"single": (76.0, 165.0), "double": (152.0, 165.0), "mini": (76.0, 94.0)}
TIERS = {1: 26.0, 2: 36.0, 3: 46.0, 4: 56.0}
# Ammo-can sizes: outside width, length (hinge to latch, the long way, as on the real cans) and the base's height
# to the seam; the lid adds LID_H. The half .30 cal can is 3.25 x 10.25 x 3.625 in without its lid.
CANS = {"half30": (82.55, 260.35, 92.08, "half .30 cal can"),
        "m19a1": (98.4, 276.2, 163.8, ".30 cal can (M19A1) size"),
        "m2a1": (152.4, 298.5, 167.0, ".50 cal can (M2A1) size")}
MAX_LAYERS = 6
STACK_GAP = 1.2      # stacked trays: from the heads of the rounds below to the tubes of the tray above
# Handle mount stubs: bolt clearance hole, hex nut across flats, nut thickness.
BOLTS = {"M4": (4.4, 7.0, 3.2), "M5": (5.4, 8.0, 4.0), "M6": (6.4, 10.0, 5.0)}
MOUNT_CLEAR = 0.4                   # the handle's lug space: clear of the hinge pillar beside it
FRAME_W = 2.4       # stacked trays: the spacer frame's wall, round the edge of the tray below, clear of its heads
# Bolt-on end handles: dowel size, how deep into the wall, rows apart, the handle's plate, finger room and grip bar.
DOWEL_D, DOWEL_IN, DOWEL_ROWS = 6.0, 7.0, 18.0
HANDLE_PLATE, HANDLE_GAP, HANDLE_BAR = 5.0, 22.0, 10.0

# Cartridges: (case rim diameter, overall length), mm. Typical figures; type your own for anything else.
# Cartridges: (name, case rim diameter, overall length, seat), mm. A round goes into its ring nose first and
# rests on the ring's narrow end: "seat" is how far from the tip that happens (the bullet's ogive for a
# straight-walled pistol round, the shoulder for a bottlenecked rifle round), or None where the rim is at
# the top and the round slides down until its nose meets the floor. Typical figures.
CALIBERS = {
    "22lr": (".22 LR", 7.0, 25.4, None), "380": (".380 ACP", 9.6, 25.0, 3.5), "9mm": ("9mm Luger", 10.0, 29.7, 4.0),
    "40sw": (".40 S&W", 10.8, 28.8, 3.5), "10mm": ("10mm Auto", 10.8, 32.0, 3.5), "45acp": (".45 ACP", 12.2, 32.4, 4.5),
    "38spl": (".38 Special", 11.2, 39.4, None), "357": (".357 Magnum", 11.2, 40.0, None), "556": ("5.56 / .223", 9.6, 57.4, 20.9),
    "300blk": (".300 Blackout", 9.6, 57.0, 29.5), "762x39": ("7.62x39", 11.4, 56.0, 25.5), "308": (".308 / 7.62x51", 12.0, 71.1, 31.0),
    "65cm": ("6.5 Creedmoor", 12.0, 72.4, 33.5), "3006": (".30-06", 12.0, 84.8, 35.3), "4570": (".45-70", 15.4, 64.8, None),
    "410": (".410 shells (2.5 in)", 12.7, 64.0, None), "12ga": ("12 gauge (2.75 in)", 22.0, 70.0, None),
}


@dataclass
class FlushBox:
    size: str = "single"                 # single | double | mini | custom
    tier: int = 1                        # base height for the standard sizes: 1 to 4
    inside: tuple = (70.0, 141.0, 23.0)  # cavity width, length, depth for a custom size
    bins: str = "none"                   # none | ammo | cells | open
    caliber: str = "9mm"                 # a CALIBERS key, or "custom" with case_d and case_len
    case_d: float = 0.0
    case_len: float = 0.0
    pattern: str = "square"              # ammo rings: square | staggered | auto (whichever of those holds more) | max (most rounds)
    cells: tuple = (2, 4)                # compartment tray: across, along
    scoop: bool = True                   # compartment and open bins: a rounded front inside
    layers: int = 1                      # trays stacked one above another in the same footprint; 0: as many as fit
    handles: str = "none"                # none, or "ends": a bolt-on handle on each end, on dowels
    mounts: str = "none"                 # handle mounts: none, or a bolt size (M4, M5, M6) for a long bolt across each end
    swap: bool = True                    # stacked ammo trays all the same, so any can go on any layer
    grips: str = "auto"                  # finger holes to lift ammo trays out: auto (when stacked), on, off
    open_grid: tuple = (2, 4)            # open bins: grid cells across, along
    open_bins: str = ""                  # bigger open bins, "cells across x along: how many"
    lid_text: str = ""
    lid_font: str = "poppins"
    lid_text_size: float = 0.0
    lid_text_style: str = "inlay"
    lid_text_depth: float = 0.6

    def room(self) -> float:
        """The inside depth the box offers before stacked trays have their say."""
        if self.size in SIZES:
            return TIERS.get(int(self.tier), 26.0) - FLOOR
        if self.size in CANS:
            return CANS[self.size][2] - FLOOR
        return float(self.inside[2])

    def n_layers(self) -> int:
        """Layers of trays: as asked, or for 0, as many ammo trays as fit the depth (at least one)."""
        n = int(self.layers)
        if not 0 <= n <= MAX_LAYERS:
            raise ValueError(f"layers: 1 to {MAX_LAYERS}, or 0 for as many as fit")
        if n:
            return n
        if self.bins != "ammo":
            return 1
        ln, seat = cartridge(self)[2:]
        fit = [k for k in range(1, MAX_LAYERS + 1) if stack_depth(ln, seat, k) <= self.room() + 1e-6]
        return max(fit) if fit else 1

    def dims(self) -> tuple[float, float, float]:
        """Outside width, outside length (hinge included) and the base's height to the seam."""
        n_l = self.n_layers()
        stacked = self.bins == "ammo" and n_l > 1
        need = stack_depth(*cartridge(self)[2:], n_l) if stacked else 0.0
        if self.size in CANS:
            W, L, Hb, label = CANS[self.size]
            if stacked and Hb - FLOOR < need - 1e-6:
                raise ValueError(f"{n_l} layers of these rounds need {math.ceil(need)} mm inside; the {label} has {Hb - FLOOR:.0f}: "
                                 "fewer layers, or as many as fit")
            return W, L, Hb
        if self.size in SIZES:
            if int(self.tier) not in TIERS:
                raise ValueError("tier: 1 to 4")
            W, L = SIZES[self.size]
            if not stacked:
                return W, L, TIERS[int(self.tier)]
            # Stacked trays set the height: the first tier (from the one asked for up) deep enough, or just deep enough.
            for t in sorted(TIERS):
                if t >= int(self.tier) and TIERS[t] - FLOOR >= need - 1e-6:
                    return W, L, TIERS[t]
            return W, L, float(math.ceil(need)) + FLOOR
        if self.size != "custom":
            raise ValueError(f"size: {', '.join(SIZES)}, {', '.join(CANS)} or custom")
        cw, cl, ch = (float(v) for v in self.inside)
        if not (20 <= cw <= 380 and 20 <= cl <= 380 and 8 <= ch <= 300):
            raise ValueError("inside: 20 to 380 mm wide and long, 8 to 300 mm deep")
        if stacked and ch < need - 1e-6:
            raise ValueError(f"{n_l} layers of these rounds need {math.ceil(need)} mm inside depth; this box has {ch:g}")
        return cw + 2 * WALL, cl + FRONT + BACK + HINGE_OUT, ch + FLOOR

    def check(self) -> None:
        self.dims()
        if self.grips not in ("auto", "on", "off"):
            raise ValueError("grips: auto, on or off")
        self.handles = "none"                      # handles are on hold: none of the designs so far is kept
        if self.mounts not in ("none", *BOLTS):
            raise ValueError(f"mounts: none, {', '.join(BOLTS)}")
        if self.bins not in ("none", "ammo", "cells", "open"):
            raise ValueError("bins: none, ammo, cells or open")
        if self.bins == "ammo":
            cartridge(self)
        if self.bins == "cells":
            a, b = (int(v) for v in self.cells)
            if not (1 <= a <= 12 and 1 <= b <= 20):
                raise ValueError("compartments: 1 to 12 across, 1 to 20 along")
        if self.bins == "open":
            a, b = (int(v) for v in self.open_grid)
            if not (1 <= a <= 12 and 1 <= b <= 20):
                raise ValueError("open bins: a grid 1 to 12 across and 1 to 20 along")
        if str(self.lid_text or "").strip():
            C.Case(size=(160, 100, 40), floor=FLOOR, lid_text=self.lid_text, lid_font=self.lid_font, lid_text_size=self.lid_text_size,
                   lid_text_style=self.lid_text_style, lid_text_depth=self.lid_text_depth).check()


def cartridge(b: FlushBox) -> tuple[str, float, float, float | None]:
    """(name, rim diameter, overall length, seat) for the box's rounds."""
    if b.caliber == "custom":
        d, ln = float(b.case_d), float(b.case_len)
        if not (4 <= d <= 30 and 10 <= ln <= 120):
            raise ValueError("a round: 4 to 30 mm across and 10 to 120 mm long")
        return f"rounds {d:g} mm across, {ln:g} mm long", d, ln, 4.0
    if b.caliber not in CALIBERS:
        raise ValueError(f"caliber: one of {', '.join(CALIBERS)}, or custom")
    return CALIBERS[b.caliber]


def groups(W: float) -> list[float]:
    """The centres of the hinge sets and latches across the width: one per MODULE."""
    n = max(1, round(W / MODULE))
    return [-W / 2 + W / n * (i + 0.5) for i in range(n)]


def _knuckle_set(W: float):
    """(pillar width, knuckle width) for a box this wide: narrower for narrow boxes."""
    if W / max(1, round(W / MODULE)) >= 60:
        return 10.0, 10.2
    return 7.0, 7.4


RING_WALL = 0.6      # the cups are thin rings...
RING_PLAY = 0.25     # ...this much bigger than the round
PLATE = 3.0          # the tray's plate, with a hole through it under each ring
END_WALL = 2.5       # the raised ends you lift the tray by
NECK = 0.75          # each ring leans in this much at the top, to grip the round
GRIP_W, GRIP_D, GRIP_EDGE = 20.0, 12.0, 3.0   # a finger hole at each end of an ammo tray, and the plate left beyond it
NUB = (1.1, 0.5)     # the click stop at each layer: a bump this radius standing this far out of the box's end walls
CENTER_AT = 100.0    # trays wider than this get a support wall down the middle
CENTER_W = 2.4       # its thickness


POST_R = (2.2, 1.8)  # the support posts' radius where posts fit between the rings: the first that fits


def _post_line(pts, od: float, il: float, grips: bool = False):
    """Support posts down the middle of a tray, in the gaps between its rings: [(x, y)] on the line nearest
    the centre where they fit no more than about 36 mm apart, [(x, y, radius)], or None if they don't.
    With finger holes at the ends, the posts stop short of them."""
    for r in POST_R:
        line = _post_line_r(pts, od, il, r, grips)
        if line:
            return line
    return None


def _post_line_r(pts, od: float, il: float, r: float, grips: bool = False):
    from scipy.spatial import cKDTree
    tree = cKDTree(np.array(pts))
    clear = od / 2 + r + 0.3
    edge = il / 2 - GRIP_EDGE - GRIP_D - 1.5 if grips else il / 2 - END_WALL
    y_lo, y_hi = -edge + r, edge - r
    ys = np.arange(y_lo, y_hi + 1e-9, 0.25)
    for k in range(0, int(od * 4) + 1):
        for x in ((0.0,) if k == 0 else (k * 0.25, -k * 0.25)):
            ok = tree.query(np.c_[np.full(len(ys), x), ys])[0] >= clear
            if not ok.any():
                continue
            centres, start = [], None
            for i, v in enumerate(ok):              # the middle of each run of free y
                if v and start is None:
                    start = i
                if (not v or i == len(ok) - 1) and start is not None:
                    end = i if v else i - 1
                    centres.append(float((ys[start] + ys[end]) / 2))
                    start = None
            kept = []
            for c in centres:
                if not kept or c - kept[-1] >= 18.0:
                    kept.append(c)
            edges = [-edge] + kept + [edge]
            if max(b_ - a_ for a_, b_ in zip(edges, edges[1:])) <= 36.0:
                return [(x, y, r) for y in kept]
    return None


def ammo_layout(iw: float, il: float, d: float, pattern: str = "square", center: bool = False, posts: bool = False,
                grips: bool = False, _keep=None, notch=None):
    """Ring centres for rounds `d` across in a tray iw x il, rows spread evenly between the sides and the
    raised ends. With `center` (a wide tray), the plate is held up down the middle: by posts in the gaps
    between the rings where they fit, or else by a wall, the rings laid out each side of it; whichever
    holds more rounds. With `grips`, no ring where a finger hole goes at each end. Returns (centres [(x, y)],
    bore, ring outside diameter, pattern used), and with `posts` the support too: a list of post centres,
    or "wall"."""
    keep = _keep if _keep is not None else (grip_rects(il) if grips else []) + notch_rects(iw, notch)
    if center:
        full = ammo_layout(iw, il, d, pattern, _keep=keep)
        line = _post_line(full[0], full[2], il, bool(keep))
        half = (iw - CENTER_W) / 2 + 3.0 - 0.8       # each half's room, its inner margin the gap beside the wall
        off = CENTER_W / 2 + 0.8 + (half - 6.0) / 2
        shift = lambda rs, dx: [(x0 + dx, x1 + dx, y0, y1) for x0, x1, y0, y1 in rs]  # noqa: E731
        try:
            lp, bore, od, pat = ammo_layout(half, il, d, pattern, _keep=shift(keep, off))
            rp = ammo_layout(half, il, d, pattern, _keep=shift(keep, -off))[0]
            split = ([(-off + x, y) for x, y in lp] + [(off + x, y) for x, y in rp], bore, od, pat)
        except ValueError:
            split = None
        if line is not None and (split is None or len(full[0]) >= len(split[0])):
            return (*full, line) if posts else full
        if split is None:
            raise ValueError(f"no room for a {d:g} mm round in a {iw:.0f} x {il:.0f} mm tray")
        return (*split, "wall") if posts else split
    if posts:
        return (*ammo_layout(iw, il, d, pattern, _keep=keep), None)
    bore = d + RING_PLAY
    od = bore + 2 * RING_WALL
    gap = 0.8
    room_x, room_y = iw - 2 * 3.0, il - 2 * (END_WALL + 1.0)
    if pattern == "max":
        pts = _pack_max(room_x, room_y, od, gap, keep)
        if not pts:
            raise ValueError(f"no room for a {d:g} mm round in a {iw:.0f} x {il:.0f} mm tray")
        return pts, bore, od, "packed for the most"
    best = None
    for pat in (("square", "staggered") if pattern == "auto" else (pattern,)):
        pts = []
        if pat == "square":
            nx = int((room_x - od) // (od + gap)) + 1
            ny = int((room_y - od) // (od + gap)) + 1
            if nx < 1 or ny < 1 or room_x < od or room_y < od:
                continue
            px = (room_x - od) / (nx - 1) if nx > 1 else 0
            py = (room_y - od) / (ny - 1) if ny > 1 else 0
            pts = [((i - (nx - 1) / 2) * px, (j - (ny - 1) / 2) * py) for j in range(ny) for i in range(nx)]
        else:
            pitch = od + gap
            dy = pitch * math.sqrt(3) / 2
            nx = int((room_x - od) // pitch) + 1
            ny = int((room_y - od) // dy) + 1
            if nx < 1 or ny < 1 or room_x < od or room_y < od:
                continue
            shift_fits = (nx - 1) * pitch + pitch / 2 + od <= room_x + 1e-6
            for j in range(ny):
                odd = j % 2 == 1
                n_row = nx if (not odd or shift_fits) else nx - 1
                x0 = -((n_row - 1) * pitch) / 2 + (pitch / 4 if (odd and shift_fits) else 0) - (pitch / 4 if (not odd and shift_fits) else 0)
                pts += [(x0 + i * pitch, (j - (ny - 1) / 2) * dy) for i in range(n_row)]
        if keep:
            pts = [p for p in pts if _clear_of(p, keep, od / 2 + 1.0)]
        if pts and (best is None or len(pts) > len(best[0])):
            best = (pts, pat)
    if best is None:
        raise ValueError(f"no room for a {d:g} mm round in a {iw:.0f} x {il:.0f} mm tray")
    return best[0], bore, od, best[1]


def _pack_max(room_x: float, room_y: float, od: float, gap: float, keep=()) -> list[tuple[float, float]]:
    """As many circles od across as fit in room_x x room_y, at least gap apart: square and staggered
    grids both ways round, and a hex grid set into a corner, each topped up by dropping more circles into
    whatever space is left (scanning it finely, nearest the corner first); the one that holds most wins."""
    import numpy as np
    from scipy.spatial import cKDTree
    D = od + gap
    x0, x1, y0, y1 = -room_x / 2 + od / 2, room_x / 2 - od / 2, -room_y / 2 + od / 2, room_y / 2 - od / 2
    if x1 < x0 - 1e-9 or y1 < y0 - 1e-9:
        return []
    step = max(0.2, od / 40)
    gx, gy = np.meshgrid(np.arange(x0, x1 + 1e-9, step), np.arange(y0, y1 + 1e-9, step))
    cand = np.column_stack([gx.ravel(), gy.ravel()])
    if keep:
        cand = cand[[_clear_of(c, keep, od / 2 + 1.0) for c in cand]]
        if not len(cand):
            return []
    tree = cKDTree(cand)

    def top_up(pts):
        free = np.ones(len(cand), bool)
        for p in pts:
            free[tree.query_ball_point(p, D - 1e-6)] = False
        out = list(pts)
        order = np.lexsort((cand[:, 0], cand[:, 1]))
        for i in order:
            if free[i]:
                out.append(tuple(cand[i]))
                free[tree.query_ball_point(cand[i], D - 1e-6)] = False
        return out

    def hexgrid(rows_along_x: bool, anchored: bool):
        a, b = (room_x, room_y) if rows_along_x else (room_y, room_x)
        dy = D * math.sqrt(3) / 2
        n_rows = int((b - od) // dy) + 1
        pts = []
        for j in range(n_rows):
            off = D / 2 if j % 2 else 0.0
            n = int((a - od - off) // D) + 1
            for i in range(n):
                u = -a / 2 + od / 2 + off + i * D
                v = -b / 2 + od / 2 + j * dy
                pts.append((u, v) if rows_along_x else (v, u))
        if not anchored and pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            pts = [(x - mx, y - my) for x, y in pts]
        return pts

    nx, ny = int((room_x - od) // D) + 1, int((room_y - od) // D) + 1
    square = [(-room_x / 2 + od / 2 + i * D, -room_y / 2 + od / 2 + j * D) for j in range(ny) for i in range(nx)]
    best = []
    for start in (square, hexgrid(True, True), hexgrid(False, True), []):
        if keep:
            start = [p for p in start if _clear_of(p, keep, od / 2 + 1.0)]
        got = top_up(start)
        if len(got) > len(best):
            best = got
    if not best:
        return []
    xs, ys = [p[0] for p in best], [p[1] for p in best]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    moved = [(x - mx, y - my) for x, y in best]
    if keep and not all(_clear_of(p, keep, od / 2 + 1.0) for p in moved):
        return best                                   # centring would push rings into a finger hole
    return moved


def ring_fit(ln: float, seat: float | None, h: float) -> tuple[float, float]:
    """How long the rings hang below the plate (plate included), and how far the rounds' heads then stand
    above the plate. The tray sits plate up, flush with the rim; a round goes in nose first and rests on
    its ring's narrow end `seat` from its tip. A round with its rim at the top (seat None) would slide
    through, so its ring is closed at the bottom, a cup it rests in. The rings are at least half the
    round's length, long enough that about 10 mm of it stands up, and stop short of what's below."""
    if seat is None:
        hr = max(8.0, min(max(0.5 * ln, ln - 10.0), h - 1.5))
        return hr, ln - hr
    hr = max(0.5 * ln, ln - seat - 10.0)
    hr = max(8.0, min(hr, h - seat - 0.5))
    return hr, ln - hr - seat


def tray_depth(ln: float, seat: float | None) -> float:
    """The least depth under a tray's plate for its rounds' heads to clear the lid."""
    h = 8.0
    while h < 400:
        if ring_fit(ln, seat, h)[1] <= LID_H - FLOOR - 0.5:
            return h
        h += 0.5
    return h


def stack_layer(ln: float, seat: float | None) -> tuple[float, float]:
    """A tray's legs when stacked (its rounds' noses just clear of what it stands on) and the spacer frame
    between it and the next tray up (just taller than its rounds' heads)."""
    h0 = tray_depth(ln, seat)
    return h0, ring_fit(ln, seat, h0)[1] + STACK_GAP


def stack_depth(ln: float, seat: float | None, layers: int, swap: bool = True) -> float:
    """The inside depth (to the seam) `layers` trays need. One tray stands on the floor, its plate flush
    with the rim. Stacked trays are all alike, with a spacer frame between each and the next; the top one's
    heads may stand up into the lid."""
    if layers <= 1:
        return tray_depth(ln, seat)
    h0, c = stack_layer(ln, seat)
    return layers * h0 + (layers - 1) * c + (c - STACK_GAP) - (LID_H - FLOOR - 0.5)


def spacer_frame(iw: float, il: float, c: float):
    """The frame between two stacked trays: round the edge of the plate below, clear of its rounds' heads,
    `c` tall, the tray above standing on it. It prints as it lies."""
    body = extrude(RectangleRounded(iw, il, 4.0), amount=c)
    body -= Pos(0, 0, -1) * extrude(RectangleRounded(iw - 2 * FRAME_W, il - 2 * FRAME_W, 2.0), amount=c + 2)
    return body


def grips_fit(iw: float, il: float) -> bool:
    """Room for a finger hole at each end: the end walls are only plate deep there, and the plate is long enough."""
    return iw / 2 - min(17.25, iw / 2 - 2) >= GRIP_W / 2 + 1.0 and il >= 2 * (GRIP_EDGE + GRIP_D) + 20


def grip_rects(il: float) -> list:
    """Where the finger holes and the room under them are, as (x0, x1, y0, y1): kept clear of rings and posts."""
    y_in = il / 2 - GRIP_EDGE - GRIP_D
    return [(-GRIP_W / 2, GRIP_W / 2, y_in, il / 2), (-GRIP_W / 2, GRIP_W / 2, -il / 2, -y_in)]


def notch_rects(iw: float, notch) -> list:
    """The notches in each side of a tray for the hand holds, (x from the centre to the notch, half its length)."""
    if not notch:
        return []
    x_in, hl = notch
    return [(x_in, iw / 2 + 5, -hl, hl), (-iw / 2 - 5, -x_in, -hl, hl)]


def _clear_of(p, rects, r: float) -> bool:
    x, y = p
    for x0, x1, y0, y1 in rects:
        dx, dy = max(x0 - x, 0.0, x - x1), max(y0 - y, 0.0, y - y1)
        if dx * dx + dy * dy < r * r:
            return False
    return True


def fit_rounds(caliber: str, count: int, case_d: float = 0, case_len: float = 0, pattern: str = "square",
               swap: bool = True, grips: str = "auto", handles: str = "none") -> dict:
    """The smallest standard box (by volume) holding `count` rounds with the lid shut in one layer of trays,
    or if none does, in the fewest stacked layers (up to four); or, if none of those does, a custom one."""
    probe = FlushBox(bins="ammo", caliber=caliber, case_d=case_d, case_len=case_len)
    name, d, ln, seat = cartridge(probe)

    def per_layer(iw, il, n_l, Hb):
        g = (grips == "on" or (grips == "auto" and n_l > 1)) and grips_fit(iw, il)
        cw, cl = iw + 2 * PLAY, il + 2 * PLAY
        return len(ammo_layout(iw, il, d, pattern, center=iw > CENTER_AT, grips=g)[0])

    best = None
    for size, (W, L) in SIZES.items():
        iw, il = W - 2 * WALL - 2 * PLAY, L - HINGE_OUT - FRONT - BACK - 2 * PLAY
        for tier, Hb in TIERS.items():
            for n_l in range(1, 5):
                if stack_depth(ln, seat, n_l) > Hb - FLOOR + 1e-6:
                    break
                try:
                    per = per_layer(iw, il, n_l, Hb)
                except ValueError:
                    break
                if per * n_l >= count and (best is None or (n_l, W * L * (Hb + LID_H)) < (best["layers"], best["volume"])):
                    best = {"size": size, "tier": tier, "layers": n_l, "holds": per * n_l, "volume": W * L * (Hb + LID_H)}
                    break
    if best is None:
        # Nothing standard: a custom box as wide as a single or a double, as long as it needs, one to four layers deep.
        options = []
        for n_l in range(1, 5):
            ih = float(math.ceil(stack_depth(ln, seat, n_l)))
            for cw in (70.0, 146.0, 222.0):
                for cl in range(40, 381, 5):
                    try:
                        per = per_layer(cw - 2 * PLAY, cl - 2 * PLAY, n_l, ih + FLOOR)
                    except ValueError:
                        continue
                    if per * n_l >= count:
                        options.append((max(cw, cl, ih), cw * cl * ih, {"size": "custom", "inside": [cw, float(cl), ih], "layers": n_l, "holds": per * n_l}))
                        break
        if not options:
            raise ValueError(f"{count} {name} won't fit one box: split them between two")
        return min(options, key=lambda o: o[:2])[2]
    best.pop("volume")
    return best


def _tray_shell(iw: float, il: float, h: float, wall: float = 1.2, floor: float = 1.2):
    """An open tray iw x il x h centred on the origin, standing on z = 0, with a finger notch in each
    end wall to lift it out by."""
    body = extrude(RectangleRounded(iw, il, 2.0), amount=h)
    body = chamfer(body.edges().group_by(Axis.Z)[0], 0.5)
    body -= Pos(0, 0, floor) * extrude(RectangleRounded(iw - 2 * wall, il - 2 * wall, 1.2), amount=h)
    return body


def _end_notches(body, iw: float, il: float, h: float):
    """A finger notch down into the middle of each end, to lift the tray out by."""
    nw, nd = min(24.0, iw * 0.4), min(h * 0.6, 18.0)
    for s in (-1, 1):
        cut = extrude(RectangleRounded(nw, 30.0, min(nw / 2 - 0.1, nd)), amount=20.0)
        body -= Pos(0, s * il / 2, h - nd) * (Rot(90, 0, 0) * Pos(0, 0, -10) * cut)
    return body


def _legs(iw: float, il: float, h: float):
    """The four corner legs the tray stands on, plate up (built plate down, as it prints): at each corner
    the end wall and the side wall run full height and slope down to the plate (end walls from 7.75 mm in
    to 17.25 mm in from the side, side walls from 4 mm to 18.25 mm in from the end), as the original's."""
    def wall(profile, thick, along_x):
        prof = (Plane.XZ if along_x else Plane.YZ) * Polygon(*profile, align=None)
        slab = extrude(prof, amount=thick)
        bb = slab.bounding_box()
        return slab, bb
    out = None
    hx, hy = iw / 2, il / 2
    e_in, e_out = min(17.25, hx - 2), min(7.75, hx - 4)          # end walls: sloping from (hx - e_in, plate) to (hx - e_out, h)
    end_prof = [(-hx, 0), (hx, 0), (hx, h), (hx - e_out, h), (hx - e_in, PLATE), (-(hx - e_in), PLATE), (-(hx - e_out), h), (-hx, h)]
    s_in, s_out = min(18.25, hy - 2), min(4.0, hy - 4)
    side_prof = [(-hy, 0), (hy, 0), (hy, h), (hy - s_out, h), (hy - s_in, PLATE), (-(hy - s_in), PLATE), (-(hy - s_out), h), (-hy, h)]
    ends, bb = wall(end_prof, END_WALL, True)
    ends = Pos(0, -bb.min.Y, 0) * ends                                # y from 0 to END_WALL
    sides, bb2 = wall(side_prof, 2.2, False)
    sides = Pos(-bb2.min.X, 0, 0) * sides                             # x from 0 to 2.2
    out = (Pos(0, hy - END_WALL, 0) * ends + Pos(0, -hy, 0) * ends
           + Pos(hx - 2.2, 0, 0) * sides + Pos(-hx, 0, 0) * sides)
    out &= extrude(RectangleRounded(iw, il, 4.0), amount=h)          # with the tray's rounded corners
    # A groove round the legs' feet, 2 to 4 mm up from them: it snaps over the bump inside the original boxes.
    band = Pos(0, 0, h - 4.0) * extrude(RectangleRounded(iw + 2, il + 2, 5.0) - RectangleRounded(iw - 1.2, il - 1.2, 3.4), amount=2.0)
    return out - band


def end_mounts(W: float, L: float, Lb: float, Hb: float, bolt: str):
    """Handle mounts at both ends with no extra length, for one long bolt across each end. At the back, a
    post in each corner of the strip the hinge pillars stand in, full height; the bolt runs across through
    both posts and all the pillars, under the hinge. At the front, the same: the bolt runs across inside the
    thick front wall, and a slot either side, open to the front and the bottom, matches the space beside the
    pillars at the back, so one handle fits both ends: its lugs go in those spaces, on the bolt. Each post
    has a hex pocket in its side face for the nut or the bolt's head. Returns (add, cut, bolt height, lug
    spaces [(x from, x to)], bolt length)."""
    hole, af, nt = BOLTS[bolt]
    P_, K_ = _knuckle_set(W)
    xc = groups(W)[-1]
    pill_out = xc + P_ / 2 + 2 * GAP + K_ + P_            # the outer pillar's outer face
    ck = nt + 2.0                                       # the corner posts' thickness
    x0, x1 = pill_out + MOUNT_CLEAR, W / 2 - ck         # the lug space each side
    if x1 - x0 < 5.0:
        return None
    pocket_bottom = Hb + LID_H - C.TAB_E - (C.CATCH_MIN + C.TAIL) - 0.6 - 6.0
    zb = pocket_bottom - 14.0                           # well below the latch's finger recess
    r = max(5.0, af / 2 / math.cos(math.radians(30)) + 1.5)
    if zb - r < FLOOR + 4:
        return None
    yb_back, yb_front = (Lb + L) / 2, (FRONT - 1.5) / 2
    add = None
    cut = None
    for s_ in (-1, 1):
        post = Pos(s_ * (W / 2 - ck / 2), (Lb - 0.5 + L - 0.3) / 2, 0) * Box(ck, L - 0.3 - Lb + 0.5, Hb - 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
        add = post if add is None else add + post
        slot = Pos(s_ * (x0 + x1) / 2, (FRONT - 1.5) / 2 - 0.5, -1) * Box(x1 - x0, FRONT - 1.5 + 1.0, zb + r + 1.0 + 1, align=(Align.CENTER, Align.CENTER, Align.MIN))
        cut = slot if cut is None else cut + slot
    hexa = (af + 0.3) / 2 / math.cos(math.radians(30))
    from build123d import RegularPolygon
    for yb in (yb_back, yb_front):
        rod = Pos(-W / 2 - 1, yb, zb) * (Rot(0, 90, 0) * Cylinder(hole / 2, W + 2, align=(Align.CENTER, Align.CENTER, Align.MIN)))
        cut += rod
        for s_ in (-1, 1):
            pk = extrude(Plane.YZ * RegularPolygon(hexa, 6), amount=nt + 0.41)
            cut += Pos(W / 2 - nt - 0.4 if s_ > 0 else -W / 2 - 0.01, yb, zb) * pk
    return add, cut, zb, (x0, x1), W - nt - 0.8


def handle_rows(Hb: float):
    """The two dowel heights for the end handles, or None if the box is too short: clear of the floor, and
    low enough that the open lid, lying back past the hinge, clears the back handle."""
    pocket_bottom = Hb + LID_H - C.TAB_E - (C.CATCH_MIN + C.TAIL) - 0.6 - 6.0     # the latch pocket's finger recess
    z2 = min(Hb - 24.0, pocket_bottom - 12.0)          # the handle's top 4 mm below it, so the latch stays reachable
    z1 = z2 - DOWEL_ROWS
    return (z1, z2) if z1 >= FLOOR + 8.0 else None


def end_handle(W: float, z1: float, z2: float, xd: float):
    """A bolt-on handle for an end of the box, as it sits on the front face (y = 0, the box toward +y): a
    plate against the wall held by four dowels, an arm at each side, and a grip bar standing off it with
    room for the fingers behind. The same part fits the back. The dowels go into the end at +-xd."""
    from build123d import fillet
    zb, zt = z1 - 8.0, z2 + 8.0
    reach = HANDLE_PLATE + HANDLE_GAP + HANDLE_BAR
    plate = Pos(0, -HANDLE_PLATE / 2, (zb + zt) / 2) * Box(W - 2.0, HANDLE_PLATE, zt - zb)
    arms = None
    for s_ in (-1, 1):
        a = Pos(s_ * (W / 2 - 1.0 - 4.5), -reach / 2, (zb + zt) / 2) * Box(9.0, reach, zt - zb)
        arms = a if arms is None else arms + a
    bar = Pos(0, -reach + HANDLE_BAR / 2, zt - 7.0) * Box(W - 2.0, HANDLE_BAR, 14.0)
    body = plate + arms + bar
    try:
        body = fillet(body.edges().filter_by(Axis.X).group_by(Axis.Y)[0], 3.0)
    except Exception:  # noqa: BLE001
        pass
    for s_ in (-1, 1):
        for z in (z1, z2):
            body -= Pos(s_ * xd, 1.0, z) * (Rot(90, 0, 0) * Cylinder(DOWEL_D / 2 + 0.15, HANDLE_PLATE + 4.0, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    return body.clean()


def dowel_pin():
    """A printed dowel, if no steel ones: lying on its side it would print oval, so it stands, chamfered."""
    pin = Cylinder(DOWEL_D / 2 - 0.05, HANDLE_PLATE + DOWEL_IN - 0.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return chamfer(pin.edges(), 0.5)


def _center_wall(il: float, h: float, grips: bool = False):
    """The support wall down the middle of a wide tray, plate to floor, with windows between posts; short
    of the finger holes, if there are any."""
    span = 2 * (il / 2 - GRIP_EDGE - GRIP_D - 1.5) if grips else il - 2 * END_WALL
    wall = Pos(0, 0, 0) * Box(CENTER_W, span, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    n = max(1, round(span / 45.0))
    pitch = span / n
    win_h = h - PLATE - 3.0
    if win_h > 4:
        for k in range(n):
            y = -span / 2 + (k + 0.5) * pitch
            w = pitch - 8.0
            if w > 6:
                win = extrude(RectangleRounded(w, win_h, min(4.0, w / 2 - 0.1, win_h / 2 - 0.1)), amount=CENTER_W + 2)
                wall -= Pos(-CENTER_W / 2 - 1, y, PLATE + win_h / 2) * (Rot(0, 90, 0) * Rot(0, 0, 90) * win)
    return wall


def ammo_tray(iw: float, il: float, h: float, d: float, ln: float, seat: float | None = 4.0, pattern: str = "square",
              hr: float | None = None, grips: bool = False, posts_c: float = 0.0, notch=None):
    """The original's ammo tray, built as it prints (plate down) and used the other way up: a 3 mm plate
    with a hole through it for each round (lead-in chamfered on its top face), a 0.6 mm ring below each
    hole that narrows over its last 5 mm to catch the round's nose or shoulder (closed into a cup for a
    round with its rim at the top), a low web frame stiffening the rings under the plate, four corner legs
    `h` tall to stand on, and in a tray wider than CENTER_AT a support down the middle. With `grips`, a
    finger hole through the plate at each end, with room under it to hook a finger under the plate.

    With `posts_c`, a stacking tray: its rings run on down as tubes to its feet, posts stand `posts_c` up
    from the plate at its corners for the next tray to stand on, and the plate's edge has a 45 degree
    underside, so it prints legs down. With `notch` (x from the centre, half length), a notch in each side
    for the box's hand holds."""
    grips = grips and grips_fit(iw, il)
    pts, bore, od, pat, support = ammo_layout(iw, il, d, pattern, center=iw > CENTER_AT, posts=True, grips=grips, notch=notch)
    fit_hr, stand = ring_fit(ln, seat, h)
    if hr is None:
        hr = fit_hr
    else:
        stand = ln - hr - (seat or 0.0)
    neck = min(5.0, 0.35 * hr)
    lean = NECK * min(1.0, d / 10.0)
    taper = math.degrees(math.atan(lean / neck))
    body = extrude(RectangleRounded(iw, il, 4.0), amount=PLATE)
    body = chamfer(body.edges().group_by(Axis.Z)[0], 0.5)
    rings_o = Sketch() + [Pos(x, y) * Circle(od / 2) for x, y in pts]
    rings_i = Sketch() + [Pos(x, y) * Circle(bore / 2) for x, y in pts]
    body += extrude(rings_o, amount=hr - neck)
    body += Pos(0, 0, hr - neck) * extrude(rings_o, amount=neck, taper=taper)
    tubes = posts_c > 0 and h > hr + 0.3
    if tubes:                                          # on down to the feet, as narrow as the neck
        body += Pos(0, 0, hr - 0.01) * extrude(Sketch() + [Pos(x, y) * Circle(od / 2 - lean) for x, y in pts], amount=h - hr + 0.01)
    # The web frame: thin walls between the outer rings and the next ones in, 60% of the rings' height.
    xs, ys = sorted({round(x, 3) for x, _ in pts}), sorted({round(y, 3) for _, y in pts})
    if pat == "square" and support != "wall" and len(xs) >= 3 and len(ys) >= 3:
        wx, wy = (xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2
        wh = 0.6 * hr
        frame = Sketch() + [Pos(s_ * wx, 0) * Rectangle(0.8, 2 * abs(wy)) for s_ in (-1, 1)] + [Pos(0, s_ * wy) * Rectangle(2 * abs(wx), 0.8) for s_ in (-1, 1)]
        body += extrude(frame, amount=wh)
    body += _legs(iw, il, h)
    if support == "wall":
        body += _center_wall(il, h, grips)
    elif support:
        body += extrude(Sketch() + [Pos(x, y) * Circle(r) for x, y, r in support], amount=h)
    body -= Pos(0, 0, -1) * extrude(rings_i, amount=hr - neck + 1.01)
    body -= Pos(0, 0, hr - neck) * extrude(rings_i, amount=neck + 0.01, taper=taper)
    if tubes:
        body -= Pos(0, 0, hr - (0.0 if seat is None else 0.01)) * extrude(Sketch() + [Pos(x, y) * Circle(bore / 2 - lean) for x, y in pts],
                                                                        amount=h - hr + 1.0)
    if seat is None:                                   # a cup: closed at the narrow end
        ends = Sketch() + [Pos(x, y) * Circle(bore / 2 - lean + 0.05) for x, y in pts]
        body += Pos(0, 0, hr - 1.0) * extrude(ends, amount=1.0)
    if posts_c > 0:
        # Corner posts on top of the plate, the legs' footprint carried up: clear of the outer rounds' heads.
        hx, hy = iw / 2, il / 2
        e_out, s_out = min(7.75, hx - 4), min(4.0, hy - 4)
        foot = Sketch() + [Pos(sx * (hx - e_out / 2), sy * (hy - END_WALL / 2)) * Rectangle(e_out, END_WALL) for sx in (-1, 1) for sy in (-1, 1)] \
            + [Pos(sx * (hx - 1.1), sy * (hy - s_out / 2)) * Rectangle(2.2, s_out) for sx in (-1, 1) for sy in (-1, 1)]
        posts_ = Pos(0, 0, -posts_c) * extrude(foot, amount=posts_c + 0.01)
        body += posts_ & (Pos(0, 0, -posts_c - 1) * extrude(RectangleRounded(iw, il, 4.0), amount=posts_c + 2))
        # The plate's edge with a 45 degree underside, so it prints legs down without drooping.
        band = Pos(0, 0, PLATE - 0.01) * extrude(RectangleRounded(iw, il, 4.0), amount=3.0, taper=45)
        band -= Pos(0, 0, PLATE - 0.1) * extrude(RectangleRounded(iw - 6.0, il - 6.0, 1.0), amount=3.2)
        body += band
    lead = Sketch() + [Pos(x, y) * Circle(bore / 2 + 0.5) for x, y in pts]
    body -= Pos(0, 0, -0.01) * extrude(lead, amount=0.5, taper=45)
    if grips:
        y_in = il / 2 - GRIP_EDGE - GRIP_D
        for s_ in (-1, 1):
            # Room under the plate for a fingertip, out to the end (the end walls are only plate deep there) ...
            body -= Pos(0, s_ * (y_in - 0.5 + il / 2 + 1) / 2, PLATE) * Box(GRIP_W + 2, il / 2 + 1 - y_in + 0.5, h + 1,
                                                                            align=(Align.CENTER, Align.CENTER, Align.MIN))
            # ... and the hole through the plate, its edge rounded off where the finger goes in.
            yc = s_ * (y_in + GRIP_D / 2)
            body -= Pos(0, yc, -1) * extrude(RectangleRounded(GRIP_W, GRIP_D, GRIP_D / 2 - 0.01), amount=PLATE + 2)
            body -= Pos(0, yc, -0.01) * extrude(RectangleRounded(GRIP_W + 1.6, GRIP_D + 1.6, GRIP_D / 2 + 0.79), amount=0.8, taper=45)
    if notch:
        x_in, hl = notch
        for s_ in (-1, 1):
            body -= Pos(s_ * (x_in + (iw / 2 + 2 - x_in) / 2), 0, -posts_c - 1) * extrude(
                RectangleRounded(iw / 2 + 2 - x_in, 2 * hl, 3.0), amount=h + posts_c + 2)
    tray_support[0] = support
    tray_grips[0] = grips
    return body.clean(), len(pts), pat, hr, stand


tray_support = [None]      # how the last ammo tray built was held up down the middle: None, "wall" or its posts
tray_grips = [False]       # whether it got finger holes


def cell_tray(iw: float, il: float, h: float, nx: int, ny: int, scoop: bool):
    """A tray split into nx x ny compartments."""
    wall = 1.2
    body = _tray_shell(iw, il, h, wall=wall)
    cw, cl = (iw - 2 * wall - (nx - 1) * wall) / nx, (il - 2 * wall - (ny - 1) * wall) / ny
    if cw < 6 or cl < 6:
        raise ValueError(f"compartments {cw:.1f} x {cl:.1f} mm are too small: fewer of them")
    x0, y0 = -iw / 2 + wall, -il / 2 + wall
    for i in range(1, nx):
        body += Pos(x0 + i * (cw + wall) - wall / 2, 0, 0) * Box(wall, il - wall, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for j in range(1, ny):
        body += Pos(0, y0 + j * (cl + wall) - wall / 2, 0) * Box(iw - wall, wall, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    if scoop:
        R = min(0.6 * (h - 1.2), 0.45 * cl, 12.0)
        if R >= 2:
            for i in range(nx):
                for j in range(ny):
                    cx, cy = x0 + i * (cw + wall) + cw / 2, y0 + j * (cl + wall)
                    fill_ = Pos(cx, cy + R / 2, 1.2 + R / 2) * Box(cw + 0.02, R, R)
                    fill_ -= Pos(cx, cy + R, 1.2 + R) * Cylinder(R, cw + 2, rotation=(0, 90, 0))
                    body += fill_
    body = _end_notches(body, iw, il, h)
    return body.clean(), cw, cl


def build(b: FlushBox) -> dict:  # noqa: C901
    b.check()
    W, L, Hb = b.dims()
    Lb = L - HINGE_OUT                          # front face to the back wall's outside
    top = Hb + LID_H
    yh = Lb + AXIS_IN                           # hinge axis (along X) at (y = yh, z = Hb)
    cw, cl, ch = W - 2 * WALL, Lb - FRONT - BACK, Hb - FLOOR
    cy = (FRONT + Lb - BACK) / 2                # the cavity's centre
    notes, checks = [], []
    if cl < 20 or cw < 20:
        raise ValueError("the box is too small inside: 20 mm each way at least")

    def outline(inset: float = 0.0):
        return Pos(0, Lb / 2) * RectangleRounded(W - 2 * inset, Lb - 2 * inset, max(0.5, CORNER - inset))

    # ---- the base ----
    base = extrude(outline(), amount=Hb)
    base = chamfer(base.edges().group_by(Axis.Z)[0], 1.0)
    base -= Pos(0, cy, FLOOR) * extrude(RectangleRounded(cw, cl, 2.0), amount=Hb)
    base += Pos(0, 0, Hb - 0.01) * extrude(outline(1.5 - BEAD[0] / 2) - outline(1.5 + BEAD[0] / 2), amount=BEAD[1] + 0.01)
    rows = handle_rows(Hb) if b.handles == "ends" else None
    P_, K_ = _knuckle_set(W)
    if rows and P_ < 10:
        rows = None
    handles, dowel_x, dowel_holes = [], 0.0, []
    if rows:
        # The dowels go into the middle of the outer hinge pillars at the back (solid, full height, deep),
        # and the front wall at the same places, clear of the latch pocket.
        dowel_x = groups(W)[-1] + P_ / 2 + 2 * GAP + K_ + P_ / 2
        handle = end_handle(W, *rows, dowel_x)
        y_back = L
        dowel_holes = [Pos(s_ * dowel_x, y0, z) * (Rot(r_, 0, 0) * Cylinder(DOWEL_D / 2, DOWEL_IN, align=(Align.CENTER, Align.CENTER, Align.MIN)))
                       for s_ in (-1, 1) for z in rows for y0, r_ in ((-0.01, -90), (y_back + 0.01, 90))]
        handles = [handle, Pos(0, y_back, 0) * (Rot(0, 0, 180) * handle)]

    # ---- the lid, closed ----
    lid = Pos(0, 0, Hb) * extrude(outline(), amount=LID_H)
    lid = chamfer(lid.edges().group_by(Axis.Z)[-1], 1.0)
    lid -= Pos(0, cy, Hb - 1) * extrude(RectangleRounded(cw, cl, 2.0), amount=LID_H - FLOOR + 1)
    lid -= Pos(0, 0, Hb - 0.01) * extrude(outline(1.5 - GROOVE[0] / 2) - outline(1.5 + GROOVE[0] / 2), amount=GROOVE[1] + 0.01)

    # ---- the hinge ----
    P, K = _knuckle_set(W)
    R, p = BALL
    disc = lambda x0, x1: Pos(x0, yh, Hb) * extrude(Plane.YZ * Circle(KNUCKLE_R), amount=x1 - x0)  # noqa: E731
    n_sets = 0
    for xc in groups(W):
        n_sets += 1
        pil = [(-P / 2, P / 2), (P / 2 + 2 * GAP + K, P / 2 + 2 * GAP + K + P), (-(P / 2 + 2 * GAP + K + P), -(P / 2 + 2 * GAP + K))]
        kn = [(P / 2 + GAP, P / 2 + GAP + K), (-(P / 2 + GAP + K), -(P / 2 + GAP))]
        for a, c in pil:
            x0, x1 = xc + a, xc + c
            post = Pos(x0, Lb - 0.2, 0) * Box(x1 - x0, yh + KNUCKLE_R - Lb + 0.2, Hb, align=(Align.MIN, Align.MIN, Align.MIN))
            post += disc(x0, x1)
            post = chamfer(post.edges().filter_by(Axis.Z).group_by(Axis.Y)[-1], 1.0)
            base += post
        for a, c in kn:
            x0, x1 = xc + a, xc + c
            k = Pos(x0, Lb - 0.2, Hb) * Box(x1 - x0, yh + KNUCKLE_R - Lb + 0.2, LID_H, align=(Align.MIN, Align.MIN, Align.MIN))
            k += disc(x0, x1)
            k = chamfer(k.edges().filter_by(Axis.Z).group_by(Axis.Y)[-1], 1.0)
            k -= Pos(0, 0, top) * Box(4 * W, 4 * L, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))     # not above the lid
            for face, out in ((x0, -1), (x1, 1)):
                k += C._cap(face, out, yh, Hb, BALL)
                # In the pillar beside it: a socket for the ball at the axis, a groove below to slide it up,
                # and a dimple at the bottom to start it in.
                centre = face - out * (R - p)
                base -= Pos(centre, yh, Hb) * C._ball(R + C.SOCKET_EXTRA)
                gx = face + out * GAP + out * TRACK - out * R     # a cylinder R that cuts TRACK into the pillar's face
                base -= Pos(gx, yh, -1) * Cylinder(R, Hb + 1, align=(Align.CENTER, Align.CENTER, Align.MIN))
                base -= Pos(centre, yh, 0) * C._ball(R + C.SOCKET_EXTRA)
            lid += k

    # ---- the latch: a flush pocket across the seam, a tab in it ----
    hw = C.TAB_W / 2
    zp = top - C.TAB_E                          # the tab's pivot
    end = C.CATCH_MIN + C.TAIL
    tabs = []
    for xc in groups(W):
        px0, px1 = xc - hw - C.SIDE, xc + hw + C.SIDE
        lid -= Pos(xc, -1, Hb - 0.5) * Box(px1 - px0, POCKET_D + 1, LID_H + 2, align=(Align.CENTER, Align.MIN, Align.MIN))
        # The base's half of the pocket runs on below the tab's free end and ends in a round bottom, so a
        # fingertip gets under the tab to flick it open.
        fz = zp - end - 0.6
        ext = max(0.0, min(6.0, fz - FLOOR - 1.5))
        base -= Pos(xc, -1, fz) * Box(px1 - px0, POCKET_D + 1, top, align=(Align.CENTER, Align.MIN, Align.MIN))
        if ext > 1:
            u = extrude(RectangleRounded(px1 - px0, 2 * ext, min(ext - 0.01, 8.0)), amount=POCKET_D + 1)
            base -= Pos(xc, -1, fz) * (Rot(-90, 0, 0) * u)
        for s in (-1, 1):
            # Each socket only in its own side wall: the ball's sphere would otherwise dig into the pocket's back.
            side = Pos(xc + s * (hw + C.SIDE + 10), 0, 0) * Box(20, 4 * L, 4 * top)
            lid -= C._socket(xc + s * (hw + C.SIDE), s, C.TAB_T / 2, zp, C.PIVOT_BALL) & side
            base -= C._socket(xc + s * (hw + C.SIDE), s, C.TAB_T / 2, zp - C.CATCH_MIN - C.PRELOAD, C.CATCH_BALL, C.CATCH_EXTRA) & side
            # The catch's ball reaches a little above the seam: room for it in the lid's pocket wall too.
            lid -= C._socket(xc + s * (hw + C.SIDE), s, C.TAB_T / 2, zp - C.CATCH_MIN, C.CATCH_BALL) & side
        tabs.append(Pos(xc, C.TAB_T / 2, zp) * (Rot(-90, 0, 0) * Pos(0, 0, -C.TAB_T / 2) * C.tab(C.CATCH_MIN)))
    if zp - end - 0.6 < FLOOR + 2:
        checks.append("the base is too shallow for the latch: make it deeper (a taller tier)")

    # ---- text on the lid ----
    letters = None
    if str(b.lid_text or "").strip():
        room = (W - 12, Lb - 2 * FRONT)
        shape_, cap_h = C.lid_text(b.lid_text, b.lid_font, float(b.lid_text_size), room, float(b.lid_text_depth))
        cutter, _ = C.lid_text(b.lid_text, b.lid_font, cap_h, (1e4, 1e4), float(b.lid_text_depth) + 0.3)
        lid -= Pos(0, Lb / 2, top + 0.3) * cutter
        from .stencil import FONTS
        fname = FONTS[b.lid_font]["label"]
        if b.lid_text_style == "inlay":
            letters = Pos(0, Lb / 2, top) * shape_
            notes.append(f"text on the lid in {fname}, {cap_h:.1f} mm capitals, inlaid {b.lid_text_depth:g} mm and flush: its own part to print "
                         "in a second filament (flushbox_lid_with_text.3mf holds both)")
        else:
            notes.append(f"text on the lid in {fname}, {cap_h:.1f} mm capitals, engraved {b.lid_text_depth:g} mm")
        if cap_h < 4:
            checks.append(f"the letters on the lid are only {cap_h:.1f} mm tall: fewer words read better")

    # ---- bins ----
    iw, il, ih = cw - 2 * PLAY, cl - 2 * PLAY, ch
    bins, bins_placed, bins_layer = [], [], []
    if b.bins == "ammo":
        name, d, ln, seat = cartridge(b)
        n_l = b.n_layers()
        grip_on = (b.grips == "on" or (b.grips == "auto" and n_l > 1))
        if n_l > 1:
            h0, c = stack_layer(ln, seat)
            h0 = max(h0, (ih - (n_l - 1) * c) / n_l)    # taller legs if there's room, so the top plate is flush with the rim
            pitch = h0 + c
        else:
            h0, c, pitch = ih, 0.0, ih
        hr, stand = ring_fit(ln, seat, h0)
        tray, n, pat, hr, stand = ammo_tray(iw, il, h0, d, ln, seat, b.pattern, hr, grip_on)
        support, grips = tray_support[0], tray_grips[0]
        if stand > LID_H - FLOOR - 0.5:
            checks.append(f"{name} stand {stand:.1f} mm above the rim, more than the lid's {LID_H - FLOOR:g} mm inside: a taller tier")
        if grip_on and not grips:
            notes.append("no finger holes: the tray is too small for them")
        bins.append({"name": "ammo_tray", "shape": tray, "count": n_l, "size": [round(iw, 2), round(il, 2), round(h0, 2)]})
        feet = []
        for k in range(n_l):
            bins_placed.append(Pos(0, cy, FLOOR + h0 + k * pitch + 0.05) * (Rot(180, 0, 0) * tray))   # plate up, legs down
            bins_layer.append(k)
            feet.append(FLOOR + k * pitch + 0.05)
        if n_l > 1:
            frame = spacer_frame(iw, il, c - 0.05)
            bins.append({"name": "spacer_frame", "shape": frame, "count": n_l - 1, "size": [round(iw, 2), round(il, 2), round(c, 2)]})
            for k in range(n_l - 1):
                bins_placed.append(Pos(0, cy, FLOOR + h0 + k * pitch + 0.1) * frame)
                bins_layer.append(k + 0.5)
        # A click stop for each layer: a bump in the box's end walls near each corner, 3 mm above where that
        # layer's legs stand, catching the groove round the legs' feet (the bottom one where the original's is).
        r_n, out_n = NUB
        nub_x = iw / 2 - 5.5
        for z in feet:
            for sx in (-1, 1):
                for sy in (-1, 1):
                    base += Pos(sx * nub_x, cy + sy * (cl / 2 + r_n - out_n), z + 3.0) * Sphere(r_n)
        rest = "rests on the narrow end of its ring" if seat is not None else "sits in its ring, closed at the bottom into a cup"
        notes.append(f"an ammo tray {iw:.1f} x {il:.1f} mm holding {n} {name} ({pat} rows). It sits plate up on four corner legs; each round "
                     f"goes in nose first through a hole in the plate and {rest}, its head standing {stand:.1f} mm above the plate to pick it "
                     f"out by. The rings hang {hr:.1f} mm and narrow over their last 5 mm. "
                     + ("Print it legs down, plate up, as the file lies" if n_l > 1 else "Print it plate down, as the file lies")
                     + (". A support wall down the middle keeps the plate from flexing" if support == "wall" else
                        f". {len(support)} posts down the middle, in the gaps between the rings, keep the plate from flexing"
                        if support else "")
                     + (". A finger hole at each end lifts it out: hook a finger under the end of the plate" if grips else ""))
        if n_l > 1:
            notes.append(f"{n_l} layers, {n * n_l} rounds in all, the trays all alike so any tray goes on any layer (full ones on top, "
                         f"empties at the bottom). Between each tray and the next is a spacer frame {c:.1f} mm tall ({n_l - 1} of "
                         f"flushbox_spacer_frame.stl): it sits round the edge of the plate below, clear of the rounds' heads, and the tray "
                         "above stands on it, so the weight goes straight down the corners and nothing sticks up from the top tray. "
                         "Lift the top tray out by its finger holes, then the frame, to reach the next")
        notes.append(f"a click stop for {'each layer' if n_l > 1 else 'the tray'}: a {out_n:g} mm bump in the box's end walls by each corner "
                     "catches the groove round the tray's feet, so a tray clicks past the stops above its layer on the way down and stays "
                     "put once it's seated (the bottom stop is where the original box has its bump, so its trays click in too)")
    elif b.bins == "cells":
        nx, ny = (int(v) for v in b.cells)
        n_l = b.n_layers()
        th = ih / n_l - (0.1 if n_l > 1 else 0.0)
        tray, a_, c_ = cell_tray(iw, il, th, nx, ny, bool(b.scoop))
        bins.append({"name": "compartment_tray", "shape": tray, "count": n_l, "size": [round(iw, 2), round(il, 2), round(th, 2)]})
        for k in range(n_l):
            bins_placed.append(Pos(0, cy, FLOOR + 0.05 + k * (th + 0.1)) * tray)
            bins_layer.append(k)
        notes.append(f"{'a compartment tray' if n_l == 1 else str(n_l) + ' compartment trays stacked,'} {iw:.1f} x {il:.1f} x {th:.1f} mm: "
                     f"{nx} x {ny} compartments of {a_:.1f} x {c_:.1f} mm" + (", each with a scoop at the front" if b.scoop else ""))
    elif b.bins == "open":
        cols, rows = (int(v) for v in b.open_grid)
        n_l = b.n_layers()
        bh = ih / n_l - 0.2
        px, py = (cw - 2 * C.INSERT_EDGE + C.INSERT_GAP) / cols, (cl - 2 * C.INSERT_EDGE + C.INSERT_GAP) / rows
        placed = C.lay_out(cols, rows, C.parse_bins(b.open_bins))
        shapes, count = {}, {}
        for a, bb, c0, r0 in placed:
            key = (a, bb)
            if key not in shapes:
                shapes[key] = C.insert_bin(a * px - C.INSERT_GAP, bb * py - C.INSERT_GAP, bh, 1.2, bool(b.scoop), False)
            count[key] = count.get(key, 0) + n_l
            x = -cw / 2 + C.INSERT_EDGE + (c0 + a / 2) * px - C.INSERT_GAP / 2
            y = cy - cl / 2 + C.INSERT_EDGE + (r0 + bb / 2) * py - C.INSERT_GAP / 2
            for k in range(n_l):
                bins_placed.append(Pos(x, y, FLOOR + 0.05 + k * (bh + 0.2)) * shapes[key])
                bins_layer.append(k)
        for (a, bb), sh in shapes.items():
            bins.append({"name": f"bin_{a}x{bb}", "shape": sh, "count": count[(a, bb)],
                         "size": [round(a * px - C.INSERT_GAP, 2), round(bb * py - C.INSERT_GAP, 2), round(bh, 2)]})
        notes.append(f"{len(placed) * n_l} open bins{' in ' + str(n_l) + ' stacked layers' if n_l > 1 else ''} on a {cols} x {rows} grid ({px:.1f} x {py:.1f} mm a cell): "
                     + ", ".join(f"{bn['count']} x {bn['name'][4:]}" for bn in bins))

    std = next((k for k, v in SIZES.items() if b.size == k), None)
    n_all = b.n_layers()
    if std and Hb not in TIERS.values():
        std = None
        notes.insert(0, f"the {n_all} layers of trays need more height than tier 4: the box is {Hb:g} mm to the seam, on the {b.size} footprint")
    elif std and Hb != TIERS[int(b.tier)]:
        tier_now = next(t for t, v in TIERS.items() if v == Hb)
        notes.insert(0, f"tier {tier_now}, the first deep enough for {n_all} layers of trays")
        b.tier = tier_now
    if int(b.layers) == 0 and b.bins == "ammo":
        notes.insert(0, f"as many layers as fit: {n_all}")
    if b.handles == "ends" and not rows:
        notes.append("no end handles: the box is too short for them (they want about 60 mm to the seam)")
    elif rows:
        reach = HANDLE_PLATE + HANDLE_GAP + HANDLE_BAR
        notes.append(f"a bolt-on handle for each end (print 2 of flushbox_end_handle.stl, plate down), held by 4 dowels each, "
                     f"{DOWEL_D:g} x {HANDLE_PLATE + DOWEL_IN:g} mm: steel dowel pins, or flushbox_dowel.stl printed standing up. Press the "
                     f"dowels {DOWEL_IN:g} mm into the holes in the box's ends (a drop of glue keeps them for good), then the handle onto "
                     f"them. Put the lid on first: the back handle goes where the lid passes as it slides onto the hinge. The handles stand "
                     f"{reach:g} mm out; they come off for storage, the dowels staying in the box")
    can = CANS.get(b.size)
    notes.insert(0, f"flush hinged box{' (' + std + ', tier ' + str(int(b.tier)) + ')' if std else (' (' + can[3] + ')' if can else '')}: outside {W:g} x {L:g} x {top:g} mm, "
                    f"inside {cw:g} x {cl:g} x {ch:g} mm in the base and {LID_H - FLOOR:g} mm more under the lid")
    notes.append(f"{n_sets} hinge set{'s' if n_sets > 1 else ''} along the back, inside the outline: each lid knuckle has a ball both sides that "
                 "rides up a groove in the pillars beside it and clicks into their sockets")
    notes.append(f"{len(tabs)} latch{'es' if len(tabs) > 1 else ''} flush in a pocket across the seam: print {len(tabs)} of flushbox_latch.stl")
    notes.append("print the base as it stands, the lid top down, the latch flat on its outside face: no supports. PETG is kinder to the snap joints than PLA")
    notes.append("to put it together: hold the lid open behind the base, line its knuckles up under the slots between the pillars and slide "
                 "it up until the balls click into their sockets (wiggle it as it goes); then press each latch's round end into the lid's "
                 "pocket until it clicks, and swing it down")
    checks.append("this box style hasn't been printed yet: print one latch and try it in the lid before printing a set")
    mounts_at = []
    em = end_mounts(W, L, Lb, Hb, b.mounts) if b.mounts in BOLTS else None
    if b.mounts in BOLTS and not em:
        notes.append("no handle mounts: the box is too small or too short for them")
    elif em:
        add, cut, zb, (x0, x1), blen = em
        base += add
        base -= cut
        mounts_at = [("back", (Lb + L) / 2, zb), ("front", (FRONT - 1.5) / 2, zb)]
        hole, af, nt = BOLTS[b.mounts]
        notes.append(f"handle mounts at both ends, nothing added to the length: a long {b.mounts} bolt across each end, {Hb - zb:.1f} mm "
                     f"below the seam, about {blen:.0f} mm under the head (shorter is fine as long as it goes through the nut), its head "
                     f"and nut sunk in hex pockets in the side faces. At the back it runs through a post in each corner of the hinge "
                     f"strip and through the hinge pillars, under the hinge; at the front through the front wall. The handle's lugs go "
                     f"in the space each side, {x1 - x0:.1f} mm wide (from {x0:.1f} to {x1:.1f} mm out from the middle), the same at "
                     "both ends, so one handle fits either; at the back they can hang flat against the wall. Put the lid on first, "
                     "held open flat behind the box as it slides up onto the hinge; then the bolt and handle. To take the lid off, take "
                     "the back bolt out first")
    for hole in dowel_holes:                      # last, once the hinge pillars they go into are there
        base -= hole
    return {"mounts_at": mounts_at, "handles": handles, "base": base.clean(), "lid": lid.clean(), "tab": C.tab(C.CATCH_MIN), "tabs": tabs, "letters": letters,
            "bins": bins, "bins_placed": bins_placed, "bins_layer": bins_layer, "notes": notes, "checks": checks, "top": top,
            "outer": [W, L, top], "inner": [cw, cl, ch]}


def write(b: FlushBox, folder) -> dict:
    from build123d import Compound, export_step, export_stl
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    m = build(b)
    flip = lambda sh: Pos(0, 0, m["top"]) * (Rot(180, 0, 0) * sh)   # noqa: E731  the lid prints top down
    export_stl(m["base"], str(folder / "flushbox_base.stl"))
    export_step(m["base"], str(folder / "flushbox_base.step"))
    export_stl(flip(m["lid"]), str(folder / "flushbox_lid.stl"))
    export_step(m["lid"], str(folder / "flushbox_lid.step"))
    export_stl(m["tab"], str(folder / "flushbox_latch.stl"))
    if m["handles"]:
        h_ = m["handles"][0]
        h_ = Rot(-90, 0, 0) * h_                         # plate down
        h_ = Pos(0, 0, -h_.bounding_box().min.Z) * h_
        export_stl(h_, str(folder / "flushbox_end_handle.stl"))
        export_step(m["handles"][0], str(folder / "flushbox_end_handle.step"))
        export_stl(dowel_pin(), str(folder / "flushbox_dowel.stl"))
    export_step(m["tab"], str(folder / "flushbox_latch.step"))
    if m["letters"] is not None:
        export_stl(flip(m["letters"]), str(folder / "flushbox_lid_text.stl"))
        (folder / "flushbox_lid_with_text.3mf").write_bytes(C.two_part_3mf([("Lid", flip(m["lid"])), ("Lid text", flip(m["letters"]))], "Box lid"))
    for bn in m["bins"]:
        sh = bn["shape"]
        if bn.get("flip"):                              # stacking trays print legs down, plate up
            sh = Rot(180, 0, 0) * sh
            sh = Pos(0, 0, -sh.bounding_box().min.Z) * sh
        export_stl(sh, str(folder / f"flushbox_{bn['name']}.stl"))
        export_step(bn["shape"], str(folder / f"flushbox_{bn['name']}.step"))
    export_step(Compound(children=[m["base"], m["lid"], *m["tabs"], *m["bins_placed"], *m["handles"]] + ([m["letters"]] if m["letters"] is not None else [])),
                str(folder / "flushbox_assembly.step"))
    text = "# Flush hinged box\n\n" + "\n".join(f"- {n}" for n in m["notes"]) + \
           "".join(f"\nPrint {bn['count']} of flushbox_{bn['name']}.stl." for bn in m["bins"]) + \
           "\n\n## Check\n\n" + "\n".join(f"- {n}" for n in m["checks"]) + "\n"
    (folder / "notes.md").write_text(text, encoding="utf-8")
    return m
