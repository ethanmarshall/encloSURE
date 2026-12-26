"""Magnetic quick-change dust connectors: one half stays on the vacuum hose, the other on each tool's
dust port, and six magnets pull them together.

The joint is the same on every piece, so anything made here goes with anything else. At its usual
size (44 mm bore) it also goes with a set of magnetic connectors already in use: a 53.5 mm spigot in
a 54 mm socket, 38 mm deep, and six 8 x 6 mm magnets on a 64.9 mm circle, each in a lobe you line up
by feel. A different joint bore moves every radius out or in by the same amount.

Coordinates while building: the joint's face is z = 0 and the piece runs down from it (-Z) to the
tool or hose end; the tool half's spigot stands up (+Z). Pieces come out the way they print.
"""

from __future__ import annotations

import math

from build123d import (Align, Axis, Box, Circle, Cylinder, Plane, Polygon, Pos, RegularPolygon, Rot, extrude, revolve)

BORE = 44.0            # the joint's bore, at its usual size
SPIGOT_R = 26.76       # the tool half's spigot, outside
SOCKET_R = 26.99       # and the hose half's socket, inside
SPIGOT_L = 25.65       # the spigot's straight part; then it tapers in to the bore
TIP_L = 9.98           # as far as leaves a 0.8 mm edge
TIP_R = 22.8
SOCKET_L = 25.4        # the socket's straight part, then a cone in to the bore
SOCKET_CONE = 12.7
BODY_R = 31.87         # the ring behind the face, between the lobes
LOBE_R = 38.12         # and at a lobe
LOBE_W = 15.0
MAG_R = 32.44          # the magnets' circle
SKIN = 0.4             # plastic over a sealed magnet
MAG_EXTRA = 0.2        # a pocket is this much deeper than its magnet
MIN_ = (Align.CENTER, Align.CENTER, Align.MIN)
MAX_ = (Align.CENTER, Align.CENTER, Align.MAX)

HALVES = ("tool half (goes on a tool)", "hose half (stays on the vacuum hose)")
OVER, INSIDE, BARB, R_OVER, R_INSIDE, THREAD, PLATE, BLANK = ENDS = (
    "slips over a round port", "slips inside a round port", "pushes inside a hose, with ridges", "slips over a rectangular port",
    "slips inside a rectangular port", "screws onto the bare hose", "flat plate to screw down", "closed off (a plug for a spare half)")
MAGNETS = ("sealed inside (pause the print)", "open pockets (glue them in)")
BENDS = {"straight": 0.0, "30° elbow": 30.0, "45° elbow": 45.0, "90° elbow": 90.0}
NUT_AF, NUT_T = 7.3, 3.4       # room for an M4 nut


class _Unsound(Exception):
    """The modeller's result wasn't one sound solid."""


def _rev(pts):
    return revolve(Plane.XZ * Polygon(*pts, align=None), Axis.Z)


def _tube_down(r0: float, r1: float, h: float):
    """A solid cone or cylinder from z = 0 down h, radius r0 at the top and r1 at the bottom."""
    return _rev([(0, 0), (r0, 0), (r1, -h), (0, -h)])


def _connector(half=HALVES[0], end=OVER, size=61.3, size2=30.0, fit=0.4, length=25.0, wall=4.0, clamp=True, taper=0.0, bend="straight",
                   thread_d=44.5, thread_pitch=6.0, thread_depth=3.6, thread_hand="left", plate_d=104.0, plate_holes=4, screw_d=4.5,
                   magnets=MAGNETS[0], mag_d=8.0, mag_t=6.0, joint_bore=BORE, _nudge=0.0):
    """The connector itself; see dust_connector. The hose half stays on your vacuum hose, each tool gets its own tool half, and
    magnets snap them together. Pick a starting point, then set the port to what your calipers say. At a 44 mm
    joint bore they go with the magnetic connectors you already have."""
    from .useful import _out, _rng
    if half not in HALVES:
        raise ValueError(f"which half: {', '.join(HALVES)}")
    if end not in ENDS:
        raise ValueError(f"the other end: {', '.join(ENDS)}")
    if magnets not in MAGNETS:
        raise ValueError(f"magnets: {', '.join(MAGNETS)}")
    if bend not in BENDS:
        raise ValueError(f"shape: {', '.join(BENDS)}")
    if thread_hand not in ("left", "right"):
        raise ValueError("thread: left or right")
    S, S2, f, ln, w, tp = (float(v) for v in (size, size2, fit, length, wall, taper))
    ang, bore, md, mt = BENDS[bend], float(joint_bore), float(mag_d), float(mag_t)
    _rng("fit", f, 0, 2); _rng("length of the end", ln, 8, 100); _rng("wall", w, 2, 8); _rng("taper", tp, 0, 3)
    _rng("joint bore", bore, 30, 105); _rng("magnet diameter", md, 4, 9); _rng("magnet thickness", mt, 1.5, 10)
    rect = end in (R_OVER, R_INSIDE)
    if end in (OVER, INSIDE, BARB):
        _rng("port or hose diameter", S, 15, 200)
    if rect:
        _rng("port length", S, 12, 200); _rng("port width", S2, 12, 200)
    if end == PLATE:
        _rng("opening", S, 15, 200); _rng("plate", float(plate_d), 40, 280); _rng("screw hole", float(screw_d), 2.5, 8); _rng("screw holes", int(plate_holes), 0, 12, "")
    tool = half == HALVES[0]
    if end == BLANK:
        ang = 0.0
    grow = (bore - BORE) / 2                       # a bigger or smaller joint: every radius moves by this
    rb, body_r, lobe_r, mag_r = bore / 2, BODY_R + grow, LOBE_R + grow, MAG_R + grow
    n_mag = max(4, round(mag_r / MAG_R * 6))
    sealed = magnets == MAGNETS[0]
    mag_top = -SKIN if sealed else 0.0
    collar = max(6.0, (SKIN if sealed else 0.0) + mt + MAG_EXTRA + 1.4)
    notes, checks = [], []

    # ----- What the tool end needs: its inside and outside where it starts -----
    tdepth, tpitch = float(thread_depth), float(thread_pitch)
    if end == OVER:
        e_in, e_out = (S + f) / 2, (S + f) / 2 + w
    elif end == INSIDE:
        e_out = (S - f) / 2
        e_in = e_out - w
    elif end == BARB:
        e_out = S / 2
        e_in = e_out - min(w, 3.0)
    elif end == THREAD:
        _rng("hose over its ridges", float(thread_d), 15, 150); _rng("ridge to ridge", tpitch, 2, 25)
        _rng("ridge height", tdepth, 0.8, min(8.0, tpitch * 0.65, float(thread_d) / 6))
        e_in = (float(thread_d) + f) / 2
        e_out = e_in + min(w, 3.0)
    elif end == PLATE:
        e_in, e_out = S / 2, S / 2 + w
    elif rect:
        grow_o = f + 2 * w if end == R_OVER else -f
        o1, o2 = S + grow_o, S2 + grow_o
        i1, i2 = o1 - 2 * w, o2 - 2 * w
        if min(i1, i2) < 6:
            raise ValueError("that rectangular port leaves no room inside for the air: a thinner wall, or a bigger port")
        e_in, e_out = math.hypot(i1, i2) / 2 - 0.8, math.hypot(o1, o2) / 2 - 1.2          # to the rounded corners
        r_flat = min(o1, o2) / 2
    else:
        e_in, e_out = rb, body_r
    if e_in < 5:
        raise ValueError("the port is too small for this wall: a thinner wall, or a bigger port")

    # ----- The joint -----
    outs, ins = [], []                             # solids to add, then to take away
    if tool:
        base_z, base_ro = collar, body_r
        top = SPIGOT_L + TIP_L
        spigot = _rev([(0, -0.5), (SPIGOT_R + grow, -0.5), (SPIGOT_R + grow, SPIGOT_L), (TIP_R + grow, top), (0, top)])
        outs += [spigot, _tube_down(body_r, body_r, collar)]
        ins.append(_rev([(0, -collar), (rb, -collar), (rb, top + 1), (0, top + 1)]) if end != BLANK
                   else _rev([(0, -collar + 1.5), (rb, -collar + 1.5), (rb, top + 1), (0, top + 1)]))
    else:
        base_z, base_ro = SOCKET_L + SOCKET_CONE, rb + max(w, 4.0)
        top = 0.0
        outs.append(_rev([(0, 0), (body_r, 0), (body_r, -SOCKET_L + 1), (base_ro, -base_z), (0, -base_z)]))
        sr = SOCKET_R + grow
        ins.append(_rev([(0, 1), (sr, 1), (sr, -SOCKET_L), (rb, -base_z), (0, -base_z)]) if end != BLANK
                   else _rev([(0, 1), (sr, 1), (sr, -SOCKET_L), (rb, -base_z), (0, -base_z)]))

    # ----- From the joint to the tool end: an elbow if asked, then a change of size -----
    loc = Pos(0, 0, -base_z)                       # where the next piece starts, and which way it points
    cur_o = base_ro
    if ang:
        pipe = rb + max(w, 3.0)
        if tool:
            t0 = max(12.0, 1.05 * (lobe_r - pipe))
            outs.append(loc * _tube_down(cur_o, pipe, t0)); ins.append(loc * Pos(0, 0, 0.01) * _tube_down(rb, rb, t0 + 0.02))
            lobe_end = (pipe - 0.4, base_z + t0)
            loc = loc * Pos(0, 0, -t0)
        else:
            pipe = cur_o
        R_b = pipe + 7.0
        turn = Axis((R_b, 0, 0), (0, -1, 0))
        outs.append(loc * revolve(Circle(pipe + 0.02), turn, ang)); ins.append(loc * revolve(Circle(rb + 0.02), turn, ang))
        loc = loc * Pos(R_b, 0, 0) * Rot(0, -ang, 0) * Pos(-R_b, 0, 0)
        cur_o = pipe
    if end == BLANK:
        T = 0.0
        if not tool:
            outs.append(loc * _tube_down(cur_o, cur_o, 3.0)); T = 3.0
    else:
        reach = lobe_r if tool and not ang else cur_o
        small = r_flat if rect else e_out
        T = max(3.0, 1.15 * abs(e_out - cur_o), 1.15 * abs(e_in - rb), 1.15 * (reach - small), 1.15 * (cur_o - small))
        if tool and not ang:
            T = max(T, 15.0)
        T += _nudge
        lip = 1.5 if end in (OVER, R_OVER) else 0.0          # the bore closes in above the port, so it stops there
        if rect:
            outer = _duct(cur_o, _rect_pts(o1, o2, min(4.0, o1 / 4, o2 / 4)), T)
            inner = _duct(rb, _rect_pts(i1 - 2 * lip, i2 - 2 * lip, min(3.0, i1 / 5, i2 / 5)), T)
        else:
            outer = _tube_down(cur_o, e_out, T)
            neck = min(rb, e_in - lip) if lip and e_in - rb < 3 else e_in
            inner = _rev([(0, 0), (rb, 0), (neck, -T + (lip if neck < e_in else 0)), (e_in, -T), (0, -T)]) if neck < e_in else _tube_down(rb, e_in, T)
        outs.append(loc * outer); ins.append(loc * inner)
    if tool and not ang:
        lobe_end = (min(lobe_r, (r_flat if rect else e_out) - 0.4), base_z + max(T, 0.0)) if T else (lobe_r, base_z)
    elif not tool:
        lobe_end = (min(body_r - 1.0, lobe_r), max(collar + 1.05 * (lobe_r - body_r + 1), 22.0))
    loc = loc * Pos(0, 0, -T)

    # The lobes round the magnets, sloped away underneath so they print without supports.
    lobes = _rev([(0, 0), (lobe_r, 0), (lobe_r, -collar), (lobe_end[0], -lobe_end[1] - 0.001), (0, -lobe_end[1] - 0.001)])
    fan = None
    for k in range(n_mag):
        arm = Rot(0, 0, 90 + 360 * k / n_mag) * Pos(lobe_r / 2 + 3, 0, 1) * Box(lobe_r + 6, LOBE_W, lobe_end[1] + 5, align=MAX_)
        fan = arm if fan is None else fan + arm
    outs.append(lobes & fan)

    # ----- The tool end itself -----
    def ring(ri0, ro0, ri1, ro1, h):
        outs.append(loc * Pos(0, 0, 0.01) * _tube_down(ro0, ro1, h + 0.01))
        ins.append(loc * Pos(0, 0, 0.01) * _tube_down(ri0, ri1, h + 0.02))
    thread = None
    total = ln
    if end == OVER:
        ring((S + f - tp / 2) / 2, e_out, (S + f + tp / 2) / 2, e_out, ln)
        ins.append(loc * Pos(0, 0, -ln + 1.5) * _tube_down(e_in - 0.2, e_in + 1.5, 1.52))         # a lead-in
        what = f"slips {ln:g} mm over a Ø{S:g} mm port (its bore is {S + f:g} mm)"
        if clamp:
            ear_w, ear_h, ear_t, gap = 14.0, min(16.0, ln), 7.0, 3.2
            yb = e_out + 7.0
            outs.append(loc * Pos(0, 0, -ln) * Pos(0, e_out - 3.5, 0) * Box(2 * ear_t + gap, ear_w + 3.5, ear_h, align=(Align.CENTER, Align.MIN, Align.MIN)))
            ins.append(loc * Pos(0, 0, -ln - 1) * Box(gap, e_out + 30, ln + 1, align=(Align.CENTER, Align.MIN, Align.MIN)))
            ins.append(loc * Pos(0, 0, 0) * Pos(0, e_in - 3, 0) * Cylinder(3.0, e_out - e_in + 8, rotation=(-90, 0, 0), align=MIN_))   # so the split doesn't tear
            zb = -ln + ear_h / 2
            ins.append(loc * Pos(0, yb, zb) * Cylinder(2.2, 60, rotation=(0, 90, 0)))
            hexa = extrude(RegularPolygon(NUT_AF / 2, 6, major_radius=False), amount=20)
            ins.append(loc * Pos(gap / 2 + ear_t - NUT_T, yb, zb) * Rot(0, 90, 0) * hexa)
            what += ", split and pinched by an M4 x 20 screw and nut"
    elif end == INSIDE:
        ring(e_in, e_out, e_in - tp / 2, e_out - tp / 2, ln)
        what = f"slips {ln:g} mm inside a Ø{S:g} mm port (it is {S - f:g} mm outside" + (f", {tp:g} mm less at the tip)" if tp else ")")
    elif end == BARB:
        ring(e_in, e_out - 0.8, e_in, e_out - 0.8, ln)
        step = ln / 3
        for k in range(3):
            outs.append(loc * Pos(0, 0, -k * step) * _tube_down(e_out, e_out - 0.8, step * 0.9))
        what = f"pushes {ln:g} mm inside a Ø{S:g} mm hose, three ridges to grip it; add a hose clamp"
    elif rect:
        so, si = Polygon(*_rect_pts(o1, o2, min(4.0, o1 / 4, o2 / 4)), align=None), Polygon(*_rect_pts(i1, i2, min(3.0, i1 / 4, i2 / 4)), align=None)
        outs.append(loc * Pos(0, 0, -ln) * extrude(so, amount=ln + 0.01)); ins.append(loc * Pos(0, 0, -ln - 0.01) * extrude(si, amount=ln + 0.02))
        what = f"slips {ln:g} mm {'over' if end == R_OVER else 'inside'} a {S:g} x {S2:g} mm port ({f:g} mm of play each way)"
    elif end == THREAD:
        ring(e_in, e_out, e_in, e_out, ln)
        from bd_warehouse.thread import Thread
        thread = Thread(apex_radius=e_in - tdepth, apex_width=min(0.5, tpitch * 0.12), root_radius=e_in + 0.2, root_width=min(tpitch * 0.94, 0.5 + 2.2 * tdepth),
                        pitch=tpitch, length=max(tpitch * 1.2, ln - 1.0), hand=thread_hand, end_finishes=("fade", "fade"))
        thread = loc * Pos(0, 0, -ln + 0.5) * thread
        what = (f"screws onto a bare hose Ø{float(thread_d):g} mm over its ridges, {tpitch:g} mm from ridge to ridge, {thread_hand}-hand "
                f"({'counterclockwise' if thread_hand == 'left' else 'clockwise'} to tighten)")
    elif end == PLATE:
        total, pr, sd, nh = 5.0, float(plate_d) / 2, float(screw_d), int(plate_holes)
        circle = pr - sd - 2.5
        clear = max(e_out, lobe_r if not ang else 0.0) + sd + 0.8        # a screwdriver gets past the lobes
        if nh and circle < clear:
            raise ValueError(f"the plate has no room for its screws here: at least {math.ceil(2 * (clear + sd + 2.5))} mm across")
        ring(e_in, pr, e_in, pr, total)
        for k in range(nh):
            a = math.radians(360 * (k + 0.5) / nh)
            ins.append(loc * Pos(circle * math.cos(a), circle * math.sin(a), -total - 1) * Cylinder(sd / 2, total + 12, align=MIN_))
            ins.append(loc * Pos(circle * math.cos(a), circle * math.sin(a), 0) * Cylinder(sd + 0.3, 40 if not ang else T + 2, align=MIN_))        # room for the head
        what = f"a Ø{2 * pr:g} mm plate with a Ø{S:g} mm opening" + (f" and {nh} screw holes Ø{sd:g} mm on a {2 * circle:.1f} mm circle" if nh else "")
    else:
        total, what = 0.0, "closed off: a plug that keeps dust in (or out of) a spare half"

    body = outs[0].fuse(*outs[1:])
    body = body.cut(*ins)
    if thread is not None:
        body = body + thread

    # ----- Magnet pockets -----
    pr_, ph = (md + 0.13) / 2, mt + MAG_EXTRA
    pockets = [Pos(mag_r * math.cos(math.radians(90 + 360 * k / n_mag)), mag_r * math.sin(math.radians(90 + 360 * k / n_mag)), mag_top + (0 if sealed else 0.01))
               * Cylinder(pr_, ph, align=MAX_) for k in range(n_mag)]
    body = body.cut(*pockets)
    solids = [s for s in body.solids() if s.volume > 1.0]
    if len(solids) != 1 or not body.is_valid:
        fixed = body.clean()
        solids = [s for s in fixed.solids() if s.volume > 1.0]
        if len(solids) != 1 or not fixed.is_valid:
            raise _Unsound
        body = fixed

    if ang:
        # The elbow must leave the other half room to come on, and must not have cut into the joint itself.
        room = _rev([(SOCKET_R + grow, 0.05), (lobe_r + 0.5, 0.05), (lobe_r + 0.5, 40), (SOCKET_R + grow, 40)])
        hit = body & room
        face = _rev([(rb + 0.05, -0.1), (body_r - 0.1, -0.1), (body_r - 0.1, -2), (rb + 0.05, -2)]) if tool else \
            _rev([(SOCKET_R + grow + 0.05, -0.1), (body_r - 0.1, -0.1), (body_r - 0.1, -2), (SOCKET_R + grow + 0.05, -2)])
        left = body & face
        whole = face.cut(*pockets).volume
        if (hit is not None and sum(q.volume for q in hit.solids()) > 0.5) or left is None or sum(q.volume for q in left.solids()) < whole - 0.5:
            raise ValueError("at this bend the port end runs into the magnetic joint: a bigger bend angle, a smaller end or plate, or straight")

    # ----- Set down as it prints: a tool half on its port end, a hose half on its magnet face -----
    if tool:
        end_loc = loc * Pos(0, 0, -total)
        body = end_loc.inverse() * body
    else:
        body = Rot(180, 0, 0) * body
    bb = body.bounding_box()
    body = Pos(0, 0, -bb.min.Z) * body
    height = bb.size.Z

    rmin = min(rb, e_in - (tdepth if end == THREAD else 0)) if end != BLANK else 0.0
    if rect:
        rmin = min(rb, min(i1, i2) / 2)
    notes.append(f"{'tool' if tool else 'hose'} half of a magnetic dust connector: the other end {what}" if end not in (PLATE, BLANK)
                 else f"{'tool' if tool else 'hose'} half of a magnetic dust connector: {what}")
    if bore == BORE:
        notes.append("the joint is the usual size (44 mm bore), so it goes with the magnetic connectors you already have")
    else:
        notes.append(f"the joint has a {bore:g} mm bore: it only goes with halves made at the same bore")
    if sealed:
        # The layer the pockets are finished at, measured up from the bed.
        if tool and not ang:
            pause = (total + (base_z + T)) - SKIN
            notes.append(f"{n_mag} magnets Ø{md:g} x {mt:g} mm are sealed inside: add a pause at {pause:.1f} mm, drop them in, and carry on ({SKIN:g} mm of plastic goes over them)")
        elif not tool:
            notes.append(f"{n_mag} magnets Ø{md:g} x {mt:g} mm are sealed inside: add a pause at {SKIN + ph:.1f} mm, drop them in, and carry on")
        else:
            checks.append("an elbow lies at an angle as it prints, so the magnets can't be dropped in at a pause: choose open pockets and glue them in")
    else:
        notes.append(f"{n_mag} magnets Ø{md:g} x {mt:g} mm glue into the open pockets, flush with the face or just under it")
    notes.append("magnets: put the same pole outward on every tool half, and the other pole outward on the hose half. Before you glue or seal any, hold each one to the half you have "
                 "and mark the side it pulls")
    if ang:
        notes.append("print it standing on its " + ("port end" if tool else "magnet face") + " with tree supports under the bend and the ring; 4 walls")
    else:
        notes.append("print it as it stands, " + ("port end" if tool else "magnet face") + " on the bed, no supports; 4 walls. PETG or ABS takes a knock better than PLA")
    if end in (OVER, INSIDE, BARB) or rect:
        checks.append("ports are often tapered or out of round: measure yours with calipers in two directions, and print the fit test first")
    if end == THREAD:
        checks.append("the thread is cut to the hose's three measurements: print the fit test first and screw it on")
    if 0 < 2 * rmin < 30:
        checks.append(f"the narrowest place is {2 * rmin:.0f} mm: chips from a planer or jointer can clog there; fine for sanding dust")
    return _out(body, notes, checks, {"narrowest_bore": round(2 * rmin, 1), "joint_bore": bore, "magnets": n_mag, "height": round(height, 1),
                                      "end_outside": round(2 * e_out, 2) if not rect else None, "end_height": round(total, 2), "tool_half": tool})


def _rect_pts(a: float, b: float, r: float, n: int = 6) -> list:
    """A rounded rectangle's outline as points, counterclockwise."""
    out = []
    for q, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        for i in range(n + 1):
            t = math.radians(90 * q + 90 * i / n)
            out.append((sx * (a / 2 - r) + r * math.cos(t), sy * (b / 2 - r) + r * math.sin(t)))
    return out


def _duct(r: float, pts: list, h: float, n: int = 72):
    """A solid from a circle at z = 0 down to the outline `pts` at -h, as sheet-metal ducts go: the hull
    of the two, in flat facets. (A smooth loft here leaves faces that won't mesh.)"""
    import numpy as np
    from scipy.spatial import ConvexHull
    from build123d import Face, Shell, Solid, Vector, Wire
    ring = [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), 0.0) for k in range(n)]
    P = np.array(ring + [(x, y, -h) for x, y in pts])
    hull = ConvexHull(P)
    side = [t for t in hull.simplices if not (all(i < n for i in t) or all(i >= n for i in t))]
    face = lambda q: Face(Wire.make_polygon([Vector(*v) for v in q], close=True))      # noqa: E731
    faces = [face(P[t]) for t in side] + [face(P[:n]), face(P[n:])]
    return Solid(Shell(faces))


def dust_connector(half=HALVES[0], end=OVER, size=61.3, size2=30.0, fit=0.4, length=25.0, wall=4.0, clamp=True, taper=0.0, bend="straight",
                   thread_d=44.5, thread_pitch=6.0, thread_depth=3.6, thread_hand="left", plate_d=104.0, plate_holes=4, screw_d=4.5,
                   magnets=MAGNETS[0], mag_d=8.0, mag_t=6.0, joint_bore=BORE):
    """Magnetic dust connectors: the hose half stays on your vacuum hose, each tool gets its own tool half, and
    magnets snap them together. Pick a starting point, then set the port to what your calipers say. At a 44 mm
    joint bore they go with the magnetic connectors you already have."""
    given = dict(locals())
    # Now and then two surfaces lie so close that the modeller trips: a hair more length between the ends clears it.
    for nudge in (0.0, 0.37, 1.1, 2.3):
        try:
            return _connector(**given, _nudge=nudge)
        except ValueError:
            raise
        except Exception:                          # noqa: S112  the modeller's own errors, or an unsound result: try the next
            continue
    raise ValueError("the modeller couldn't build this shape: try a slightly different length, wall or bend")


def fit_region(p: dict, r: dict):
    """Where the fit test cuts: a short ring of the end that has to fit. (x, y, radius, z from, z to)."""
    if p["end"] in (PLATE, BLANK):
        raise ValueError("this end has nothing to try the fit of: the fit test is for ends that go on a port or a hose")
    h = 6.0 if p["end"] != THREAD else 2.5 * float(p["thread_pitch"])
    rad = (r["info"]["end_outside"] or 2 * math.hypot(float(p["size"]), float(p["size2"])) / 2 + 40) / 2 + 0.2
    if r["info"]["tool_half"]:
        return (0, 0, rad, None, h)
    if BENDS[p["bend"]]:
        raise ValueError("fit test: set the shape to straight first (the end is the same)")
    return (0, 0, rad, r["size"][2] - h, h)


# Starting points: what each fills in. The first four are the sizes of connectors already in use.
PRESETS = {
    "Hose half (threads onto the hose)": {"half": HALVES[1], "end": THREAD, "thread_d": 44.5, "fit": 0.5, "thread_pitch": 6.0, "thread_depth": 3.6, "thread_hand": "left",
                                            "length": 40.0, "wall": 3.0, "bend": "straight"},
    "Belt sander": {"half": HALVES[0], "end": OVER, "size": 61.3, "fit": 0.4, "length": 25.0, "wall": 4.5, "clamp": True, "taper": 0.0, "bend": "straight"},
    "Table saw": {"half": HALVES[0], "end": OVER, "size": 63.6, "fit": 0.4, "length": 25.0, "wall": 4.5, "clamp": True, "taper": 0.0, "bend": "straight"},
    "Planer (4 in)": {"half": HALVES[0], "end": OVER, "size": 100.4, "fit": 0.4, "length": 25.0, "wall": 4.5, "clamp": False, "taper": 0.0, "bend": "straight"},
    "Tool with a 2-1/2 in port (goes over it)": {"half": HALVES[0], "end": OVER, "size": 63.5, "fit": 0.4, "length": 25.0, "wall": 4.0, "clamp": True, "taper": 0.0, "bend": "straight"},
    "Tool with a 2-1/2 in port (goes inside it)": {"half": HALVES[0], "end": INSIDE, "size": 57.2, "fit": 0.3, "length": 30.0, "wall": 3.0, "taper": 0.6, "bend": "straight"},
    "Sander or small tool, 35 mm port": {"half": HALVES[0], "end": OVER, "size": 35.0, "fit": 0.3, "length": 25.0, "wall": 3.0, "clamp": True, "taper": 0.0, "bend": "straight"},
    "Rectangular port": {"half": HALVES[0], "end": R_OVER, "size": 60.0, "size2": 30.0, "fit": 0.5, "length": 25.0, "wall": 3.0, "bend": "straight"},
    "Router table, shop-made hood or box": {"half": HALVES[0], "end": PLATE, "size": 44.0, "plate_d": 104.0, "plate_holes": 4, "screw_d": 4.5, "wall": 4.0, "bend": "straight"},
    "Plug for a spare hose half": {"half": HALVES[0], "end": BLANK, "bend": "straight"},
}
KINDS = {"dust_connector": (dust_connector, "Magnetic dust connector", {
    "half": HALVES[0], "end": OVER, "size": 61.3, "size2": 30.0, "fit": 0.4, "length": 25.0, "wall": 4.0, "clamp": True, "taper": 0.0,
    "thread_d": 44.5, "thread_pitch": 6.0, "thread_depth": 3.6, "thread_hand": "left", "plate_d": 104.0, "plate_holes": 4, "screw_d": 4.5,
    "bend": "straight", "magnets": MAGNETS[0], "mag_d": 8.0, "mag_t": 6.0, "joint_bore": BORE})}
_K = "dust_connector"
KIND_LABELS = {
    (_K, "half"): ("Which half", "select"), (_K, "end"): ("The other end", "select"), (_K, "size"): ("Port size (diameter, or the long side)", "len"),
    (_K, "size2"): ("Port short side", "len"), (_K, "fit"): ("Fit: play on the diameter", "len"), (_K, "length"): ("How far it goes on", "len"),
    (_K, "wall"): ("Wall", "len"), (_K, "clamp"): ("Split, with an M4 pinch screw", "bool"), (_K, "taper"): ("Taper on the diameter (0: straight)", "len"),
    (_K, "bend"): ("Shape", "select"), (_K, "thread_d"): ("Hose diameter over its ridges", "len"), (_K, "thread_pitch"): ("Ridge to ridge", "len"),
    (_K, "thread_depth"): ("How far the ridges stand up", "len"), (_K, "thread_hand"): ("Thread winds", "select"), (_K, "plate_d"): ("Plate diameter", "len"),
    (_K, "plate_holes"): ("Screw holes", "num"), (_K, "screw_d"): ("Screw hole", "len"), (_K, "magnets"): ("Magnets", "select"),
    (_K, "mag_d"): ("Magnet diameter", "len"), (_K, "mag_t"): ("Magnet thickness", "len"), (_K, "joint_bore"): ("Joint bore (44 matches the ones you have)", "len"),
}
CHOICES = {(_K, "half"): list(HALVES), (_K, "end"): list(ENDS), (_K, "magnets"): list(MAGNETS), (_K, "bend"): list(BENDS), (_K, "thread_hand"): ["left", "right"]}
# A setting shows only when another has one of these values.
WHEN = {(_K, k): {"end": v} for k, v in {
    "size": [OVER, INSIDE, BARB, R_OVER, R_INSIDE, PLATE], "size2": [R_OVER, R_INSIDE], "fit": [OVER, INSIDE, R_OVER, R_INSIDE, THREAD],
    "length": [OVER, INSIDE, BARB, R_OVER, R_INSIDE, THREAD], "wall": [e for e in ENDS if e != BLANK], "clamp": [OVER], "taper": [OVER, INSIDE],
    "thread_d": [THREAD], "thread_pitch": [THREAD], "thread_depth": [THREAD], "thread_hand": [THREAD],
    "plate_d": [PLATE], "plate_holes": [PLATE], "screw_d": [PLATE], "bend": [e for e in ENDS if e != BLANK]}.items()}
WORDS = {_K: "magnetic magnet dust collection extractor vacuum shop vac hose quick change connect coupler adapter port table saw planer belt sander router miter saw"}
