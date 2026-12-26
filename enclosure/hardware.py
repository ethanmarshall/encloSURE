"""Parametric hardware: screws, nuts, washers, spacers, springs and clips.

Each part comes in two modes:

- reference: the standard part at its standard size (ISO or ASME, from bd_warehouse's tables), to
  drop into an assembly. Threads are plain cylinders unless asked for, so assemblies stay fast.
- print: the same part made to be 3D printed. Threads are always modelled, with `clearance`
  taken off external threads and added to internal ones (radially); holes grow by the same amount.

`make(kind, **params)` returns {"shape", "notes", "checks", "info", "buy"}; `KINDS` lists the
kinds, their settings and defaults.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

from build123d import (Align, Axis, Box, Cylinder, Edge, Location, Plane, Polygon, Pos, RegularPolygon, Rot,
                       Spline, Text, Torus, Wire, Circle, chamfer, extrude, fillet, sweep)

from .box import RAIL_T, RAIL_W, SCREWS, din_clip

# Materials for springs: shear modulus G and Young's modulus E in MPa, and the ultimate tensile
# strength fit Sut = A / d^m (MPa, d in mm), from Shigley's Mechanical Engineering Design, table 10-4/10-5.
WIRE = {
    "music": {"G": 81_700, "E": 203_400, "A": 2211, "m": 0.145, "name": "music wire (ASTM A228)"},
    "stainless": {"G": 69_600, "E": 193_000, "A": 1867, "m": 0.146, "name": "302 stainless (ASTM A313)"},
    "hard-drawn": {"G": 80_000, "E": 198_600, "A": 1783, "m": 0.190, "name": "hard-drawn steel (ASTM A227)"},
}
# Printed plastics: rough moduli for a 3D printed part (MPa), and a strain we'd let a snap beam
# reach once. These are rules of thumb, not datasheet figures: print the fit test and adjust.
PLASTIC = {"PLA": {"E": 3500, "strain": 0.015}, "PETG": {"E": 2100, "strain": 0.025},
           "ABS": {"E": 2200, "strain": 0.025}, "nylon": {"E": 1400, "strain": 0.04}}

SCREW_TYPES = {
    "socket": ("SocketHeadCapScrew", {"metric": "iso4762", "inch": "asme_b18.3"}, "socket head cap screw"),
    "button": ("ButtonHeadScrew", {"metric": "iso7380_1"}, "button head screw"),
    "flat": ("CounterSunkScrew", {"metric": "iso10642"}, "flat (countersunk) socket screw"),
    "hex": ("HexHeadScrew", {"metric": "iso4017"}, "hex head bolt, fully threaded"),
    "pan": ("PanHeadScrew", {"metric": "iso14583", "inch": "asme_b_18.6.3"}, "pan head screw"),
    "set": ("SetScrew", {"metric": "iso4026"}, "set screw"),
}
NUT_TYPES = {
    "hex": ("HexNut", {"metric": "iso4032"}, "hex nut"),
    "thin": ("HexNut", {"metric": "iso4035"}, "thin hex nut"),
    "square": ("SquareNut", {"metric": "din557"}, "square nut"),
    "flange": ("HexNutWithFlange", {"metric": "din1665"}, "flange nut"),
    "cap": ("DomedCapNut", {"metric": "din1587"}, "domed cap nut"),
}
WASHER_TYPES = {"plain": ("PlainWasher", "iso7089", "plain washer"),
                "small": ("PlainWasher", "iso7092", "small washer"),
                "large": ("PlainWasher", "iso7093", "large (fender) washer"),
                "heavy": ("PlainWasher", "iso7094", "heavy washer")}


def _fastener():
    import warnings
    warnings.filterwarnings("ignore")
    import bd_warehouse.fastener as f
    return f


def thread_size(size: str) -> tuple[str, float, float, str]:
    """(table size, major diameter mm, pitch mm, system) from M3, M3-0.5, #4-40, 1/4-20 or 1/4-28."""
    s = size.strip().replace(" ", "")
    m = re.fullmatch(r"[Mm](\d+(?:\.\d+)?)(?:[-x](\d+(?:\.\d+)?))?", s)
    if m:
        d = float(m.group(1))
        pitch = float(m.group(2)) if m.group(2) else COARSE.get(d)
        if pitch is None:
            raise ValueError(f"{size}: give the pitch too, like M{d:g}-1")
        return f"M{d:g}-{pitch:g}", d, pitch, "metric"
    m = re.fullmatch(r"(#\d+|\d+/\d+|\d+(?:\.\d+)?)-(\d+)", s)
    if m:
        body, tpi = m.group(1), int(m.group(2))
        if body.startswith("#"):
            d_in = 0.060 + 0.013 * int(body[1:])  # ASME B1.1 numbered sizes
        else:
            d_in = float(Fraction(body))
        return f"{body}-{tpi}", d_in * 25.4, 25.4 / tpi, "inch"
    raise ValueError(f"size {size!r}: write it like M3, M3-0.5, #4-40 or 1/4-20")


# ISO 261 coarse pitches.
COARSE = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 3.5: 0.6, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75,
          14: 2.0, 16: 2.0, 20: 2.5, 24: 3.0}


def _table(cls, ftype: str, size: str, d: float):
    """The size name bd_warehouse's table uses for this thread, or an error listing what it has."""
    sizes = cls.sizes(ftype)
    if size in sizes:
        return size
    short = [s for s in sizes if s.split("-")[0] == size.split("-")[0]]
    if short:
        return short[0]
    raise ValueError(f"{size} is not in the {ftype} table; it has {', '.join(sizes[:24])}")


def _thread(d, pitch, length, external, clearance, finishes):
    from bd_warehouse.thread import IsoThread
    return IsoThread(d, pitch, length, external=external, end_finishes=finishes,
                     manufacturing_compensation=clearance)


def _printed_thread_checks(d, pitch, checks):
    if d < 6:
        checks.append(f"printed threads under M6 come out rough on most FDM printers (this is {d:g} mm); "
                      "for small sizes a heat-set insert or a tapped hole is more reliable")
    if pitch < 0.8:
        checks.append(f"a {pitch:g} mm pitch is fine for a printer; a coarser pitch prints cleaner if this "
                      "doesn't have to mate with bought hardware")


def screw(size="M3", length=10.0, type="socket", mode="reference", threads=False, clearance=0.2, pitch=None):
    """A screw, its head above z = 0 and its shank down to -length."""
    f = _fastener()
    tsize, d, p, system = thread_size(size)
    if pitch:
        p = float(pitch)
    if type not in SCREW_TYPES:
        raise ValueError(f"screw type: one of {', '.join(SCREW_TYPES)}")
    cls_name, tables, label = SCREW_TYPES[type]
    if system not in tables:
        raise ValueError(f"{label}: {'metric' if system == 'inch' else 'inch'} sizes only")
    if not 1 <= length <= 300:
        raise ValueError("length: 1 to 300 mm")
    cls = getattr(f, cls_name)
    name = _table(cls, tables[system], tsize, d)
    notes, checks = [], []
    if mode == "reference":
        shape = cls(name, length, tables[system], simple=not threads)
        notes.append(f"{label} {name} x {length:g} mm, {tables[system].upper()}" + ("" if threads else ", threads shown plain"))
        return {"shape": shape, "notes": notes, "checks": checks,
                "info": {"major_d": d, "pitch": p, "length": length, "standard": tables[system]},
                "buy": f"{name} x {length:g} {label}"}
    # Printing: the standard head, a core and a thread made smaller by the clearance.
    plain = cls(name, length, tables[system], simple=True)
    head = plain & Box(60, 60, 60, align=(Align.CENTER, Align.CENTER, Align.MIN))
    th = _thread(d, p, length, True, clearance, ("chamfer", "square"))
    core = Cylinder(th.root_radius + 0.01, length, align=(Align.CENTER, Align.CENTER, Align.MIN))
    shank = Pos(0, 0, -length) * (core + th)
    shape = head + shank if head.volume > 0 else shank
    _printed_thread_checks(d, p, checks)
    notes.append(f"printed {label} {d:g} mm x {p:g} mm pitch x {length:g} mm, threads {clearance:g} mm undersize (radial); "
                 "print it standing on its head, with a brim for long ones")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"major_d": d, "pitch": p, "length": length, "clearance": clearance}, "buy": None}


def nut(size="M3", type="hex", mode="reference", threads=False, clearance=0.2, pitch=None):
    """A nut on z = 0, its axis along Z."""
    f = _fastener()
    tsize, d, p, system = thread_size(size)
    if pitch:
        p = float(pitch)
    if type not in NUT_TYPES:
        raise ValueError(f"nut type: one of {', '.join(NUT_TYPES)}")
    cls_name, tables, label = NUT_TYPES[type]
    notes, checks = [], []
    if system == "inch":
        # bd_warehouse has metric nuts only: an ASME B18.2.2 hex nut from its formulas.
        if type != "hex":
            raise ValueError("inch nuts: hex only")
        af, h = _inch_nut(d / 25.4)
        body = extrude(RegularPolygon(af * 25.4 / 2, 6, major_radius=False), amount=h * 25.4)
        height = h * 25.4
        if mode == "reference" and not threads:
            shape = body - Cylinder(d / 2, height * 3)
            notes.append(f"hex nut {tsize}: {af:.4g} in across flats, {h:.4g} in thick (ASME B18.2.2 / B18.6.3)")
            return {"shape": shape, "notes": notes, "checks": checks,
                    "info": {"major_d": d, "pitch": p, "height": height}, "buy": f"{tsize} hex nut"}
        plain = body
    else:
        cls = getattr(f, cls_name)
        name = _table(cls, tables["metric"], tsize, d)
        if mode == "reference":
            shape = cls(name, tables["metric"], simple=not threads)
            notes.append(f"{label} {name}, {tables['metric'].upper()}" + ("" if threads else ", threads shown plain"))
            return {"shape": shape, "notes": notes, "checks": checks,
                    "info": {"major_d": d, "pitch": p, "height": shape.bounding_box().size.Z, "standard": tables["metric"]},
                    "buy": f"{name} {label}"}
        plain = cls(name, tables["metric"], simple=True)
    bb = plain.bounding_box()
    plain = Pos(0, 0, -bb.min.Z) * plain
    height = bb.size.Z
    th = _thread(d, p, height, False, clearance, ("fade", "fade"))
    shape = (plain - Cylinder(d / 2 + clearance + 0.02, height * 3)) + th
    if mode == "print":
        _printed_thread_checks(d, p, checks)
        notes.append(f"printed {label} {d:g} mm x {p:g} mm pitch, thread {clearance:g} mm oversize (radial); print it flat")
    else:
        notes.append(f"{label} {tsize} with modelled threads")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"major_d": d, "pitch": p, "height": round(height, 3)}, "buy": None if mode == "print" else f"{tsize} {label}"}


def _inch_nut(d_in: float) -> tuple[float, float]:
    """Hex nut across flats and thickness, inches: ASME B18.6.3 machine screw nuts (#0 to #12) and
    ASME B18.2.2 hex nuts (1/4 to 3/4)."""
    table = {0.060: (5 / 32, 3 / 64), 0.086: (3 / 16, 1 / 16), 0.112: (1 / 4, 3 / 32), 0.125: (5 / 16, 7 / 64),
             0.138: (5 / 16, 7 / 64), 0.164: (11 / 32, 1 / 8), 0.190: (3 / 8, 1 / 8), 0.216: (7 / 16, 5 / 32),
             0.250: (7 / 16, 7 / 32), 0.3125: (1 / 2, 17 / 64), 0.375: (9 / 16, 21 / 64), 0.4375: (11 / 16, 3 / 8),
             0.500: (3 / 4, 7 / 16), 0.625: (15 / 16, 35 / 64), 0.750: (9 / 8, 41 / 64)}
    for k, v in table.items():
        if abs(k - d_in) < 0.002:
            return v
    raise ValueError("inch nut: #0, #2, #4, #5, #6, #8, #10, #12, or 1/4, 5/16, 3/8, 7/16, 1/2, 5/8, 3/4")


def washer(size="M3", type="plain", mode="reference", clearance=0.2, id=None, od=None, thickness=None):
    """A washer on z = 0. A standard size, or any id/od/thickness."""
    notes, checks = [], []
    if id and od and thickness:
        idd, odd, t = float(id), float(od), float(thickness)
        if not 0 < idd < odd or t <= 0:
            raise ValueError("washer: 0 < id < od, thickness above 0")
        label, std = f"washer {idd:g} x {odd:g} x {t:g} mm", None
    else:
        f = _fastener()
        if type not in WASHER_TYPES:
            raise ValueError(f"washer type: one of {', '.join(WASHER_TYPES)}")
        cls_name, table, label = WASHER_TYPES[type]
        cls = getattr(f, cls_name)
        name = size.split("-")[0]
        if name not in cls.sizes(table):
            raise ValueError(f"{name} {label}: the {table} table has {', '.join(cls.sizes(table))}; or give id, od and thickness")
        ref = cls(name, table)
        bb = ref.bounding_box()
        odd, t = bb.size.X, bb.size.Z
        # The inner diameter: the hole's circular edge on the top face.
        top = ref.faces().sort_by(Axis.Z)[-1]
        idd = min(w.bounding_box().size.X for w in top.inner_wires()) if top.inner_wires() else 0.0
        std = table
        label = f"{label} {name} ({table.upper()})"
        if mode == "reference":
            notes.append(f"{label}: {idd:g} x {odd:g} x {t:g} mm")
            return {"shape": Pos(0, 0, -bb.min.Z) * ref, "notes": notes, "checks": checks,
                    "info": {"id": round(idd, 3), "od": round(odd, 3), "thickness": round(t, 3), "standard": std},
                    "buy": f"{name} {WASHER_TYPES[type][2]}"}
    hole = idd + (2 * clearance if mode == "print" else 0.0)
    shape = Cylinder(odd / 2, t, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(hole / 2, t * 3)
    notes.append(f"{label}" + (f", hole {hole:g} mm for printing" if mode == "print" else ""))
    if mode == "print" and t < 0.8:
        checks.append(f"a {t:g} mm washer is only a few layers: print it at 0.1 mm layers, or make it thicker")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"id": round(hole, 3), "od": odd, "thickness": t}, "buy": None if mode == "print" else label}


def spacer(size="M3", length=10.0, shape="hex", bore="clearance", mode="reference", clearance=0.2, od=None):
    """A spacer or standoff on z = 0: round or hex, its bore a clearance hole, a thread
    (female both ends), or a heat-set insert pocket at each end."""
    _, d, p, system = thread_size(size)
    if not 1 <= length <= 200:
        raise ValueError("length: 1 to 200 mm")
    notes, checks = [], []
    key = f"M{d:g}" if system == "metric" else None
    # Across flats (hex) or diameter (round): common stock sizes; give od to change it.
    af = float(od) if od else {2: 4.0, 2.5: 5.0, 3: 5.5, 4: 7.0, 5: 8.0, 6: 10.0}.get(d, round(d * 1.8 * 2) / 2)
    if shape == "hex":
        body = extrude(RegularPolygon(af / 2, 6, major_radius=False), amount=length)
    elif shape == "round":
        body = Cylinder(af / 2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))
    else:
        raise ValueError("spacer shape: hex or round")
    c = clearance if mode == "print" else 0.0
    if bore == "clearance":
        hole = (SCREWS[key][0] if key in SCREWS else d * 1.1) + 2 * c
        body -= Cylinder(hole / 2, length * 3)
        what = f"clearance hole Ø{hole:g}"
    elif bore == "thread":
        th_len = min(length / 2, 2.5 * d)
        body -= Cylinder(d / 2 + c + 0.02, length * 3)
        for z0, fin in ((0.0, ("fade", "square")), (length - th_len, ("square", "fade"))):
            body += Pos(0, 0, z0) * _thread(d, p, th_len, False, c, fin)
        what = f"threaded {d:g} x {p:g} both ends, {th_len:g} mm deep"
        if mode == "print":
            _printed_thread_checks(d, p, checks)
    elif bore == "insert":
        if key not in SCREWS:
            raise ValueError("insert pockets: M2 to M5")
        _, pilot, insert_d, depth, _ = SCREWS[key]
        body -= Cylinder(SCREWS[key][0] / 2, length * 3)
        for z in (0.0, length):
            body -= Pos(0, 0, z) * Cylinder(insert_d / 2, 2 * (depth + 0.5))
        what = f"heat-set insert pockets Ø{insert_d:g} x {depth + 0.5:g} both ends"
        if length < 2 * (depth + 0.5) + 1:
            checks.append("the two insert pockets meet in the middle: make it longer")
    else:
        raise ValueError("spacer bore: clearance, thread or insert")
    notes.append(f"{shape} spacer {af:g} mm {'across flats' if shape == 'hex' else 'across'} x {length:g} mm, {what}")
    if af - (d + 2 * c) < 1.6:
        checks.append("under 0.8 mm of wall round the bore: give it a bigger od")
    if mode == "print":
        buy = None
    elif bore == "thread":
        buy = f"{key or size} {shape} standoff {length:g} mm, female-female"
    else:
        buy = f"{shape} spacer {af:g} x {length:g} mm for {key or size}"
    return {"shape": body, "notes": notes, "checks": checks, "info": {"od": af, "length": length, "bore": bore}, "buy": buy}


def heat_set_insert(size="M3", maker="CNCKitchen"):
    """A heat-set insert, reference only (bd_warehouse's tables of several makers' inserts)."""
    f = _fastener()
    tsize, d, p, system = thread_size(size)
    if maker not in f.HeatSetNut.types():
        raise ValueError(f"insert maker: one of {', '.join(sorted(f.HeatSetNut.types()))}")
    sizes = [s for s in f.HeatSetNut.sizes(maker) if s.startswith(f"M{d:g}-")]
    if not sizes:
        raise ValueError(f"{maker} has no M{d:g} insert; it has {', '.join(f.HeatSetNut.sizes(maker))}")
    shape = f.HeatSetNut(sizes[0], maker, simple=True)
    bb = shape.bounding_box()
    return {"shape": Pos(0, 0, -bb.min.Z) * shape, "notes": [f"{maker} heat-set insert {sizes[0]}"], "checks": [],
            "info": {"size": sizes[0], "length": round(bb.size.Z, 3), "od": round(bb.size.X, 3)},
            "buy": f"{sizes[0]} heat-set insert ({maker})"}


# ---------- Springs ----------

def _coil(D: float, d: float, z_of, turns: float, steps_per_turn: int = 24):
    """Sweep the wire along a coil of mean diameter D whose height after t turns is z_of(t)."""
    n = max(int(turns * steps_per_turn), 8)
    pts = [(D / 2 * math.cos(2 * math.pi * turns * i / n), D / 2 * math.sin(2 * math.pi * turns * i / n),
            z_of(turns * i / n)) for i in range(n + 1)]
    path = Wire([Spline(*pts)])
    prof = Plane(origin=path @ 0, z_dir=path % 0) * Circle(d / 2)
    return sweep(prof, path, is_frenet=True), pts


def _wire_strength(d, wire):
    w = WIRE[wire]
    return w["A"] / d ** w["m"]


def _wahl(C):
    return (4 * C - 1) / (4 * C - 4) + 0.615 / C


def compression_spring(d=1.0, od=10.0, free_length=20.0, coils=8.0, wire="music", ends="closed-ground",
                       working_length=None, mode="reference", material="PETG"):
    """A compression spring standing on z = 0. *coils* is the total coil count; closed ends have
    one dead coil each. Rate, solid height and stress from Shigley ch. 10."""
    D = od - d
    C = D / d
    notes, checks = [], []
    if C < 3 or C > 16:
        checks.append(f"spring index D/d = {C:.1f}: 4 to 12 is easy to wind and works well; outside 3 to 16 it is hard to make")
    closed = ends in ("closed", "closed-ground")
    ground = ends == "closed-ground"
    na = coils - (2 if closed else 0)
    if na < 1:
        raise ValueError("coils: at least 3 with closed ends")
    solid = (coils if ground else coils + 1) * d
    if free_length <= solid + d:
        raise ValueError(f"free length {free_length:g} mm is at or under the solid height ({solid:.2f} mm): fewer coils or longer")
    # Coil path: dead coils at pitch d, active coils at the pitch that fills the free length.
    g = 0.5 * d if ground else 0.0  # ground ends: the wire's centre starts half a wire below the flat
    z0 = d / 2 - g
    z1 = free_length - d / 2 + g
    dead = 1.0 if closed else 0.0
    p_active = (z1 - z0 - 2 * dead * d) / na

    def z_of(t):
        if t <= dead:
            return z0 + d * t
        if t >= coils - dead:
            return z1 - d * (coils - t)
        return z0 + dead * d + p_active * (t - dead)

    body, _ = _coil(D, d, z_of, coils)
    if ground:
        body = body & Box(od * 2, od * 2, free_length, align=(Align.CENTER, Align.CENTER, Align.MIN))
    if mode == "print":
        E = PLASTIC[material]["E"]
        G = E / (2 * 1.35)
        mat = f"printed {material} (rough)"
    else:
        G = WIRE[wire]["G"]
        mat = WIRE[wire]["name"]
    k = G * d ** 4 / (8 * D ** 3 * na)  # N/mm
    info = {"mean_d": round(D, 3), "index": round(C, 2), "active_coils": na, "pitch": round(p_active, 3),
            "solid_height": round(solid, 3), "rate_n_per_mm": round(k, 4), "force_at_solid_n": round(k * (free_length - solid), 2)}
    notes.append(f"compression spring, {mat}: wire {d:g} mm, OD {od:g} mm, free {free_length:g} mm, {coils:g} coils "
                 f"({na:g} active, {ends} ends); rate {k:.3g} N/mm ({k * 25.4 / 4.448:.3g} lbf/in), solid at {solid:.2f} mm")
    if mode == "reference":
        Sut = _wire_strength(d, wire)
        allow = 0.45 * Sut  # Shigley: static torsional limit without set removal
        tau_solid = _wahl(C) * 8 * k * (free_length - solid) * D / (math.pi * d ** 3)
        info.update({"sut_mpa": round(Sut), "allowable_mpa": round(allow), "stress_at_solid_mpa": round(tau_solid)})
        if tau_solid > allow:
            checks.append(f"closed solid it reaches {tau_solid:.0f} MPa, over the {allow:.0f} MPa this wire takes without "
                          "taking a set: it will shorten the first time it is squashed flat. Use a thicker wire or fewer coils")
        if working_length:
            F = k * (free_length - working_length)
            tau = _wahl(C) * 8 * F * D / (math.pi * d ** 3)
            info.update({"force_at_working_n": round(F, 2), "stress_at_working_mpa": round(tau)})
            notes.append(f"at {working_length:g} mm it pushes {F:.2f} N ({F / 4.448:.2f} lbf), {tau:.0f} MPa in the wire")
            if working_length < solid * 1.15:
                checks.append("the working length is within 15% of solid: leave more room between the coils")
        if free_length / D > 4:
            checks.append(f"free length is {free_length / D:.1f} x its diameter: over about 4 it can buckle, so run it over a rod or in a bore")
    else:
        checks.append("a printed spring is weak and creeps under load: good for a prototype's feel, not for keeping force")
        notes.append("print it standing up, slowly, with no supports")
    return {"shape": body, "notes": notes, "checks": checks, "info": info,
            "buy": None if mode == "print" else f"compression spring {d:g} wire x {od:g} OD x {free_length:g} free, {mat}"}


def extension_spring(d=1.0, od=8.0, body_length=20.0, wire="music", mode="reference", material="PETG"):
    """A close-wound extension spring along Z with a full loop at each end (machine loops)."""
    D = od - d
    C = D / d
    nb = max(round(body_length / d - 1, 2), 2.0)
    notes, checks = [], []
    body, pts = _coil(D, d, lambda t: d / 2 + d * 1.03 * t, nb)  # a hair over close-wound, so the coils don't fuse
    top_z = pts[-1][2]

    # Crossover centre loops: a bar from each end of the coil to the axis, and a full loop standing on it.
    r = D / 2
    extra = []
    for (x, y, z), up in ((pts[0], False), (pts[-1], True)):
        phi = math.atan2(y, x)
        # The bar meets the wire a little back from its cut end, so their surfaces don't just touch.
        back = 0.3 * d * (1 if not up else -1)
        bx, by = -math.sin(phi) * back, math.cos(phi) * back
        extra.append(Pos(x / 2 + bx, y / 2 + by, z) * (Rot(0, 0, math.degrees(phi)) * Cylinder(0.55 * d, r + d / 2, rotation=(0, 90, 0))))
        # The loop stands across the bar (not along it), so the two tubes cross instead of running together.
        # The bar is a little fatter than the wire (as a bend is): two equal tubes crossing are a
        # degenerate case for the boolean.
        extra.append(Pos(0, 0, z + (r if up else -r)) * (Rot(0, 0, math.degrees(phi)) * Torus(r, d / 2, rotation=(0, 90, 0))))
    shape = body.fuse(*extra)
    start = pts[0]
    G = WIRE[wire]["G"] if mode == "reference" else PLASTIC[material]["E"] / 2.7
    E = WIRE[wire]["E"] if mode == "reference" else PLASTIC[material]["E"]
    na = nb + G / E  # Shigley eq. 10-39: the loops add G/E of a coil
    k = G * d ** 4 / (8 * D ** 3 * na)
    length = top_z - start[2] + 2 * D + d
    notes.append(f"extension spring: wire {d:g} mm, OD {od:g} mm, body {top_z - start[2] + d:.2f} mm ({nb:g} coils), about "
                 f"{length:.1f} mm over the loops; rate {k:.3g} N/mm after its initial tension")
    checks.append("the loops are the weak spot: the bend where each loop meets the body sees more stress than the coils")
    if mode == "print":
        checks.append("a printed extension spring is fragile at the loops: a prototype only")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"mean_d": round(D, 3), "index": round(C, 2), "body_coils": nb, "rate_n_per_mm": round(k, 4),
                     "length_over_loops": round(length, 2)},
            "buy": None if mode == "print" else f"extension spring {d:g} wire x {od:g} OD, body {body_length:g}"}


def torsion_spring(d=1.0, od=10.0, coils=5.0, leg=15.0, angle=90.0, wire="music", mode="reference", material="PETG"):
    """A close-wound torsion spring along Z with straight tangent legs *angle* degrees apart."""
    D = od - d
    C = D / d
    turns = math.floor(coils) + angle / 360.0
    body, pts = _coil(D, d, lambda t: d / 2 + d * 1.05 * t, turns)
    legs = []
    a0 = 0.0
    a1 = 2 * math.pi * turns
    for a, (x, y, z), sign in ((a0, pts[0], -1), (a1, pts[-1], 1)):
        tx, ty = -math.sin(a) * sign, math.cos(a) * sign  # along the tangent, away from the body
        mid = (x + tx * (leg - d) / 2, y + ty * (leg - d) / 2, z)  # it starts a wire's width back inside the coil
        rod = Cylinder(d / 2, leg + d, rotation=(0, 90, 0))
        rod = Rot(0, 0, math.degrees(math.atan2(ty, tx))) * rod
        legs.append(Pos(*mid) * rod)
    shape = body.fuse(*legs)  # one boolean: adding them one at a time can leave a leg loose
    E = WIRE[wire]["E"] if mode == "reference" else PLASTIC[material]["E"]
    na = turns + 2 * leg / (3 * math.pi * D)  # Shigley eq. 10-49: the legs add a little
    k = E * d ** 4 / (64 * D * na)  # N·mm per radian
    notes = [f"torsion spring: wire {d:g} mm, OD {od:g} mm, {turns:.2f} body turns, legs {leg:g} mm {angle:g}° apart; "
             f"rate {k * math.pi / 180:.3g} N·mm per degree ({k:.3g} N·mm/rad)"]
    checks = ["it winds tighter as it is loaded: its inside diameter shrinks, so leave room on the arbor"]
    info = {"mean_d": round(D, 3), "index": round(C, 2), "turns": round(turns, 3), "rate_nmm_per_deg": round(k * math.pi / 180, 4)}
    if mode == "reference":
        Sut = _wire_strength(d, wire)
        info["max_moment_nmm"] = round(0.78 * Sut * math.pi * d ** 3 / 32 / ((4 * C ** 2 - C - 1) / (4 * C * (C - 1))), 1)
        notes.append(f"it takes about {info['max_moment_nmm']:g} N·mm before the wire yields (0.78 Sut, Shigley)")
    return {"shape": shape, "notes": notes, "checks": checks, "info": info,
            "buy": None if mode == "print" else f"torsion spring {d:g} wire x {od:g} OD, {turns:.2f} turns, {angle:g}° legs"}


# ---------- Clips ----------

def snap_hook(length=12.0, thickness=1.6, width=6.0, undercut=1.0, entry_angle=30.0, retention_angle=90.0,
              material="PETG", friction=0.3):
    """A cantilever snap hook (the beam along X, the hook up), with its strain and forces worked out
    the way the Bayer snap-fit guide does for a straight beam of constant section."""
    L, t, b, y = length, thickness, width, undercut
    if not 0 < entry_angle < 80 or not 0 < retention_angle <= 90:
        raise ValueError("entry angle 0 to 80°, retention angle 0 to 90°")
    run_in = y / math.tan(math.radians(entry_angle))
    run_back = y / math.tan(math.radians(retention_angle)) if retention_angle < 89.9 else 0.0
    flat = 0.5
    x_top = L - run_in
    x_back = x_top - flat
    if x_back - run_back < 0.4 * L:
        raise ValueError("the hook takes up most of the beam: make the beam longer or the undercut smaller")
    base = 4.0
    pts = [(-base, -base), (0, -base), (0, 0), (L, 0), (L, t), (x_top, t + y), (x_back, t + y), (x_back - run_back, t), (0, t), (-base, t)]
    prof = Plane.XZ * Polygon(*pts, align=None)
    shape = extrude(prof, amount=-b)
    shape = Pos(0, -b / 2, 0) * shape if shape.bounding_box().min.Y > -1e-6 else Pos(0, b / 2, 0) * shape
    E, limit = PLASTIC[material]["E"], PLASTIC[material]["strain"]
    strain = 1.5 * t * y / L ** 2
    P = b * t ** 2 / 6 * E * strain / L  # the force to bend it the undercut, N
    mu = friction
    def push(angle):
        a = math.tan(math.radians(angle))
        return P * (mu + a) / (1 - mu * a) if mu * a < 1 else float("inf")
    W_in, W_out = push(entry_angle), push(retention_angle) if retention_angle < 89.9 else float("inf")
    notes = [f"snap hook {L:g} mm long, {t:g} mm thick, {b:g} mm wide, {y:g} mm undercut: {strain * 100:.2f}% strain at the root, "
             f"{P:.2f} N to bend it, about {W_in:.2f} N to push on"
             + (f", {W_out:.2f} N to pull off" if W_out != float('inf') else ", it does not pull off (90° face): press the hook to release")]
    checks = []
    if strain > limit:
        checks.append(f"{strain * 100:.2f}% strain is over the {limit * 100:g}% we'd allow for printed {material} "
                      f"(a rule of thumb): make the beam longer ({math.sqrt(1.5 * t * y / limit):.1f} mm), thinner, or the undercut smaller")
    notes.append("print it on its side so the layers run along the beam, not across it")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"strain_pct": round(strain * 100, 3), "deflection_force_n": round(P, 3), "mating_force_n": round(W_in, 3),
                     "separation_force_n": None if W_out == float("inf") else round(W_out, 3),
                     "catch": f"a ledge {y:g} mm deep, {L - x_back + run_back:.2f} mm from the beam's tip"},
            "buy": None}


def cable_clip(cable_d=6.0, screw="M3", wall=1.6, width=8.0, opening=0.75):
    """A snap-in cable clip on a screw-down foot: a C ring the cable presses into."""
    if screw not in SCREWS:
        raise ValueError(f"screw: one of {', '.join(SCREWS)}")
    r_in = cable_d / 2
    r_out = r_in + wall
    clear, _, _, _, head = SCREWS[screw]
    foot_l = 2 * r_out + head + 6
    t = max(wall, 2.0)
    foot = Box(foot_l, width, t, align=(Align.MIN, Align.CENTER, Align.MIN))
    cx = r_out
    ring = Pos(cx, 0, t + r_in) * (Rot(90, 0, 0) * (Cylinder(r_out, width) - Cylinder(r_in, width + 1)))
    gap = opening * cable_d
    ring -= Box(gap, width + 2, r_out * 2, align=(Align.CENTER, Align.CENTER, Align.MIN)).locate(Location((cx, 0, t + r_in)))
    shape = foot + ring
    shape -= Pos(cx, 0, t + r_in) * (Rot(90, 0, 0) * Cylinder(r_in, width + 1))
    hx = 2 * r_out + head / 2 + 3
    shape -= Pos(hx, 0, 0) * Cylinder(clear / 2, t * 3)
    return {"shape": shape, "checks": [] if wall >= 1.2 else ["a wall under 1.2 mm may crack when the cable goes in"],
            "notes": [f"cable clip for Ø{cable_d:g} mm cable, {gap:.1f} mm opening to press it in, {screw} clearance hole; "
                      "print it standing on its foot"],
            "info": {"opening": round(gap, 2), "length": round(foot_l, 2)}, "buy": None}


def tie_mount(tie_width=4.8, tie_thickness=1.3, screw="M3", size=20.0):
    """A cable-tie mount: a square pad with a tunnel for the tie and a screw hole through the middle."""
    if screw not in SCREWS:
        raise ValueError(f"screw: one of {', '.join(SCREWS)}")
    pad_t, cl = 2.0, 0.3
    tw, th = tie_width + 2 * cl, tie_thickness + 2 * cl
    block_h = pad_t + th + 1.6
    shape = Box(size, size, pad_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
    shape += Box(tw + 4, size, block_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    shape -= Box(size * 2, tw, th, align=(Align.CENTER, Align.CENTER, Align.MIN)).locate(Location((0, 0, pad_t)))
    clear = SCREWS[screw][0]
    shape -= Cylinder(clear / 2, block_h * 3)
    return {"shape": shape, "checks": [], "info": {"tunnel": [round(tw, 2), round(th, 2)]}, "buy": None,
            "notes": [f"tie mount {size:g} mm square for ties up to {tie_width:g} x {tie_thickness:g} mm, {screw} hole; print flat"]}


def board_clip(board_thickness=1.6, height=5.0, grip=2.5, screw="M3", length=10.0, clearance=0.15):
    """A clip that holds a board's edge: a foot with a screw hole and an upright with a slot
    for the board *height* mm above the foot."""
    if screw not in SCREWS:
        raise ValueError(f"screw: one of {', '.join(SCREWS)}")
    clear, _, _, _, head = SCREWS[screw]
    t = 2.0
    slot = board_thickness + 2 * clearance
    up_w = grip + 2.5
    up_h = height + slot + 2.0
    foot_w = up_w + head + 4
    shape = Box(foot_w, length, t, align=(Align.MIN, Align.CENTER, Align.MIN))
    shape += Box(up_w, length, t + up_h, align=(Align.MIN, Align.CENTER, Align.MIN))
    shape -= Box(grip, length * 2, slot, align=(Align.MIN, Align.CENTER, Align.MIN)).locate(Location((up_w - grip, 0, t + height)))
    shape -= Pos(up_w + (foot_w - up_w) / 2, 0, 0) * Cylinder(clear / 2, t * 3)
    return {"shape": shape, "checks": [], "info": {"slot": round(slot, 3)}, "buy": None,
            "notes": [f"board edge clip: {slot:.2f} mm slot {grip:g} mm deep, the board's underside {height:g} mm above the foot; "
                      "use one each side, slide the board in"]}


def din_rail_clip(length=40.0, thickness=3.0, screw="M3"):
    """A TS35 DIN rail clip as its own part: a plate with two screw holes for whatever it carries."""
    if screw not in SCREWS:
        raise ValueError(f"screw: one of {', '.join(SCREWS)}")
    w = RAIL_W + 12
    plate = Box(length, w, thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
    shape = plate + din_clip(length)
    clear = SCREWS[screw][0]
    for x in (-length / 2 + 5, length / 2 - 5):
        shape -= Pos(x, 0, 0) * Cylinder(clear / 2, 20)
    return {"shape": shape, "checks": [], "info": {"rail": f"TS35 x {RAIL_T:g}"}, "buy": None,
            "notes": [f"DIN rail clip {length:g} mm long, {screw} holes {length - 10:g} mm apart; hook on +Y, latch on -Y; print a test first"]}


# ---------- Gears, pulleys, knobs, caps, hinges, latches ----------

def _bore(shape, height, bore: str, d: float, set_screw: str | None, z0: float = -1.0):
    """Cut a shaft bore up Z from z0 for *height*: round or D-flat (a 6 mm shaft's flat at 4.5 mm,
    others at 0.75 x d), with an optional set screw across it halfway up (tap size hole)."""
    if bore == "none":
        return shape
    tool = Cylinder(d / 2, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
    if bore == "d":
        flat = 4.5 + (d - 6.0) if abs(d - 6.0) < 0.6 else round(d * 0.75, 2)  # across the flat, with the clearance
        tool -= Box(d * 2, d, height * 3).locate(Location((0, flat, height / 2)))  # removes y > flat - d / 2
    elif bore != "round":
        raise ValueError("bore: round, d (D-flat) or none")
    shape = shape - Pos(0, 0, z0) * tool
    if set_screw:
        c = SCREWS[set_screw][1] if set_screw in SCREWS else 2.5
        shape -= Pos(0, -30, z0 + height / 2) * Cylinder(c / 2, 60, rotation=(90, 0, 0))
    return shape


def spur_gear(module=1.0, teeth=20, thickness=6.0, pressure_angle=20.0, bore="round", bore_d=5.0, hub=0.0,
              set_screw=None, clearance=0.15):
    """A spur gear (involute teeth, bd_warehouse), lying on z = 0, with a bore and an optional hub.
    Two gears mesh at (teeth1 + teeth2) x module / 2 apart."""
    from bd_warehouse.gear import SpurGear
    if not 6 <= int(teeth) <= 300 or not 0.3 <= module <= 10:
        raise ValueError("teeth 6 to 300, module 0.3 to 10")
    g = SpurGear(module, int(teeth), pressure_angle, thickness)
    g = Pos(0, 0, thickness / 2) * g
    total = thickness
    if hub > 0:
        hub_d = max(bore_d * 2, bore_d + 6)
        if hub_d > 2 * g.root_radius:
            raise ValueError("the hub is bigger than the gear's teeth' roots: a smaller hub or a bigger gear")
        g += Pos(0, 0, thickness) * Cylinder(hub_d / 2, hub, align=(Align.CENTER, Align.CENTER, Align.MIN))
        total += hub
    g = _bore(g, total + 2, bore, bore_d + 2 * clearance, set_screw)
    pd = module * teeth
    checks = []
    if teeth < 17 and pressure_angle == 20:
        checks.append(f"under 17 teeth at 20°, involute teeth are undercut at the root: fine for printing, weaker")
    if module < 0.8:
        checks.append("teeth under module 0.8 are small for FDM: print with a 0.25 mm nozzle or go up a module")
    return {"shape": g, "checks": checks,
            "notes": [f"spur gear: {int(teeth)} teeth, module {module:g} ({pressure_angle:g}° pressure angle), pitch diameter "
                      f"{pd:g} mm, outside {pd + 2 * module:g} mm, {thickness:g} mm thick; two gears mesh with their centres "
                      f"(teeth1 + teeth2) x {module:g} / 2 mm apart, plus about 0.1 mm for printed backlash"],
            "info": {"pitch_d": pd, "outside_d": pd + 2 * module, "root_d": round(pd - 2.5 * module, 3), "module": module,
                     "teeth": int(teeth)},
            "buy": None}


GT2_PITCH = 2.0


def gt2_pulley(teeth=20, belt_width=6.0, bore="round", bore_d=5.0, flanges=True, hub=7.0, set_screw="M3"):
    """A GT2 (2 mm pitch) timing pulley. Its pitch diameter is teeth x 2 / pi; the outside is 0.508 mm
    smaller (the belt's pitch line sits 0.254 mm out). The groove is a round-bottomed stand-in for
    Gates' GT2 profile, 0.75 mm deep: close enough to print and run, not a moulded profile."""
    n = int(teeth)
    if not 10 <= n <= 120:
        raise ValueError("teeth: 10 to 120")
    pd = n * GT2_PITCH / math.pi
    od = pd - 0.508
    width = belt_width + 1.0
    body = Cylinder(od / 2, width, align=(Align.CENTER, Align.CENTER, Align.MIN))
    groove = Cylinder(0.555, width * 3, align=(Align.CENTER, Align.CENTER, Align.CENTER))
    groove += Box(1.11, 1.0, width * 3).locate(Location((0, 0.5, 0)))
    r_g = od / 2 - 0.75 + 0.555
    for i in range(n):
        a = 360 * i / n
        body -= Rot(0, 0, a) * Pos(0, r_g, width / 2) * groove
    z = 0.0
    shape = body
    if flanges:
        fd = od + 3.0
        shape = Cylinder(fd / 2, 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN)) + Pos(0, 0, 1.0) * shape
        shape += Pos(0, 0, 1.0 + width) * Cylinder(fd / 2, 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
        z = 2.0 + width
    else:
        z = width
    if hub > 0:
        hub_d = max(bore_d + 7, min(od - 1, 16))
        shape += Pos(0, 0, z) * Cylinder(hub_d / 2, hub, align=(Align.CENTER, Align.CENTER, Align.MIN))
    total = z + hub
    shape = _bore(shape, total + 2, bore, bore_d + 0.3, None)
    if set_screw and hub > 0:
        c = SCREWS[set_screw][1]
        shape -= Pos(0, -20, z + hub / 2) * Cylinder(c / 2, 40, rotation=(90, 0, 0))
    return {"shape": shape, "checks": [] if n >= 16 else ["under 16 teeth, a GT2 belt wraps too tightly to last"],
            "notes": [f"GT2 pulley, {n} teeth: pitch diameter {pd:.2f} mm, outside {od:.2f} mm, for a {belt_width:g} mm belt, "
                      f"bore {bore_d:g} mm" + (f", {set_screw} set screw in the hub (tap size hole)" if set_screw and hub > 0 else "")],
            "info": {"pitch_d": round(pd, 3), "outside_d": round(od, 3), "mm_per_turn": n * GT2_PITCH}, "buy": None}


def knob(diameter=20.0, height=15.0, shaft="d", shaft_d=6.0, depth=10.0, grip=24, pointer=True, set_screw=None, clearance=0.1):
    """A knob for a pot or encoder shaft: a D-shaft (6 mm with a 4.5 mm flat), round with a set screw,
    or knurled (18 splines, pressed on). Grip ridges round it and a pointer line on top."""
    if depth >= height - 1.5:
        raise ValueError("the shaft hole must stop at least 1.5 mm under the top")
    k = Cylinder(diameter / 2, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
    try:
        k = chamfer(k.edges().sort_by(Axis.Z)[-1], min(1.0, height / 10))
    except Exception:
        pass
    if grip:
        rib = Cylinder(0.6, height * 3)
        for i in range(int(grip)):
            k -= Rot(0, 0, 360 * i / grip) * Pos(diameter / 2 + 0.2, 0, 0) * rib
    line = None
    if pointer:
        line = Pos(0, diameter / 4, height - 0.6) * Box(1.2, diameter / 2 - 1.5, 0.6, align=(Align.CENTER, Align.CENTER, Align.MIN))
        k -= line
    sd = shaft_d + 2 * clearance
    if shaft == "d":
        k = _bore(k, depth + 0.01, "d", sd, None, z0=-0.01)
    elif shaft == "round":
        k = _bore(k, depth + 0.01, "round", sd, None, z0=-0.01)
        set_screw = set_screw or "M3"
    elif shaft == "knurled":
        k -= Pos(0, 0, -0.01) * Cylinder(shaft_d / 2 - 0.15, depth + 0.01, align=(Align.CENTER, Align.CENTER, Align.MIN))
    else:
        raise ValueError("shaft: d, round or knurled")
    if set_screw:
        c = SCREWS[set_screw][1]
        k -= Pos(0, -diameter / 2, depth / 2) * Cylinder(c / 2, diameter, rotation=(90, 0, 0))
    return {"shape": k, "checks": [],
            "notes": [f"knob Ø{diameter:g} x {height:g} mm for a {shaft_d:g} mm {shaft} shaft, {depth:g} mm deep"
                      + (f", {set_screw} set screw (tap size hole)" if set_screw else "")
                      + ("; the pointer line is a separate body, flush with the top, to print in a contrasting colour: print it as it stands, top up"
                         if line is not None else "; print it as it stands")],
            "info": {"hole": round(sd if shaft != "knurled" else shaft_d - 0.3, 3)}, "buy": None, **({"inlay": line} if line is not None else {})}


def button_cap(diameter=10.0, height=6.0, stem_d=3.5, stem_depth=2.5, panel=2.0, flange=1.5, clearance=0.1):
    """A cap for a tactile switch, through a hole in a panel: the round top, a flange under the panel
    so it can't fall out, and a socket for the switch's round actuator."""
    top_h = height
    cap = Cylinder(diameter / 2, top_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    try:
        cap = fillet(cap.edges().sort_by(Axis.Z)[-1], min(1.0, diameter / 6))
    except Exception:
        pass
    fl = Cylinder(diameter / 2 + flange, 1.2, align=(Align.CENTER, Align.CENTER, Align.MAX))
    shape = cap + fl
    shape -= Pos(0, 0, -1.2) * Cylinder(stem_d / 2 + clearance, stem_depth * 2)
    hole = diameter + 0.4
    return {"shape": shape, "checks": [] if height > panel + 1 else ["the cap barely clears the panel: make it taller"],
            "notes": [f"button cap Ø{diameter:g} mm standing {height - panel:g} mm proud of a {panel:g} mm panel; cut a "
                      f"Ø{hole:g} mm hole (a round cutout on the lid); flange Ø{diameter + 2 * flange:g} mm inside; "
                      f"socket Ø{stem_d + 2 * clearance:g} mm for the switch's actuator"],
            "info": {"panel_hole": hole, "proud": height - panel}, "buy": None}


def hinge(length=40.0, leaf_width=15.0, thickness=2.5, knuckles=5, pin="filament", screw="M3", clearance=0.3):
    """A two-leaf hinge, printed flat as two parts side by side: knuckles along X, a pin of 1.75 mm
    filament or an M3 screw, and two countersunk-free screw holes in each leaf."""
    n = int(knuckles)
    if n < 3 or n % 2 == 0:
        raise ValueError("knuckles: an odd number, 3 or more")
    rk = thickness / 2 + 1.2
    pin_d = 1.75 + 0.35 if pin == "filament" else 3.4
    if 2 * rk < pin_d + 1.6:
        rk = (pin_d + 1.6) / 2
    seg = (length - (n - 1) * clearance) / n
    clear, _, _, _, head = SCREWS[screw]
    leaves = []
    for side in (0, 1):
        leaf = Box(length, leaf_width, thickness, align=(Align.CENTER, Align.MIN, Align.MIN))
        for i in range(n):
            if i % 2 != side:
                continue
            x0 = -length / 2 + i * (seg + clearance)
            leaf += Pos(x0 + seg / 2, 0, rk) * Cylinder(rk, seg, rotation=(0, 90, 0))
            leaf += Box(seg, rk, rk, align=(Align.CENTER, Align.MIN, Align.MIN)).locate(Location((x0 + seg / 2, 0, 0)))
        # Keep the other leaf's knuckles free: cut their room (plus clearance) out of this leaf.
        for i in range(n):
            if i % 2 == side:
                continue
            x0 = -length / 2 + i * (seg + clearance)
            leaf -= Pos(x0 + seg / 2, 0, rk) * Cylinder(rk + clearance, seg + 2 * clearance, rotation=(0, 90, 0))
        leaf -= Pos(0, 0, rk) * Cylinder(pin_d / 2, length * 2, rotation=(0, 90, 0))
        for x in (-length / 3, length / 3):
            leaf -= Pos(x, leaf_width - head / 2 - 2, 0) * Cylinder(clear / 2, thickness * 4)
        leaf = Pos(0, -rk, 0) * leaf  # the pin on y = 0
        leaves.append(leaf if side == 0 else Rot(0, 0, 180) * leaf)
    a, b = leaves
    b = Pos(0, -(2 * leaf_width + 6), 0) * b  # laid out apart on the bed
    shape = a + b
    return {"shape": shape, "checks": [],
            "notes": [f"hinge {length:g} mm long, leaves {leaf_width:g} mm, {n} knuckles Ø{2 * rk:.1f}, pin "
                      + ("1.75 mm filament (melt the ends)" if pin == "filament" else f"an M3 x {length + 4:.0f} screw and nut")
                      + f"; {screw} holes in each leaf; printed as two parts, flat"],
            "info": {"knuckle_d": round(2 * rk, 2), "pin_hole": pin_d}, "buy": None}


def latch(width=10.0, reach=8.0, undercut=1.2, thickness=1.8, material="PETG"):
    """A snap latch with a finger tab, and its keeper (a ledge to glue or screw on), side by side."""
    hook = snap_hook(length=reach + 6, thickness=thickness, width=width, undercut=undercut, entry_angle=35,
                     retention_angle=80, material=material)
    shape = hook["shape"]
    L = reach + 6
    shape += Box(6, width, thickness, align=(Align.MIN, Align.CENTER, Align.MIN)).locate(Location((L, 0, 0)))  # finger tab
    keeper = Box(width + 6, 6, undercut + 2.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    keeper = Pos(L / 2, width + 10, 0) * keeper
    shape += keeper
    return {"shape": shape, "checks": hook["checks"],
            "notes": [f"latch {width:g} mm wide with a finger tab: lift the tab to open; the keeper's ledge is "
                      f"{undercut + 2.5:g} mm tall, {width + 6:g} mm long, for the hook's {undercut:g} mm catch"] + hook["notes"][:1],
            "info": hook["info"], "buy": None}


def test_print(size="M8", clearances="0.1,0.15,0.2,0.25,0.3", hooks="0.6,1.0,1.4", material="PETG"):
    """Find your printer's settings once: a strip of threaded holes at several clearances with a bolt
    for each (the number on the strip and on each bolt's head), and snap hooks of three undercuts
    with a plate to snap through."""
    _, d, p, _ = thread_size(size)
    cs = [float(c) for c in str(clearances).split(",") if c.strip()]
    us = [float(u) for u in str(hooks).split(",") if u.strip()]
    if not 1 <= len(cs) <= 6 or not 0 <= len(us) <= 4:
        raise ValueError("1 to 6 clearances and up to 4 hook undercuts")
    pitch_x = d * 2 + 6
    t = max(6.0, d * 0.8)
    strip = Box(pitch_x * len(cs), d * 2 + 10, t, align=(Align.MIN, Align.CENTER, Align.MIN))
    threads = []
    for i, c in enumerate(cs):
        x = pitch_x * (i + 0.5)
        strip -= Pos(x, -2, 0) * Cylinder(d / 2 + c + 0.02, t * 3)
        threads.append(Pos(x, -2, 0) * _thread(d, p, t, False, c, ("fade", "fade")))
        strip -= Pos(x, d + 2.5, t - 0.6) * extrude(Text(f"{c:g}", 3.0, align=(Align.CENTER, Align.CENTER)), amount=0.6)
    pieces = [strip.fuse(*threads)]  # one boolean for all the threads: much quicker than one at a time
    for i, c in enumerate(cs):
        b = screw(size, length=t + 2, type="hex" if d >= 5 else "socket", mode="print", clearance=c)["shape"]
        b = Rot(180, 0, 0) * b  # head down, as it prints
        bb = b.bounding_box()
        pieces.append(Pos(pitch_x * (i + 0.5) - (bb.min.X + bb.max.X) / 2, -(d * 2 + 10) / 2 - 4 - bb.max.Y, -bb.min.Z) * b)
    notes = [f"{size} threads at clearances {', '.join(f'{c:g}' for c in cs)} mm: each hole has its number beside it, "
             f"each bolt is in line with its hole. Try each bolt in its hole; the smallest number that turns by hand "
             f"is your printer's clearance (use it for parts printed for printing)"]
    if us:
        # Hooks, and a plate with a slot for each to snap through.
        y0 = d * 2 + 20
        hb, ht, plate_t, L = 6.0, 1.6, 2.0, 12.0
        plate = Box(len(us) * 14 + 6, 10, plate_t, align=(Align.MIN, Align.MIN, Align.MIN)).locate(Location((0, y0, 0)))
        for j, u in enumerate(us):
            x = 6 + j * 14 + 1
            plate -= Box(hb + 0.4, ht + 0.3, plate_t * 3).locate(Location((x, y0 + 5, 0)))
            plate -= Pos(x, y0 + 8.6, plate_t - 0.4) * extrude(Text(f"{u:g}", 2.0, align=(Align.CENTER, Align.CENTER)), amount=0.6)
            hk = Rot(90, 0, 0) * snap_hook(length=L, thickness=ht, width=hb, undercut=u, material=material)["shape"]
            bb = hk.bounding_box()
            pieces.append(Pos(x - (bb.min.X + bb.max.X) / 2, y0 + 16 - bb.min.Y, -bb.min.Z) * hk)
        pieces.append(plate)
        notes.append(f"snap hooks with {', '.join(f'{u:g}' for u in us)} mm undercuts (the number by each slot): push each "
                     "through its slot in the plate; pick the biggest that goes in without cracking and holds")
    from build123d import Compound
    shape = Compound(children=pieces)
    return {"shape": shape, "checks": [], "notes": notes, "info": {"clearances": cs, "hook_undercuts": us}, "buy": None}


# ---------- Wheels, grommets, dowels, snap rings, thumbscrews ----------

# Ball bearings: name -> (bore, outside, width) mm.
BEARINGS = {"623": (3, 10, 4), "625": (5, 16, 5), "688": (8, 16, 5), "608": (8, 22, 7), "6000": (10, 26, 8),
            "6001": (12, 28, 8), "6200": (10, 30, 9)}


def wheel(diameter=40.0, width=12.0, bore="round", bore_d=5.0, bearing="608", hub=0.0, set_screw=None,
          tread="flat", o_ring=3.0, holes=0, clearance=0.15):
    """A wheel lying on z = 0: a plain bore (round or D) for an axle, or pockets for ball bearings (one each
    side when it is wide enough). The tread is flat, rounded at the edges, grooved for an O-ring tyre, or a
    V-groove to run on a rail or a rope. Lightening holes round it, and a hub with a set screw if you like."""
    from build123d import revolve
    R = diameter / 2
    if not 8 <= diameter <= 300 or not 3 <= width <= 100:
        raise ValueError("wheel: diameter 8 to 300 mm, width 3 to 100 mm")
    w = Cylinder(R, width, align=(Align.CENTER, Align.CENTER, Align.MIN))
    notes, checks, info = [], [], {"diameter": diameter, "width": width}
    if tread == "rounded":
        try:
            w = fillet(w.edges().filter_by(lambda e: abs(e.radius - R) < 1e-6 if hasattr(e, "radius") else False),
                       min(width * 0.3, R * 0.2))
        except Exception:
            try:
                w = fillet(w.edges(), min(width * 0.3, R * 0.2) * 0.95)
            except Exception:
                pass
    elif tread == "o-ring":
        cs = float(o_ring)
        if cs * 1.2 > width or cs > R / 3:
            raise ValueError("the O-ring is too thick for this wheel")
        depth = 0.75 * cs  # about 25% of the cord stands proud
        rc = R - depth + cs / 2
        tool = revolve(Plane.XZ * Pos(rc, width / 2) * Circle(cs * 0.55), axis=Axis.Z)
        w -= tool
        groove_d = 2 * (R - depth)
        info["groove_d"] = round(groove_d, 2)
        info["o_ring_id"] = round(groove_d * 0.95, 1)
        notes.append(f"O-ring tyre: cord {cs:g} mm in a groove {depth:.2f} mm deep (Ø{groove_d:.1f} mm at its bottom); "
                     f"an O-ring about {groove_d * 0.95:.0f} x {cs:g} mm stretches on snug (5%)")
    elif tread == "v-groove":
        dv = min(width * 0.4, R * 0.25)
        tri = Plane.XZ * Polygon((R - dv, width / 2), (R + 1, width / 2 + dv + 1), (R + 1, width / 2 - dv - 1), align=None)
        w -= revolve(tri, axis=Axis.Z)
        info["groove_bottom_d"] = round(2 * (R - dv), 2)
        notes.append(f"90° V-groove {dv:.1f} mm deep (Ø{2 * (R - dv):.1f} mm at its bottom), to run on a rail, rod or rope")
    elif tread != "flat":
        raise ValueError("tread: flat, rounded, o-ring or v-groove")
    total = width
    if bore == "bearing":
        if bearing not in BEARINGS:
            raise ValueError(f"bearing: one of {', '.join(BEARINGS)}")
        bi, bo, bw = BEARINGS[bearing]
        if bo + 4 > diameter:
            raise ValueError(f"a {bearing} bearing (Ø{bo}) needs a wheel at least Ø{bo + 4} mm")
        pocket = Cylinder(bo / 2 + 0.05, bw + 0.01, align=(Align.CENTER, Align.CENTER, Align.MIN))
        w -= Cylinder(bi / 2 + 1.5, width * 3)  # clears the axle and the bearings' inner races
        if width >= 2 * bw + 1:
            w -= Pos(0, 0, -0.01) * pocket
            w -= Pos(0, 0, width - bw) * pocket
            n_b = 2
        elif width >= bw + 1:
            w -= Pos(0, 0, width - bw) * pocket
            n_b = 1
            checks.append("one bearing only (the wheel is narrower than two plus a 1 mm shoulder): it may wobble")
        else:
            raise ValueError(f"a {bearing} bearing is {bw} mm wide: the wheel must be at least {bw + 1} mm")
        notes.append(f"{n_b} x {bearing} bearing ({bi} x {bo} x {bw} mm) pressed in, pockets Ø{bo + 0.1:g} mm; "
                     f"a Ø{bi} mm axle")
        info["bearing"] = bearing
        buy = f"{n_b} x {bearing} ball bearing ({bi} x {bo} x {bw} mm)"
    else:
        if hub > 0:
            hub_d = max(bore_d * 2.2, bore_d + 8)
            w += Pos(0, 0, width) * Cylinder(hub_d / 2, hub, align=(Align.CENTER, Align.CENTER, Align.MIN))
            total += hub
        w = _bore(w, total + 2, bore, bore_d + 2 * clearance, None)
        if set_screw:
            c = SCREWS[set_screw][1] if set_screw in SCREWS else 2.5
            zc = width + hub / 2 if hub > 0 else width / 2
            w -= Pos(0, -R, zc) * Cylinder(c / 2, diameter, rotation=(90, 0, 0))
            if hub <= 0 and diameter > 30:
                checks.append("the set screw runs through the whole radius: a hub keeps it short")
        notes.append(f"{bore} bore for a Ø{bore_d:g} mm axle (Ø{bore_d + 2 * clearance:g} printed)"
                     + (f", a {hub:g} mm hub" if hub > 0 else "") + (f", {set_screw} set screw (tap size hole)" if set_screw else ""))
        buy = None
    if holes:
        n = int(holes)
        hub_r = (BEARINGS[bearing][1] / 2 + 2 if bore == "bearing" else bore_d / 2 + 3)
        rim_r = R - (0.75 * float(o_ring) if tread == "o-ring" else 0) - 3
        span = rim_r - hub_r
        if span < 4 or n < 3:
            checks.append("no room for lightening holes between the hub and the rim")
        else:
            rm = (hub_r + rim_r) / 2
            hd = min(span * 0.85, 2 * math.pi * rm / n * 0.6)
            for i in range(n):
                w -= Rot(0, 0, 360 * i / n) * Pos(rm, 0, 0) * Cylinder(hd / 2, width * 3)
            notes.append(f"{n} lightening holes Ø{hd:.1f} mm")
    notes.insert(0, f"wheel Ø{diameter:g} x {width:g} mm, {tread} tread; print it lying flat")
    if tread == "flat":
        notes.append("for grip, print it in TPU, or wrap it in a rubber band or an O-ring groove instead")
    return {"shape": w, "notes": notes, "checks": checks, "info": info, "buy": buy}


def grommet(hole=12.0, panel=2.0, cable_d=6.0, flange=2.5, split=False, membrane=False, mode="print", clearance=0.2):
    """A cable grommet for a round hole in a panel: a tube the panel's thickness long with a flange each
    side. Print it in TPU so it squeezes in; `split` cuts it down one side so it slides onto a cable
    that's already wired (and lets a stiff plastic one spring in); `membrane` closes the middle with a
    thin skin you pierce."""
    if not 3 <= hole <= 60 or not 0.5 <= panel <= 10:
        raise ValueError("grommet: hole 3 to 60 mm, panel 0.5 to 10 mm")
    if cable_d >= hole - 1.2:
        raise ValueError("the cable is nearly the hole's size: there's no room for the grommet's wall")
    groove = panel + (clearance if mode == "print" else 0.0)
    ft = max(1.2, min(2.5, hole * 0.12))
    od = hole + 2 * flange
    body = Cylinder(hole / 2, groove, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body += Pos(0, 0, -ft) * Cylinder(od / 2, ft, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body += Pos(0, 0, groove) * Cylinder(od / 2 - 0.5, ft, align=(Align.CENTER, Align.CENTER, Align.MIN))
    try:
        body = chamfer(body.edges().sort_by(Axis.Z)[-1], min(0.8, flange * 0.4))  # a lead-in to push it through
    except Exception:
        pass
    bore = cable_d + (0.3 if not membrane else 0.0)
    body -= Cylinder(bore / 2, 100)
    if membrane:
        body += Pos(0, 0, groove / 2 - 0.3) * (Cylinder(bore / 2 + 0.01, 0.6, align=(Align.CENTER, Align.CENTER, Align.MIN))
                                               - Cylinder(0.75, 2))
    if split:
        body -= Pos(0, od / 2, groove / 2) * Box(0.6, od, 100)
    shape = Pos(0, 0, ft) * body  # sit it on z = 0
    notes = [f"grommet for a Ø{hole:g} mm hole in a {panel:g} mm panel: flanges Ø{od:g} mm, Ø{bore:g} mm through for a "
             f"Ø{cable_d:g} mm cable" + (", split down one side" if split else "") + (", a 0.6 mm membrane to pierce" if membrane else "")]
    checks = []
    if mode == "print":
        notes.append("print it in TPU (95A) so it squeezes through the hole; in PETG or PLA give it the split")
        if (hole - bore) / 2 < 1.2:
            checks.append("under 1.2 mm of wall round the cable: thin for TPU")
        buy = None
    else:
        buy = f"rubber grommet for a Ø{hole:g} mm hole, {panel:g} mm panel, Ø{cable_d:g} mm inside"
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"panel_hole": hole, "bore": round(bore, 2), "flange_d": od, "groove": round(groove, 2)}, "buy": buy}


def _pin(d: float, L: float, c: float, angle: float, ends: str):
    """A round pin standing on z = 0, its ends chamfered `c` mm deep (radially) at `angle` degrees from
    its axis (45 is a plain chamfer; 15 to 30 a longer lead-in)."""
    from build123d import revolve
    r = d / 2
    ca = c / math.tan(math.radians(angle)) if c > 0 else 0.0
    lo = (c, ca) if ends in ("both", "bottom") else (0.0, 0.0)
    hi = (c, ca) if ends == "both" else (0.0, 0.0)
    pts = [(0, 0), (r - lo[0], 0)] + ([(r, lo[1])] if lo[0] else []) + \
          ([(r, L - hi[1])] if hi[0] else []) + [(r - hi[0], L), (0, L)]
    prof = Plane.XZ * Polygon(*pts, align=None)
    return revolve(prof, axis=Axis.Z)


def _dowel_chamfer(d, L, chamfer_, angle, ends):
    """The chamfer to use, checked: blank picks about 10% of the diameter."""
    if ends not in ("both", "one", "none"):
        raise ValueError("chamfered ends: both, one or none")
    a = float(angle)
    if not 5 <= a <= 60:
        raise ValueError("chamfer angle: 5 to 60° from the pin's axis")
    c = float(chamfer_) if chamfer_ not in (None, "") else round(min(0.1 * d + 0.1, 0.8), 2)
    if ends == "none":
        c = 0.0
    if c < 0 or c > 0.4 * d:
        raise ValueError(f"chamfer: 0 to {0.4 * d:g} mm (40% of the diameter)")
    axial = c / math.tan(math.radians(a)) if c else 0.0
    if axial * (2 if ends == "both" else 1) > 0.8 * L:
        raise ValueError("the chamfers take up most of the pin: a smaller chamfer, a steeper angle or a longer pin")
    return c, a, axial, ("both" if ends == "both" else "bottom" if ends == "one" else "none")


def dowel(diameter=4.0, length=20.0, fit="press", chamfer=None, chamfer_angle=45.0, ends="both", mode="reference",
          clearance=0.2):
    """A dowel pin standing on z = 0. Reference: a hardened ISO 8734 (m6) pin. Print: lying on its side
    with a small flat so it stays on the bed (round enough, and much stronger than printed upright), its
    diameter taken down by `clearance` for a slip fit. The ends get a chamfer: blank picks about 10% of
    the diameter; the angle is from the pin's axis (45 plain, 15 to 30 a long lead-in for pressing in)."""
    d, L = float(diameter), float(length)
    if not 1 <= d <= 25 or not 2 <= L <= 200:
        raise ValueError("dowel: diameter 1 to 25 mm, length 2 to 200 mm")
    if fit not in ("press", "slip"):
        raise ValueError("fit: press or slip")
    notes, checks = [], []
    c, ang, axial, which = _dowel_chamfer(d, L, chamfer, chamfer_angle, ends)
    cham = (f"{'both ends' if which == 'both' else 'one end'} chamfered {c:g} mm"
            + (f" at {ang:g}° ({axial:.2f} mm long)" if ang != 45 else " x 45°")) if c else "square ends"
    if mode == "reference":
        pin = _pin(d, L, c, ang, which)
        hole = (f"reamed Ø{d:g} H7 for a light press; in a printed part print the hole Ø{d:g} and drive it in"
                if fit == "press" else f"Ø{d + 0.02:g} G7 to slide; in a printed part print it Ø{d + 0.25:g}")
        notes.append(f"dowel pin Ø{d:g} x {L:g} mm, ISO 8734 (hardened, m6), {cham}; hole: {hole}")
        std = [3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 24, 25, 28, 30, 32, 35, 40, 45, 50, 55, 60, 70, 80, 90, 100]
        if int(L) not in std or L != int(L):
            checks.append(f"{L:g} mm isn't a stock length; near ones are {', '.join(str(x) for x in std if abs(x - L) <= 6)}")
        return {"shape": pin, "notes": notes, "checks": checks,
                "info": {"diameter": d, "length": L, "standard": "ISO 8734 m6", "chamfer": c, "chamfer_angle": ang}, "buy": f"Ø{d:g} x {L:g} mm dowel pin, ISO 8734"}
    dp = d - (clearance if fit == "slip" else 0.0)
    pin = _pin(dp, L, min(c, 0.4 * dp), ang, which)
    flat = max(0.2, dp * 0.08)
    pin -= Pos(0, -dp / 2, L / 2) * Box(dp * 2, 2 * flat, L * 2)
    notes.append(f"printed dowel Ø{dp:g} x {L:g} mm, {cham}, with a {flat:.2f} mm flat to lie on; print it on its side "
                 + ("(sand it to fit if it's tight)" if fit == "press" else f"({clearance:g} mm under for a slip fit)"))
    if dp < 3:
        checks.append("printed pins under Ø3 mm are weak: use a steel pin or a length of filament")
    return {"shape": pin, "notes": notes, "checks": checks, "info": {"diameter": round(dp, 3), "length": L, "chamfer": c, "chamfer_angle": ang}, "buy": None}


# Retaining rings (circlips): nominal -> (thickness s, free diameter d3, groove diameter d2, lug height a, lug hole d5).
# From DIN 471 (on a shaft) and DIN 472 (in a bore), rounded: check your supplier's table before machining a groove.
RINGS_EXTERNAL = {3: (0.4, 2.7, 2.8, 1.9, 1.0), 4: (0.4, 3.7, 3.8, 2.2, 1.0), 5: (0.6, 4.7, 4.8, 2.5, 1.0),
                  6: (0.7, 5.6, 5.7, 2.7, 1.2), 7: (0.8, 6.5, 6.7, 3.1, 1.2), 8: (0.8, 7.4, 7.6, 3.2, 1.2),
                  10: (1.0, 9.3, 9.6, 3.3, 1.5), 12: (1.0, 11.0, 11.5, 3.3, 1.7), 15: (1.0, 13.8, 14.3, 3.6, 1.7),
                  17: (1.0, 15.7, 16.2, 3.8, 1.7), 20: (1.2, 18.5, 19.0, 4.0, 2.0), 25: (1.2, 23.2, 23.9, 4.4, 2.0)}
RINGS_INTERNAL = {8: (0.8, 8.7, 8.4, 2.4, 1.0), 10: (1.0, 10.8, 10.4, 3.2, 1.2), 12: (1.0, 13.0, 12.5, 3.4, 1.5),
                  15: (1.0, 16.2, 15.7, 3.7, 1.7), 16: (1.0, 17.3, 16.8, 3.8, 1.7), 19: (1.0, 20.5, 20.0, 4.1, 2.0),
                  20: (1.0, 21.5, 21.0, 4.1, 2.0), 22: (1.0, 23.5, 23.0, 4.2, 2.0), 24: (1.2, 25.9, 25.2, 4.4, 2.0),
                  26: (1.2, 27.9, 27.2, 4.7, 2.0)}


def snap_ring(size=10.0, type="external", mode="reference"):
    """A retaining ring (circlip) lying on z = 0, for a shaft (external, DIN 471) or a bore (internal,
    DIN 472), with its groove's size. Print mode makes it thicker (printed rings are for trying a fit,
    not for holding a load)."""
    table = RINGS_EXTERNAL if type == "external" else RINGS_INTERNAL if type == "internal" else None
    if table is None:
        raise ValueError("snap ring type: external (on a shaft) or internal (in a bore)")
    n = float(size)
    if n not in table:
        raise ValueError(f"{type} ring sizes: {', '.join(f'{k:g}' for k in table)} mm")
    s_, d3, d2, a, d5 = table[n]
    t = max(s_, 1.2) if mode == "print" else s_
    groove_w = round(t + (0.1 if s_ < 1 else 0.15), 2)
    band = max(0.8, a * 0.45)
    gap_deg = 40.0
    from build123d import revolve
    if type == "external":
        r_in, r_out = d3 / 2, d3 / 2 + band
    else:
        r_in, r_out = d3 / 2 - band, d3 / 2
    ring = Cylinder(r_out, t, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(r_in, t * 3)
    # The gap, at +Y.
    gx = r_out * 2
    wedge = Polygon((0, 0), (gx * math.sin(math.radians(gap_deg / 2)), gx * math.cos(math.radians(gap_deg / 2))),
                    (-gx * math.sin(math.radians(gap_deg / 2)), gx * math.cos(math.radians(gap_deg / 2))), align=None)
    ring -= Pos(0, 0, -1) * extrude(wedge, amount=t + 2)
    # Lugs with holes for the pliers, each side of the gap.
    for sx in (-1, 1):
        ang = math.radians(gap_deg / 2 + 12)
        rm = (r_in + r_out) / 2 + (a - band) / 2 * (1 if type == "external" else -1)
        cx, cy = sx * rm * math.sin(ang), rm * math.cos(ang)
        lug = Pos(cx, cy, 0) * Cylinder(max(a / 2, d5 / 2 + 0.6), t, align=(Align.CENTER, Align.CENTER, Align.MIN))
        lug -= Pos(cx, cy, 0) * Cylinder(d5 / 2, t * 3)
        ring += lug
    if type == "external":
        ring -= Cylinder(r_in, t * 3)  # keep the bore clear of the lugs
    else:
        ring -= (Cylinder(r_out + 10, t * 3) - Cylinder(r_out, t * 3))  # nothing outside the bore
    where = "shaft" if type == "external" else "bore"
    notes = [f"{'DIN 471 external' if type == 'external' else 'DIN 472 internal'} retaining ring for a Ø{n:g} mm {where}: "
             f"{t:g} mm thick; cut the groove Ø{d2:g} mm, {groove_w:g} mm wide, at least "
             f"{max(1.0, 3 * abs(n - d2) / 2):.1f} mm from the end"]
    checks = []
    if mode == "print":
        notes.append("printed: thickened to 1.2 mm (widen the groove to match); for trying a fit, not for a load")
        buy = None
    else:
        buy = f"Ø{n:g} mm {'DIN 471 external' if type == 'external' else 'DIN 472 internal'} retaining ring"
    return {"shape": ring, "notes": notes, "checks": checks,
            "info": {"groove_d": d2, "groove_w": groove_w, "thickness": t, "free_d": d3}, "buy": buy}


# Socket head cap screw heads (diameter, height), for the printed thumb cap.
SHCS_HEAD = {2: (3.8, 2.0), 2.5: (4.5, 2.5), 3: (5.5, 3.0), 4: (7.0, 4.0), 5: (8.5, 5.0), 6: (10.0, 6.0), 8: (13.0, 8.0)}


# ISO 4762 heads are in SHCS_HEAD; these are ASME B18.3 inch socket head cap screws: (head diameter, head height) in mm.
SHCS_HEAD_INCH = {"#2": (3.56, 2.18), "#4": (4.65, 2.84), "#6": (5.74, 3.51), "#8": (6.86, 4.17), "#10": (7.92, 4.83),
                  "1/4": (9.53, 6.35), "5/16": (11.91, 7.94), "3/8": (14.29, 9.53)}
THUMB_STYLES = ("knurled", "wing", "star")


def thumbscrew(size="M3", style="knurled", head_d=None, height=None, seat=2.0, pocket_fit=0.1, length=None, **_old):
    """A thumb screw cap: a printed head that presses onto a standard socket head cap screw and turns
    it into a thumb screw. The screw drops in from the top, its head sits in a ribbed pocket, and its
    own steel thread does the work. Knurled, winged, or a star knob."""
    tsize, d, p, system = thread_size(size)
    if style == "cap":          # the old name for the knurled cap
        style = "knurled"
    if style not in THUMB_STYLES:
        raise ValueError(f"thumb screw cap style: one of {', '.join(THUMB_STYLES)}")
    if system == "inch":
        key = tsize.split("-")[0]
        if key not in SHCS_HEAD_INCH:
            raise ValueError(f"no socket head size on file for {tsize}: one of {', '.join(SHCS_HEAD_INCH)} or a metric size")
        hd, hh = SHCS_HEAD_INCH[key]
    else:
        hd, hh = SHCS_HEAD.get(d, (1.5 * d + 1.0, d))
    seat = float(seat)
    if not 1.2 <= seat <= 10:
        raise ValueError("under the head: 1.2 to 10 mm of plastic")
    k = float(height) if height else round(hh + seat, 2)
    if k < hh + seat - 0.01:
        k = round(hh + seat, 2)
    dk = float(head_d) if head_d else max(hd + 7.0, round(3.6 * d), 10.0)
    if dk < hd + 4:
        raise ValueError(f"the head must be at least {hd + 4:g} mm across to hold a Ø{hd:g} mm screw head")
    if dk > 80:
        raise ValueError("head diameter: up to 80 mm")
    notes, checks = [], []
    if style == "knurled":
        cap = Cylinder(dk / 2, k, align=(Align.CENTER, Align.CENTER, Align.MIN))
        n = max(12, int(dk * 2.0))
        for i in range(n):
            cap -= Rot(0, 0, 360 * i / n) * Pos(dk / 2 + 0.3, 0, 0) * Cylinder(0.8, k * 3)
    elif style == "star":
        lobes = 5
        cap = Cylinder(dk / 2 * 0.72, k, align=(Align.CENTER, Align.CENTER, Align.MIN))
        for i in range(lobes):
            cap += Rot(0, 0, 360 * i / lobes) * Pos(dk / 2 * 0.72, 0, 0) * Cylinder(dk / 2 * 0.28, k, align=(Align.CENTER, Align.CENTER, Align.MIN))
    else:  # wing
        hub = hd + 5.0
        span = float(head_d) if head_d else max(22.0, 5.5 * d)
        dk = span
        wt = max(2.4, 0.7 * d)
        wh = max(k, min(1.6 * k, k + 6))
        cap = Cylinder(hub / 2, k, align=(Align.CENTER, Align.CENTER, Align.MIN))
        prof = Polygon((0, 0), (span / 2 - 1.5, 0), (span / 2, 1.5), (span / 2, wh - 2), (span / 2 - 2, wh), (hub / 2 + 1, wh), (hub / 2 - 0.5, k), (0, k),
                       align=None)
        wing = extrude(Plane.XZ * prof, amount=wt / 2, both=True)
        cap += wing + Rot(0, 0, 180) * wing
    try:
        cap = chamfer(cap.edges().group_by(Axis.Z)[-1], 0.6)
    except Exception:
        pass
    try:
        cap = chamfer(cap.edges().group_by(Axis.Z)[0], 0.4)
    except Exception:
        pass
    # The screw goes in from the top: its head in a pocket with crush ribs, the shank out of the bottom.
    pr = hd / 2 + float(pocket_fit)
    top = cap.bounding_box().max.Z
    cap -= Pos(0, 0, seat) * Cylinder(pr, top + 1, align=(Align.CENTER, Align.CENTER, Align.MIN))
    cap -= Pos(0, 0, -1) * Cylinder((d + 0.4) / 2, top + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    rib = 0.25
    for i in range(6):
        tri = extrude(Polygon((-0.5, 0.05), (0.5, 0.05), (0, -rib), align=None), amount=hh - 0.6, dir=(0, 0, 1))
        cap += Rot(0, 0, 60 * i) * Pos(0, pr, seat) * tri
    proud = round(k - seat - hh, 2)
    notes.append(f"thumb screw cap for an {tsize} socket head cap screw (head Ø{hd:g} x {hh:g} mm): {style}, Ø{dk:g} x {top:g} mm; "
                 f"the pocket is Ø{2 * pr:g} mm with six {rib:g} mm crush ribs, and the head sits "
                 + ("flush with the top" if abs(proud) < 0.05 else f"{proud:g} mm below the top"))
    notes.append(f"push the screw in from the top until its head seats (a vice or a tap helps), with a drop of CA glue for a "
                 f"cap that never turns on the head; a hex key still fits. The cap takes {seat:g} mm of the screw's length")
    notes.append("print it as it stands, pocket up, no supports")
    if d < 3:
        checks.append("on a screw under M3 the pocket's walls are thin: glue it")
    want = f" x {float(length):g}" if length else ""
    return {"shape": cap.clean(), "notes": notes, "checks": checks,
            "info": {"head_d": round(dk, 2), "height": round(top, 2), "pocket_d": round(2 * pr, 2), "pocket_depth": round(top - seat, 2),
                     "screw_head": [hd, hh], "shank_hole": round(d + 0.4, 2)},
            "buy": f"{tsize}{want} socket head cap screw ({'ASME B18.3' if system == 'inch' else 'ISO 4762'}), {seat:g} mm longer than the thread you need"}


# ---------- Gridfinity ----------

def gridfinity_bin(units_x=1, units_y=1, height=3, wall=1.2, div_x=0, div_y=0, lip=True, magnets=False, screws=False,
                   label=False):
    """A Gridfinity bin: 42 mm grid units, 7 mm height units, feet that drop into any Gridfinity baseplate, and a
    stacking lip so another bin sits on top."""
    from . import gridfinity as gf
    nx, ny, hu = int(units_x), int(units_y), int(height)
    if not (1 <= nx <= 8 and 1 <= ny <= 8 and 2 <= hu <= 20):
        raise ValueError("Gridfinity bin: 1 to 8 units each way, 2 to 20 height units")
    if not 0.8 <= wall <= 3:
        raise ValueError("wall: 0.8 to 3 mm")
    shape = gf.bin_(nx, ny, hu, wall, int(div_x), int(div_y), lip, magnets, screws, label)
    W, L = nx * gf.GRID - gf.GAP, ny * gf.GRID - gf.GAP
    H = hu * gf.HEIGHT_UNIT
    notes = [f"Gridfinity bin {nx} x {ny} x {hu}: {W:g} x {L:g} x {H:g} mm"
             + (f" plus a {gf.LIP[-1][0]:g} mm stacking lip" if lip else "")
             + f", walls {wall:g} mm, inside floor {gf.HEIGHT_UNIT:g} mm up"]
    if div_x or div_y:
        notes.append(f"{(int(div_x) + 1) * (int(div_y) + 1)} pockets")
    if magnets:
        notes.append("6 x 2 mm magnets press into the holes under each foot (four a unit)")
    if label:
        notes.append("a 45° label tab along the back wall, 12 mm deep")
    notes.append("print it standing on its feet, no supports")
    checks = []
    if wall < 1.0:
        checks.append("walls under 1 mm: two perimeters of a 0.4 mm nozzle at most")
    return {"shape": shape, "notes": notes, "checks": checks,
            "info": {"outside": [W, L, H], "units": [nx, ny, hu]}, "buy": None}


def gridfinity_baseplate(units_x=3, units_y=2, magnets=False, extra_x=0.0, extra_y=0.0, drawer_x=0.0, drawer_y=0.0, extra_split=False):
    """A Gridfinity baseplate for bins (and boxes with Gridfinity feet) to drop into: open-bottom, or with a
    floor and magnet holes. It can carry on past the whole units with part cells that fill the gap to the side of a
    drawer where another full unit won't fit, so the plate can't slide: give the extra, or the drawer's inside size."""
    from . import gridfinity as gf
    nx, ny = int(units_x), int(units_y)
    if not (1 <= nx <= 10 and 1 <= ny <= 10):
        raise ValueError("Gridfinity baseplate: 1 to 10 units each way")
    extra, notes, checks = [], [], []
    for axis, n, ex, drawer in (("across", nx, extra_x, drawer_x), ("deep", ny, extra_y, drawer_y)):
        ex, drawer = float(ex or 0), float(drawer or 0)
        if drawer > 0:
            # A drawer size takes over: the plate fills it, less a little so it drops in.
            fits = int((drawer - 0.5) // gf.GRID)
            if fits < 1:
                raise ValueError(f"Gridfinity baseplate: the drawer is {drawer:g} mm {axis}, too small for one 42 mm unit")
            if n > fits:
                raise ValueError(f"Gridfinity baseplate: {n} units {axis} is {n * gf.GRID:g} mm, more than the {drawer:g} mm drawer: {fits} fit")
            ex = drawer - 0.5 - n * gf.GRID
            if ex >= gf.GRID:
                checks.append(f"{axis}: {fits} whole units fit the {drawer:g} mm drawer and this plate has {n}. If this is one of several plates side by side, "
                              "put the drawer size only on the last one; otherwise add units")
                ex = 0.0
        if not 0 <= ex < gf.GRID:
            raise ValueError(f"Gridfinity baseplate: the extra {axis} is 0 to just under 42 mm (a whole unit more is another unit)")
        extra.append(round(ex, 3))
    ex_x, ex_y = extra
    shape = gf.baseplate(nx, ny, magnets, ex_x, ex_y, bool(extra_split))
    if not shape.is_valid or len(shape.solids()) != 1:
        raise ValueError("Gridfinity baseplate: that extra didn't make a clean plate: change it by a millimetre")
    W, L = nx * gf.GRID + ex_x, ny * gf.GRID + ex_y
    bb = shape.bounding_box()
    notes.append(f"Gridfinity baseplate {nx} x {ny}: {W:g} x {L:g} x {bb.size.Z:.2f} mm"
                 + (", with a floor and 6 x 2 mm magnet holes" if magnets else ", open bottom (the lightest kind)"))
    if ex_x or ex_y:
        where = "split between both sides" if extra_split else "on the right and at the back as it prints"
        notes.append("part cells fill the gap: " + " and ".join(f"{e:g} mm {a}" for e, a in ((ex_x, "across"), (ex_y, "deep")) if e) + f", {where}. "
                     "No bin sits on them" + (f"; under {gf.PART_MIN:g} mm they are left solid" if 0 < min(e for e in extra if e) < gf.PART_MIN else ""))
        if drawer_x or drawer_y:
            notes.append("sized 0.5 mm under the drawer so it drops in. Measure the drawer at the bottom, where it is often narrower")
    if W > 256 or L > 256:
        checks.append("bigger than most beds: print it in pieces (a few units each) and lay them side by side, with the extra only on the pieces at the drawer's sides")
    return {"shape": shape, "notes": notes, "checks": checks, "info": {"outside": [round(W, 2), round(L, 2), round(bb.size.Z, 2)]}, "buy": None}

# ---------- Registry ----------

KINDS = {
    "screw": (screw, "Screw or bolt", {"size": "M3", "length": 10.0, "type": "socket", "threads": False, "pitch": None}),
    "nut": (nut, "Nut", {"size": "M3", "type": "hex", "threads": False, "pitch": None}),
    "washer": (washer, "Washer", {"size": "M3", "type": "plain", "id": None, "od": None, "thickness": None}),
    "spacer": (spacer, "Spacer or standoff", {"size": "M3", "length": 10.0, "shape": "hex", "bore": "clearance", "od": None}),
    "insert": (heat_set_insert, "Heat-set insert (reference)", {"size": "M3", "maker": "CNCKitchen"}),
    "compression_spring": (compression_spring, "Compression spring",
                           {"d": 1.0, "od": 10.0, "free_length": 20.0, "coils": 8.0, "wire": "music", "ends": "closed-ground", "working_length": None}),
    "extension_spring": (extension_spring, "Extension spring", {"d": 1.0, "od": 8.0, "body_length": 20.0, "wire": "music"}),
    "torsion_spring": (torsion_spring, "Torsion spring", {"d": 1.0, "od": 10.0, "coils": 5.0, "leg": 15.0, "angle": 90.0, "wire": "music"}),
    "snap_hook": (snap_hook, "Snap-fit hook",
                  {"length": 12.0, "thickness": 1.6, "width": 6.0, "undercut": 1.0, "entry_angle": 30.0, "retention_angle": 90.0}),
    "cable_clip": (cable_clip, "Cable clip", {"cable_d": 6.0, "screw": "M3", "wall": 1.6, "width": 8.0}),
    "tie_mount": (tie_mount, "Cable-tie mount", {"tie_width": 4.8, "tie_thickness": 1.3, "screw": "M3", "size": 20.0}),
    "board_clip": (board_clip, "Board edge clip", {"board_thickness": 1.6, "height": 5.0, "grip": 2.5, "screw": "M3", "length": 10.0}),
    "din_clip": (din_rail_clip, "DIN rail clip", {"length": 40.0, "thickness": 3.0, "screw": "M3"}),
    "spur_gear": (spur_gear, "Spur gear", {"module": 1.0, "teeth": 20, "thickness": 6.0, "pressure_angle": 20.0,
                                           "bore": "round", "bore_d": 5.0, "hub": 0.0, "set_screw": None}),
    "gt2_pulley": (gt2_pulley, "GT2 timing pulley", {"teeth": 20, "belt_width": 6.0, "bore": "round", "bore_d": 5.0,
                                                    "flanges": True, "hub": 7.0, "set_screw": "M3"}),
    "knob": (knob, "Knob", {"diameter": 20.0, "height": 15.0, "shaft": "d", "shaft_d": 6.0, "depth": 10.0, "grip": 24,
                            "pointer": True, "set_screw": None}),
    "button_cap": (button_cap, "Button cap", {"diameter": 10.0, "height": 6.0, "stem_d": 3.5, "stem_depth": 2.5, "panel": 2.0}),
    "hinge": (hinge, "Hinge", {"length": 40.0, "leaf_width": 15.0, "thickness": 2.5, "knuckles": 5, "pin": "filament", "screw": "M3"}),
    "latch": (latch, "Latch with keeper", {"width": 10.0, "reach": 8.0, "undercut": 1.2, "thickness": 1.8}),
    "wheel": (wheel, "Wheel", {"diameter": 40.0, "width": 12.0, "bore": "round", "bore_d": 5.0, "bearing": "608", "hub": 0.0,
                               "set_screw": None, "tread": "flat", "o_ring": 3.0, "holes": 0}),
    "grommet": (grommet, "Grommet", {"hole": 12.0, "panel": 2.0, "cable_d": 6.0, "flange": 2.5, "split": False, "membrane": False}),
    "dowel": (dowel, "Dowel pin", {"diameter": 4.0, "length": 20.0, "fit": "press", "chamfer": None, "chamfer_angle": 45.0,
                                   "ends": "both"}),
    "snap_ring": (snap_ring, "Snap ring (circlip)", {"size": 10.0, "type": "external"}),
    "thumbscrew": (thumbscrew, "Thumb screw cap (for a socket head screw)", {"size": "M3", "style": "knurled", "head_d": None, "height": None,
                                                                              "seat": 2.0, "pocket_fit": 0.1}),
    "gridfinity_bin": (gridfinity_bin, "Gridfinity bin", {"units_x": 1, "units_y": 1, "height": 3, "wall": 1.2, "div_x": 0,
                                                          "div_y": 0, "lip": True, "magnets": False, "screws": False, "label": False}),
    "gridfinity_baseplate": (gridfinity_baseplate, "Gridfinity baseplate", {"units_x": 3, "units_y": 2, "magnets": False, "extra_x": 0.0, "extra_y": 0.0, "extra_split": False, "drawer_x": 0.0, "drawer_y": 0.0}),
    "test_print": (test_print, "Thread and snap test print", {"size": "M8", "clearances": "0.1,0.15,0.2,0.25,0.3", "hooks": "0.6,1.0,1.4"}),
}
# How each part sits on the print bed: a turn (x, y, z degrees) from how it is modelled.
PRINT_ROTATION = {"screw": (180, 0, 0), "snap_hook": (90, 0, 0), "din_clip": (180, 0, 0),
                  "button_cap": (180, 0, 0), "latch": (90, 0, 0),
                  "extension_spring": (0, 0, 0), "torsion_spring": (0, 0, 0), "dowel": (90, 0, 0)}
# Parts that are always printed (no bought version): mode is ignored, and material matters.
PRINTED_ONLY = {"snap_hook", "cable_clip", "tie_mount", "board_clip", "din_clip", "spur_gear", "gt2_pulley", "knob",
                "button_cap", "hinge", "latch", "test_print", "wheel", "gridfinity_bin", "gridfinity_baseplate"}


# The useful printed things (brackets, clamps, holders, repair parts, fan parts) join the same list.
from . import useful as _useful  # noqa: E402

from . import more as _more  # noqa: E402

KINDS.update(_useful.KINDS)
KINDS.update(_more.KINDS)
from . import turning as _turning  # noqa: E402
KINDS.update(_turning.KINDS)
from . import dust as _dust  # noqa: E402
KINDS.update(_dust.KINDS)
PRINTED_ONLY |= set(_useful.KINDS) | set(_more.KINDS) | set(_turning.KINDS) | set(_dust.KINDS) | {"thumbscrew"}

# What each part is filed under on the page, and other words people look for it by.
GROUPS = {
    "Batteries": ["battery_holder", "cell_pack_holder", "battery_caddy"],
    "Fasteners": ["screw", "nut", "washer", "spacer", "insert", "thumbscrew", "dowel", "snap_ring"],
    "Springs": ["compression_spring", "extension_spring", "torsion_spring"],
    "Mounts and brackets": ["shelf_bracket", "corner_brace", "pipe_clamp", "pegboard_hook", "wall_pocket", "french_cleat"],
    "Cable management": ["cable_clip", "tie_mount", "cable_comb", "raceway", "desk_grommet", "grommet", "cable_clamp"],
    "Workshop": ["bit_holder", "tool_rack", "sanding_block", "drill_guide"],
    "Storage": ["ammo_box", "gridfinity_bin", "gridfinity_baseplate", "drawer_organizer"],
    "Electronics": ["board_clip", "din_clip", "button_cap"],
    "Repairs": ["appliance_knob", "knob", "foot", "end_cap", "shim", "hole_plug"],
    "Labels": ["label_plate"],
    "Hinges, latches and clips": ["hinge", "latch", "snap_hook"],
    "Wheels and gears": ["wheel", "handwheel", "rc_wheel", "spur_gear", "gt2_pulley"],
    "Shafts and bearings": ["shaft_collar", "shaft_coupler", "bearing_block", "belt_clamp"],
    "Fans": ["fan_guard", "fan_adapter"],
    **_more.GROUPS,
    "Test prints": ["test_print"],
}
WORDS = {
    "screw": "bolt machine screw cap screw fastener", "nut": "hex nut square nut", "washer": "fender penny", "spacer": "standoff",
    "insert": "heat set threaded brass", "thumbscrew": "thumb knob wing screw cap shcs socket head", "dowel": "pin peg", "snap_ring": "circlip retaining ring e-clip",
    "shelf_bracket": "shelf support angle", "corner_brace": "angle bracket l bracket", "pipe_clamp": "conduit tube saddle strap p-clip",
    "pegboard_hook": "peg board hanger", "wall_pocket": "phone holder remote holder wall mount cradle dock",
    "din_clip": "din rail mount ts35", "cable_clip": "wire clip cord", "tie_mount": "zip tie cable tie anchor",
    "cable_comb": "wire organiser organizer", "raceway": "cable channel trunking duct cover", "desk_grommet": "cable hole cover pass through",
    "grommet": "rubber bushing strain", "bit_holder": "drill bit screwdriver bit stand pen holder", "tool_rack": "screwdriver holder wall tool holder",
    "sanding_block": "sandpaper", "drill_guide": "drill jig bushing", "gridfinity_bin": "bin organiser organizer", "gridfinity_baseplate": "grid base drawer filler partial gap",
    "drawer_organizer": "tray divider organiser bin", "battery_caddy": "battery holder aa aaa 18650 storage", "knob": "dial handle",
    "foot": "feet leg pad bumper riser", "end_cap": "tube plug cap chair leg extrusion", "shim": "spacer wedge packer", "hole_plug": "blanking plug cover",
    "button_cap": "switch cap", "hinge": "leaf hinge", "latch": "catch", "snap_hook": "snap fit cantilever", "board_clip": "pcb clip",
    "spur_gear": "gear cog", "gt2_pulley": "belt pulley timing", "wheel": "roller caster bearing", "fan_guard": "fan grill grille cover",
    "fan_adapter": "fan duct reducer", "compression_spring": "coil spring", "extension_spring": "tension spring", "torsion_spring": "",
    "test_print": "tolerance calibration", "battery_holder": "battery compartment holder case 18650 aa aaa 9v cell contacts protected", "label_plate": "name plate tag sign nameplate keychain key fob plant marker valve tag text",
}
WORDS.update(_more.WORDS)
WORDS.update(_turning.WORDS)
WORDS.update(_dust.WORDS)
GROUP_OF = {k: g for g, ks in GROUPS.items() for k in ks}
RANK = {k: i for ks in GROUPS.values() for i, k in enumerate(ks)}       # the order within a group


_CACHE: dict = {}


def make(kind: str, **params) -> dict:
    """Build a part (the last few are kept, so a download after a preview is instant)."""
    import copy
    import json
    key = json.dumps([kind, params], sort_keys=True, default=str)
    if key not in _CACHE:
        _CACHE[key] = _make(kind, **params)
        while len(_CACHE) > 12:
            _CACHE.pop(next(iter(_CACHE)))
    r = _CACHE[key]
    return {**r, "notes": list(r["notes"]), "checks": list(r["checks"]), "info": copy.deepcopy(r["info"])}


def bed_chamfer(shape, size: float, rotation=None):
    """(the shape with a 45° chamfer on the edges that sit on the bed, the size that went on or 0).
    The bed is the bottom as modelled, or as turned for printing. Each solid that touches the bed
    gets its own; a size the edges won't take is halved once before giving up."""
    from build123d import Compound, Rot, Solid
    turned = Rot(*rotation) * shape if rotation and any(rotation) else shape
    z0 = turned.bounding_box().min.Z
    solids = turned.solids()
    if not solids:
        return shape, 0.0
    def checked(got, so):
        if not got.is_valid or len(got.solids()) != 1 or not so.volume * 0.9 < got.volume < so.volume:
            raise ValueError
        return got.solids()[0]

    def all_edges(so, c):
        return checked(so.chamfer(c, None, [e for e in so.edges() if e.bounding_box().max.Z < z0 + 1e-4]), so)

    def outer_edges(so, c):
        faces = [f for f in so.faces() if f.bounding_box().max.Z < z0 + 1e-4]
        return checked(so.chamfer(c, None, [e for f in faces for e in f.outer_wire().edges()]), so)

    def by_cutting(so, c):
        # Where the edge itself won't chamfer: cut a ring away from around each face on the bed.
        from build123d import Face, Pos, Solid, extrude
        got = so
        for f in [f for f in so.faces() if f.bounding_box().max.Z < z0 + 1e-4]:
            rim = f.outer_wire()
            inner = rim.offset_2d(-c)
            inner = inner if not isinstance(inner, list) else inner[0]
            core = Solid.make_loft([inner, Pos(0, 0, c) * rim])
            got = got - (extrude(Face(rim), amount=c, dir=(0, 0, 1)) - core)
        return checked(got, so)

    for way, c in ((all_edges, size), (outer_edges, size), (by_cutting, size), (all_edges, size / 2)):
        out, any_done, ok = [], False, True
        for so in solids:
            if so.bounding_box().min.Z > z0 + 1e-4:
                out.append(so)
                continue
            try:
                out.append(way(so, c))
                any_done = True
            except Exception:
                ok = False
                break
        if ok and any_done:
            done = out[0] if len(out) == 1 else Compound(children=out)
            if rotation and any(rotation):
                done = _unturn(done, rotation)
            return done, c
    return shape, 0.0


def _mm(v) -> float:
    from . import sizes
    return sizes.parse(v)[0]


# A fit test is the part's one critical feature, cut out of the real part at three fits and laid in
# a row: {kind: (the setting that is the fit, where the feature is)}. Where: a function of the
# settings and the built part giving (x, y, radius, z from, z to); None for z means the part's bottom.
FIT_TESTS = {
    "appliance_knob": ("fit", lambda p, r: (0, 0, _mm(p["shaft_d"]) / 2 + 4.6, None, 6.0)),
    "knob": ("clearance", lambda p, r: (0, 0, float(p["shaft_d"]) / 2 + 4.0, None, 6.0)),
    "handwheel": ("fit", lambda p, r: (0, 0, r["info"]["hub_d"] / 2, None, 6.0)),
    "shaft_collar": ("fit", lambda p, r: (0, 0, _mm(p["shaft_d"]) / 2 + 3.2, None, 6.0)),
    "shaft_coupler": ("fit", lambda p, r: (0, 0, _mm(p["shaft_a"]) / 2 + 3.2, None, 6.0)),
    "bearing_block": ("fit", lambda p, r: (0, r["info"]["centre_height"], r["info"]["seat"] / 2 + 3.0, r["size"][2] - 6.0, 6.0)),
    "rc_wheel": ("fit", lambda p, r: (0, 0, max(_mm(p["hex"]) * 0.58 + 2.5, _mm(p["axle_d"]) / 2 + 3.5),
                                      r["info"]["width"] - r["info"]["mounting_face_from_inner_edge"] - 1.6, float(p["hex_depth"]) + 1.6)),
    "spur_gear": ("clearance", lambda p, r: (0, 0, float(p["bore_d"]) / 2 + 4.0, None, 6.0)),
    "dust_connector": ("fit", _dust.fit_region),
    "cell_pack_holder": ("fit", lambda p, r: (r["info"]["centres"][0][0], r["info"]["centres"][0][1], r["info"]["pocket"] / 2 + 1.6, None, 6.0)),
}


def _fit_test(kind: str, fn, label: str, defaults: dict, clean: dict) -> dict:
    """Three small pieces to print in ten minutes: the feature at a tighter fit, the fit asked for,
    and a looser one, told apart by one, two or three notches."""
    from build123d import Align, Compound, Cylinder, Pos
    setting, where = FIT_TESTS[kind]
    if kind == "rc_wheel":
        clean = {**clean, "piece": "wheel (rigid plastic)"}
    full = {**defaults, **clean}
    mid = float(full.get(setting) or 0)
    fits = [round(mid + d, 3) for d in (-0.1, 0.0, 0.1)]
    if fits[0] < 0:
        fits = [0.0, 0.1, 0.2] if mid < 0.1 else fits
    pieces, said, x_at = [], [], 0.0
    for i, f in enumerate(fits):
        try:
            r = fn(**{**clean, setting: f})
        except ValueError as e:
            raise ValueError(f"fit test at {f:g} mm: {e}") from None
        bb = r["shape"].bounding_box()
        r["size"] = [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)]
        x, y, rad, z0, h = where({**full, setting: f}, r)
        z0 = bb.min.Z if z0 is None else z0
        tall = h - 1.0 + i                              # 5, 6 and 7 mm: the shortest is the tightest
        cut = r["shape"] & (Pos(x, y, z0 + (h - tall if z0 > bb.min.Z + 0.01 else 0)) * Cylinder(rad, tall, align=(Align.CENTER, Align.CENTER, Align.MIN)))
        if cut is None or not cut.solids():
            raise ValueError(f"{label}: the fit test came out empty")
        piece = max(cut.solids(), key=lambda q: q.volume)
        pb = piece.bounding_box()
        cx = (pb.min.X + pb.max.X) / 2
        for j in range(i + 1):                          # one, two or three notches in its edge
            nick = Pos(cx + (j - i / 2) * 2.6, pb.max.Y, pb.min.Z - 1) * Cylinder(1.2, pb.size.Z + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
            nicked = piece - nick
            if nicked.is_valid and len(nicked.solids()) == 1:
                piece = nicked.solids()[0]
        piece = Pos(x_at - pb.min.X, -(pb.min.Y + pb.max.Y) / 2, -pb.min.Z) * piece
        x_at += pb.size.X + 4.0
        pieces.append(piece)
        said.append(f"{f:g} mm ({i + 1} notch{'es' if i else ''})")
    shape = Compound(children=pieces)
    bb = shape.bounding_box()
    return {"shape": shape, "kind": kind, "label": label + ": fit test", "buy": None,
            "size": [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)],
            "notes": [f"fit test for the {label.lower()}: the part of it that has to fit, cut from the real part at three fits and laid in a row: " + ", ".join(said),
                      "one notch in its edge is the tightest, three the loosest (and where the part is thick enough, tighter is shorter). Print it, try each on the real shaft, hex, bearing or cell, "
                      "and type the fit of the one you like into the part before printing it whole",
                      "print as it lies with the same plastic, layer height and walls you will use for the part: fit changes with all three"],
            "checks": [] if all(p.is_valid for p in pieces) else ["a test piece came out with a modelling flaw"],
            "info": {"fits": fits, "setting": setting}}


def mark_top(shape, text: str):
    """(the shape with the text cut into its biggest upward flat, the text's height or 0). The text is
    put where it lies wholly on the flat, clear of holes and edges, as big as fits up to 8 mm."""
    from build123d import GeomType, Pos, Rectangle, Rot
    from .more import _engrave
    flats = [f for f in shape.faces() if f.geom_type == GeomType.PLANE and f.normal_at().Z > 0.999 and f.area > 20]
    for face in sorted(flats, key=lambda f: -f.area)[:3]:
        bb = face.bounding_box()
        z = bb.max.Z
        turns = (0.0, 90.0) if bb.size.X >= bb.size.Y else (90.0, 0.0)
        spots = [(bb.min.X + bb.size.X * fx, bb.min.Y + bb.size.Y * fy) for fx, fy in
                 ((0.5, 0.5), (0.5, 0.25), (0.5, 0.75), (0.25, 0.5), (0.75, 0.5), (0.25, 0.25), (0.75, 0.75), (0.25, 0.75), (0.75, 0.25),
                  (0.5, 0.12), (0.5, 0.88), (0.12, 0.5), (0.88, 0.5))]
        for size in (8.0, 6.0, 5.0, 4.0, 3.0):
            w, h = len(text) * 0.66 * size + 2.0, size * 1.3 + 2.0
            for turn in turns:
                if (w if turn == 0 else h) > bb.size.X or (h if turn == 0 else w) > bb.size.Y:
                    continue
                for x, y in spots:
                    pad = Pos(x, y, z) * (Rot(0, 0, turn) * Rectangle(w, h)).face()
                    try:
                        on = face & pad
                        if on is None or abs(on.area - pad.area) > 0.01 * pad.area:
                            continue
                        got = _engrave(shape, text, size, x, y, z, turn=turn)
                    except Exception:
                        continue
                    if got.is_valid and len(got.solids()) == len(shape.solids()) and got.volume < shape.volume:
                        return got, size
    return shape, 0.0


def _unturn(shape, rotation):
    from build123d import Rot
    return Rot(*rotation).inverse() * shape


def _make(kind: str, **params) -> dict:
    """Build a part. Unknown settings are an error, so a typo doesn't pass silently."""
    if kind not in KINDS:
        raise ValueError(f"part: one of {', '.join(KINDS)}")
    fn, label, defaults = KINDS[kind]
    import inspect
    allowed = set(inspect.signature(fn).parameters)
    # Mode, clearance and material only mean something to some parts: drop them for the rest.
    params = {k: v for k, v in params.items() if k in allowed or k not in ("mode", "clearance", "material", "threads")}
    foot = 0.0
    if "bottom_chamfer" not in allowed:               # every part can have its bed edge chamfered
        try:
            foot = float(params.pop("bottom_chamfer", 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("bottom chamfer: a size in mm, 0 for none") from None
        if not 0 <= foot <= 3:
            raise ValueError(f"bottom edge chamfer: {foot:g} mm ({foot / 25.4:.3g} in) is too big. It only has to hide the first layer's squish: "
                             "0 to 3 mm (0 to 0.118 in), and 0.4 mm (0.016 in) is usual")
        if kind not in PRINTED_ONLY and params.get("mode") != "print":
            foot = 0.0                                # a bought part, drawn for reference
    if params.pop("fit_test", False) not in (False, None, "", 0, "false"):
        if kind not in FIT_TESTS:
            raise ValueError(f"{label}: there is no fit test for this part")
        for k in ("bottom_chamfer", "top_chamfer", "engrave_text"):
            params.pop(k, None)
        return _fit_test(kind, fn, label, defaults, {k: v for k, v in params.items() if v is not None and v != ""})
    crown, stamp = 0.0, ""
    if "top_chamfer" not in allowed:                  # and its top edge broken, and a few words cut into its top
        try:
            crown = float(params.pop("top_chamfer", 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("top chamfer: a size in mm, 0 for none") from None
        if not 0 <= crown <= 5:
            raise ValueError("top edge chamfer: 0 to 5 mm (0 to 0.197 in)")
    if "engrave_text" not in allowed:
        stamp = str(params.pop("engrave_text", "") or "").strip()
        if len(stamp) > 24:
            raise ValueError("text on the part: up to 24 characters")
    if kind not in PRINTED_ONLY and params.get("mode") != "print":
        crown, stamp = 0.0, ""
    extra = set(params) - allowed
    if extra:
        raise ValueError(f"{label}: unknown setting(s) {', '.join(sorted(extra))}")
    clean = {k: v for k, v in params.items() if v is not None and v != ""}
    if clean.get("mode") not in (None, "reference", "print"):
        raise ValueError("mode: reference or print")
    r = fn(**clean)
    if foot > 0:
        r["shape"], done = bed_chamfer(r["shape"], foot, PRINT_ROTATION.get(kind))
        if done:
            r["notes"].append(f"a {done:g} mm 45° chamfer on the edge that sits on the bed, against elephant's foot")
        else:
            r["checks"].append("the bottom edge chamfer was left off: this shape's bottom edge wouldn't take one")
    if crown > 0:
        from build123d import Rot
        flipped, done = bed_chamfer(Rot(180, 0, 0) * r["shape"], crown)
        if done:
            r["shape"] = Rot(180, 0, 0) * flipped
            r["notes"].append(f"a {done:g} mm 45° chamfer on the top edges")
        else:
            r["checks"].append("the top edge chamfer was left off: this shape's top edges wouldn't take one")
    if stamp:
        marked, size = mark_top(r["shape"], stamp)
        if size:
            r["shape"] = marked
            r["notes"].append(f"'{stamp}' cut 0.5 mm into the biggest flat on top, {size:g} mm tall")
        else:
            r["checks"].append(f"'{stamp}' was left off: there is no flat on top big enough for it, even at 3 mm tall")
    shape = r["shape"]
    if not shape.is_valid:
        r["checks"].append("the solid came out with a modelling flaw: check it before printing")
    r["kind"], r["label"] = kind, label
    bb = shape.bounding_box()
    r["size"] = [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)]
    return r


def write(kind: str, folder, stl: bool = True, **params) -> dict:
    """STEP (and STL) of the part, and a notes file."""
    from pathlib import Path
    from build123d import export_step, export_stl
    r = make(kind, **params)
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    stem = kind
    export_step(r["shape"], str(out / f"{stem}.step"))
    files = {"step": str(out / f"{stem}.step")}
    if stl:
        export_stl(r["shape"], str(out / f"{stem}.stl"), tolerance=0.01, angular_tolerance=0.2)
        files["stl"] = str(out / f"{stem}.stl")
    if r.get("inlay") is not None:   # a second-colour body, in place with the first
        export_step(r["inlay"], str(out / f"{stem}_second_colour.step"))
        if stl:
            export_stl(r["inlay"], str(out / f"{stem}_second_colour.stl"), tolerance=0.01, angular_tolerance=0.2)
    lines = [f"# {r['label']}", ""] + [f"- {n}" for n in r["notes"]] + [f"- check: {c}" for c in r["checks"]]
    lines += ["", "Settings: " + ", ".join(f"{k}={v}" for k, v in params.items())]
    (out / "notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    files["notes"] = str(out / "notes.md")
    return {**r, "files": files}


# ---------- What the page needs to draw a form for each part ----------

SIZES_METRIC = ["M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12"]
SIZES_INCH = ["#2-56", "#4-40", "#6-32", "#8-32", "#10-24", "#10-32", "1/4-20", "5/16-18", "3/8-16"]
LABELS = {
    "size": ("Size", "text"), "length": ("Length", "len"), "type": ("Type", "select"), "threads": ("Model the threads", "bool"),
    "pitch": ("Pitch (blank for standard)", "len"), "id": ("Inside diameter (custom)", "len"), "od": ("Outside diameter", "len"),
    "thickness": ("Thickness", "len"), "shape": ("Shape", "select"), "bore": ("Bore", "select"), "maker": ("Maker", "select"),
    "d": ("Wire diameter", "len"), "free_length": ("Free length", "len"), "coils": ("Coils (total)", "num"), "wire": ("Wire", "select"),
    "ends": ("Ends", "select"), "working_length": ("Working length (optional)", "len"), "body_length": ("Body length", "len"),
    "leg": ("Leg length", "len"), "angle": ("Angle between legs, °", "num"), "width": ("Width", "len"), "undercut": ("Undercut", "len"),
    "entry_angle": ("Entry angle, °", "num"), "retention_angle": ("Retention angle, ° (90 holds for good)", "num"),
    "cable_d": ("Cable diameter", "len"), "screw": ("Screw", "select"), "wall": ("Wall", "len"), "tie_width": ("Tie width", "len"),
    "tie_thickness": ("Tie thickness", "len"), "board_thickness": ("Board thickness", "len"), "height": ("Board height above foot", "len"),
    "grip": ("Grip depth", "len"),
    "module": ("Module", "num"), "teeth": ("Teeth", "num"), "pressure_angle": ("Pressure angle, °", "num"),
    "bore_d": ("Bore", "len"), "hub": ("Hub length (0 for none)", "len"), "set_screw": ("Set screw", "select"),
    "belt_width": ("Belt width", "len"), "flanges": ("Flanges", "bool"), "diameter": ("Diameter", "len"),
    "shaft": ("Shaft", "select"), "shaft_d": ("Shaft diameter", "len"), "depth": ("Hole depth", "len"),
    "pointer": ("Pointer line", "bool"), "stem_d": ("Switch actuator diameter", "len"), "stem_depth": ("Socket depth", "len"),
    "panel": ("Panel thickness", "len"), "leaf_width": ("Leaf width", "len"), "knuckles": ("Knuckles", "num"),
    "pin": ("Pin", "select"), "reach": ("Reach", "len"), "clearances": ("Clearances to try (mm, commas)", "text"),
    "hooks": ("Hook undercuts to try (mm, commas)", "text"),
}


# Where one setting name means something else for a part.
KIND_LABELS = {("knob", "height"): ("Height", "len"), ("knob", "grip"): ("Grip ridges (0 for none)", "num"),
               ("button_cap", "height"): ("Height", "len"), ("button_cap", "diameter"): ("Cap diameter", "len"),
               ("spacer", "od"): ("Across (blank for stock)", "len"),
               ("gridfinity_bin", "units_x"): ("Grid units across (42 mm)", "num"),
               ("gridfinity_bin", "units_y"): ("Grid units deep (42 mm)", "num"),
               ("gridfinity_bin", "height"): ("Height units (7 mm)", "num"), ("gridfinity_bin", "wall"): ("Wall", "len"),
               ("gridfinity_bin", "div_x"): ("Dividers across", "num"), ("gridfinity_bin", "div_y"): ("Dividers front to back", "num"),
               ("gridfinity_bin", "lip"): ("Stacking lip", "bool"), ("gridfinity_bin", "magnets"): ("Magnet holes (6 x 2)", "bool"),
               ("gridfinity_bin", "screws"): ("M3 screw holes", "bool"), ("gridfinity_bin", "label"): ("Label tab", "bool"),
               ("gridfinity_baseplate", "units_x"): ("Grid units across (42 mm)", "num"),
               ("gridfinity_baseplate", "units_y"): ("Grid units deep (42 mm)", "num"),
               ("gridfinity_baseplate", "magnets"): ("Floor with magnet holes", "bool"),
               ("gridfinity_baseplate", "extra_x"): ("Extra across, as part cells (fills a gap)", "len"),
               ("gridfinity_baseplate", "extra_y"): ("Extra deep, as part cells", "len"),
               ("gridfinity_baseplate", "extra_split"): ("Split the extra between both sides", "bool"),
               ("gridfinity_baseplate", "drawer_x"): ("Or the drawer's inside width (0: not used)", "len"),
               ("gridfinity_baseplate", "drawer_y"): ("Or the drawer's inside depth (0: not used)", "len"),
               ("wheel", "bore_d"): ("Axle diameter", "len"), ("wheel", "hub"): ("Hub length (0 for none)", "len"),
               ("wheel", "o_ring"): ("O-ring cord", "len"), ("wheel", "holes"): ("Lightening holes (0 for none)", "num"),
               ("wheel", "bore"): ("Bore", "select"), ("wheel", "bearing"): ("Bearing", "select"), ("wheel", "tread"): ("Tread", "select"),
               ("grommet", "hole"): ("Panel hole", "len"), ("grommet", "panel"): ("Panel thickness", "len"),
               ("grommet", "cable_d"): ("Cable diameter", "len"), ("grommet", "flange"): ("Flange (each side of the hole)", "len"),
               ("grommet", "split"): ("Split down one side", "bool"), ("grommet", "membrane"): ("Membrane to pierce", "bool"),
               ("dowel", "fit"): ("Fit", "select"), ("dowel", "chamfer"): ("Chamfer (blank: about 10% of Ø)", "len"),
               ("dowel", "chamfer_angle"): ("Chamfer angle from the axis, ° (45 plain, 15 lead-in)", "num"),
               ("dowel", "ends"): ("Chamfered ends", "select"), ("snap_ring", "size"): ("Shaft or bore", "select"),
               ("snap_ring", "type"): ("Type", "select"), ("thumbscrew", "style"): ("Cap", "select"),
               ("thumbscrew", "size"): ("Screw size", "text"),
               ("thumbscrew", "head_d"): ("Cap diameter or wing span (blank: standard)", "len"),
               ("thumbscrew", "height"): ("Cap height (blank: the screw head plus what's under it)", "len"),
               ("thumbscrew", "seat"): ("Plastic under the screw's head", "len"),
               ("thumbscrew", "pocket_fit"): ("Pocket fit (added to the head's radius)", "len"), ("test_print", "size"): ("Thread", "text")}


def catalog() -> dict:
    """Each part's fields, defaults and choices, for the page's form."""
    choices = {
        ("screw", "type"): list(SCREW_TYPES), ("nut", "type"): list(NUT_TYPES), ("washer", "type"): list(WASHER_TYPES),
        ("spacer", "shape"): ["hex", "round"], ("spacer", "bore"): ["clearance", "thread", "insert"],
        ("insert", "maker"): ["CNCKitchen", "ruthex", "McMaster-Carr", "Hilitchi", "AE-SamZhihui"],
        ("compression_spring", "ends"): ["closed-ground", "closed", "open"],
        ("spur_gear", "bore"): ["round", "d", "none"], ("gt2_pulley", "bore"): ["round", "d"],
        ("spur_gear", "set_screw"): ["", "M2", "M2.5", "M3", "M4"], ("gt2_pulley", "set_screw"): ["", "M2", "M2.5", "M3", "M4"],
        ("knob", "set_screw"): ["", "M2", "M2.5", "M3"], ("knob", "shaft"): ["d", "round", "knurled"],
        ("hinge", "pin"): ["filament", "M3"],
        ("wheel", "bore"): ["round", "d", "bearing"], ("wheel", "bearing"): list(BEARINGS),
        ("wheel", "set_screw"): ["", "M2", "M2.5", "M3", "M4"], ("wheel", "tread"): ["flat", "rounded", "o-ring", "v-groove"],
        ("dowel", "fit"): ["press", "slip"], ("dowel", "ends"): ["both", "one", "none"], ("snap_ring", "type"): ["external", "internal"],
        ("snap_ring", "size"): sorted(set(RINGS_EXTERNAL) | set(RINGS_INTERNAL)),
        ("thumbscrew", "style"): list(THUMB_STYLES),
        **_useful.CHOICES, **_more.CHOICES, **_turning.CHOICES, **_dust.CHOICES,
    }
    out = {}
    for kind, (fn, label, defaults) in KINDS.items():
        fields = []
        for name, default in defaults.items():
            lab, typ = KIND_LABELS.get((kind, name)) or _useful.KIND_LABELS.get((kind, name)) or _more.KIND_LABELS.get((kind, name)) or _turning.KIND_LABELS.get((kind, name)) or _dust.KIND_LABELS.get((kind, name)) or LABELS.get(name, (name.replace("_", " ").capitalize(), "len"))
            opts = choices.get((kind, name))
            if name == "wire":
                opts = list(WIRE)
            if name == "screw":
                opts = list(SCREWS)
            f = {"name": name, "label": lab, "type": "select" if opts else typ, "default": default}
            if opts:
                f["options"] = opts
            if (kind, name) in _dust.WHEN:                 # only shown when another setting has one of these values
                f["when"] = _dust.WHEN[(kind, name)]
            if name == "size" and kind != "snap_ring":
                f["options"] = SIZES_METRIC + SIZES_INCH
                f["type"] = "text"
            if typ == "text" and name != "size":
                f.pop("options", None)
                f["type"] = "text"
                f["options"] = []
            fields.append(f)
        import inspect
        params = inspect.signature(fn).parameters
        if not any(f["name"] == "bottom_chamfer" for f in fields):
            fields.append({"name": "bottom_chamfer", "label": "Bottom edge chamfer, 45° (against elephant's foot; 0.4 mm or 0.016 in is usual, 0: none)",
                           "type": "len", "default": 0.0})
        if kind in FIT_TESTS:
            fields.append({"name": "fit_test", "label": "Fit test: just the part that has to fit, at three fits (a ten minute print)", "type": "bool", "default": False})
        if "top_chamfer" not in params and not any(f["name"] == "top_chamfer" for f in fields):
            fields.append({"name": "top_chamfer", "label": "Top edge chamfer, 45° (0: none)", "type": "len", "default": 0.0})
        if "engrave_text" not in params and "text" not in params and not any(f["name"] == "engrave_text" for f in fields):
            fields.append({"name": "engrave_text", "label": "Words cut into the top (a size, a part number, a name)", "type": "text", "default": "", "options": []})
        out[kind] = {"label": label, "fields": fields, "printed_only": kind in PRINTED_ONLY,
                     "presets": _dust.PRESETS if kind == "dust_connector" else None,
                     "modes": "mode" in params, "material": "material" in params,
                     "doc": " ".join((fn.__doc__ or "").strip().split("\n\n")[0].split()),
                     "group": GROUP_OF.get(kind, "Other"), "words": WORDS.get(kind, ""), "rank": RANK.get(kind, 999)}
    return {"kinds": out, "groups": list(GROUPS), "materials": list(PLASTIC), "wires": {k: v["name"] for k, v in WIRE.items()}}
