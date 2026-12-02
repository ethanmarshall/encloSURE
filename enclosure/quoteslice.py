"""Slicing for PrintQuote: one uploaded part (binary STL) through PrusaSlicer, for real print time and
filament in a quote.

PrintQuote (https://github.com/ethanmarshall/printquote) is served by this site at /quote/ and calls
/api/slice for every FDM part. The part arrives already oriented and resting on z = 0 (PrintQuote
does the orienting); here it is moved to the middle of the bed, sliced with the chosen printer's
speeds (plate.SPEEDS) and thrown away. Nothing is kept on the server.
"""

from __future__ import annotations

import struct
import tempfile
from pathlib import Path

from . import plate

MAX_BYTES = 80 * 1024 * 1024  # about 1.6 million triangles
NAMES = {
    "prusa-mk4": "Prusa MK4",
    "prusa-mini": "Prusa MINI",
    "bambu-x1": "Bambu Lab X1 Carbon",
    "bambu-h3c": "Bambu Lab H3C",
    "ender-3": "Creality Ender-3",
    "prusa-xl": "Prusa XL",
    "voron-350": "Voron 2.4 350",
}


def info() -> dict:
    """What PrintQuote shows in its settings: whether the slicer is here, the printers and the materials."""
    return {
        "slicer": bool(plate.slicer()),
        "printers": [{"id": k, "name": NAMES.get(k, k), "bed": list(v), "tuned": k in plate.SPEEDS} for k, v in plate.BEDS.items()],
        "materials": list(plate.DENSITY),
    }


def centered_stl(data: bytes, bed: tuple[float, float]) -> bytes:
    """The binary STL moved so its footprint is centred on the bed and it rests on z = 0."""
    if len(data) < 84:
        raise ValueError("not an STL file")
    n = struct.unpack_from("<I", data, 80)[0]
    if n == 0 or 84 + n * 50 != len(data):
        raise ValueError("send a binary STL (its size does not match its triangle count)")
    import numpy as np

    rec = np.dtype([("normal", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    tris = np.frombuffer(data, dtype=rec, count=n, offset=84).copy()
    v = tris["v"]
    if not np.isfinite(v).all():
        raise ValueError("the STL has invalid coordinates")
    lo, hi = v.reshape(-1, 3).min(axis=0), v.reshape(-1, 3).max(axis=0)
    size = hi - lo
    if size[0] > bed[0] or size[1] > bed[1]:
        raise ValueError(f"the part ({size[0]:.0f} x {size[1]:.0f} mm) is bigger than the bed ({bed[0]:g} x {bed[1]:g} mm)")
    shift = np.array([bed[0] / 2 - (lo[0] + hi[0]) / 2, bed[1] / 2 - (lo[1] + hi[1]) / 2, -lo[2]], dtype="<f4")
    tris["v"] = v + shift
    # Real facet normals. Besides being correct, they matter for PrusaSlicer (admesh) telling binary
    # from ASCII: it reads a file whose bytes are all below 128 as ASCII, which an STL with zero
    # normals and some coordinates can be.
    v = tris["v"]
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    length = np.linalg.norm(n, axis=1, keepdims=True)
    tris["normal"] = np.divide(n, length, out=np.zeros_like(n), where=length > 0)
    return data[:84] + tris.tobytes()


def slice_stl(data: bytes, *, printer: str = "", bed: tuple[float, float] | None = None, height: float | None = None,
              material: str = "PLA", layer: float = 0.2, infill: float = 15, supports: bool = False, perimeters: int = 2,
              pattern: str | None = None, top: int | None = None, bottom: int | None = None, breakdown: bool = False) -> dict:
    """PrusaSlicer's numbers for one part, or ValueError / RuntimeError with the reason."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"the part is over {MAX_BYTES // (1024 * 1024)} MB")
    if printer:
        if printer not in plate.BEDS:
            raise ValueError(f"printer: one of {', '.join(plate.BEDS)}")
        bed = tuple(float(x) for x in plate.BEDS[printer])
    if not bed:
        raise ValueError("give a printer or a bed size")
    if not all(50 <= b <= 1000 for b in bed):
        raise ValueError("bed: 50 to 1000 mm each way")
    if material not in plate.DENSITY:
        raise ValueError(f"material: one of {', '.join(plate.DENSITY)}")
    if not 0.03 <= layer <= 0.8:
        raise ValueError("layer: 0.03 to 0.8 mm")
    if not 0 <= infill <= 100:
        raise ValueError("infill: 0 to 100 %")
    if not 1 <= perimeters <= 12:
        raise ValueError("perimeters: 1 to 12")
    if height is not None and not 20 <= height <= 1000:
        raise ValueError("height: 20 to 1000 mm")
    if pattern is not None and pattern not in plate.PATTERNS:
        raise ValueError(f"pattern: one of {', '.join(plate.PATTERNS)}")
    for name, v in (("top", top), ("bottom", bottom)):
        if v is not None and not 0 <= v <= 30:
            raise ValueError(f"{name}: 0 to 30 layers")
    if not plate.slicer():
        raise RuntimeError("PrusaSlicer is not installed on this server")
    stl = centered_stl(data, bed)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "part.stl"
        path.write_bytes(stl)
        r = plate.slice_numbers(path, material, layer=layer, infill=infill, bed=bed, printer=printer or None,
                                supports=supports, perimeters=perimeters, height=height, pattern=pattern, top=top,
                                bottom=bottom, breakdown=breakdown)
    if not r:
        raise RuntimeError(f"PrusaSlicer did not slice it: {plate.LAST_ERROR[-300:] or 'no reason given'}")
    out = {"hours": r["hours"], "time": r["time"], "grams": r["grams"], "filament_m": r["filament_m"], "settings": r["settings"]}
    if "breakdown" in r:
        out["breakdown"] = r["breakdown"]
    return out
