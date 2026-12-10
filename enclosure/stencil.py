"""Stencils: text, a picture or a document turned into a flat plate with the shapes cut through it.

The work is done on a fine pixel grid (about 0.06 to 0.125 mm a pixel), then traced back to outlines:

1. The source becomes a greyscale picture: text is drawn with a font, a picture is read as it is, a
   PDF page is rendered, and a Word or text document gives its text. Dark parts become the holes
   (``invert`` swaps that).
2. It's cropped to what's there, scaled to fit the size asked for, smoothed and thresholded (Otsu's
   method when no threshold is given). Specks too small to matter are dropped, and cuts can be
   thickened so thin strokes survive printing.
3. A border (with rounded corners, and a hanging hole if asked) goes around it.
4. Islands: any piece of plate that the cuts separate from the border (the middle of an O, A or 4)
   would fall out. Each gets bridges: thin strips across the cut to the nearest plate, a pair on
   opposite sides by default, straight up and down unless asked otherwise. Pieces smaller than a
   limit are cut away instead. This repeats until every piece hangs on to the border.
5. The plate is traced (contourpy), simplified and extruded (manifold3d) to an STL, and written as
   an SVG for laser or vinyl cutters.

Everything is in millimetres.
"""

from __future__ import annotations

import base64
import io
import math
import re
import zipfile
from dataclasses import dataclass, field, fields
from html import unescape
from pathlib import Path

import numpy as np

FONT_DIR = Path(__file__).parent / "fonts"


def _mpl_font(name: str) -> Path:
    import matplotlib
    return Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf" / name


CATEGORIES = {"stencil": "Stencil (gaps built in)", "sans": "Sans", "serif": "Serif", "display": "Display",
              "script": "Script and handwriting", "mono": "Mono"}


def _font_list() -> dict:
    """Every bundled font: key -> {label, category, path, weight, license}. The DejaVu fonts come
    with matplotlib; the rest are in fonts/ (see tools/fetch_fonts.py and fonts/fonts.json)."""
    import json
    out = {
        "sans": {"label": "DejaVu Sans Bold", "category": "sans", "path": lambda: _mpl_font("DejaVuSans-Bold.ttf"), "license": "DejaVu (free)"},
        "serif": {"label": "DejaVu Serif Bold", "category": "serif", "path": lambda: _mpl_font("DejaVuSerif-Bold.ttf"), "license": "DejaVu (free)"},
        "mono": {"label": "DejaVu Sans Mono Bold", "category": "mono", "path": lambda: _mpl_font("DejaVuSansMono-Bold.ttf"), "license": "DejaVu (free)"},
    }
    try:
        listed = json.loads((FONT_DIR / "fonts.json").read_text())["fonts"]
    except (OSError, ValueError, KeyError):
        listed = []
    for f in listed:
        path = FONT_DIR / f["file"]
        out[f["key"]] = {"label": f["label"], "category": f["category"], "path": (lambda p=path: p),
                         "weight": f.get("weight"), "license": f["license"]}
    order = list(CATEGORIES)
    return dict(sorted(out.items(), key=lambda kv: (order.index(kv[1]["category"]), kv[1]["label"].lower())))


FONTS = _font_list()
MAX_FONT_BYTES = 15 * 1024 * 1024
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
DOCUMENTS = {".pdf", ".docx", ".txt", ".md"}
MESHES = {".stl", ".3mf", ".obj"}           # an existing flat stencil: its holes are read back
MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 2400                       # along the longest side of the plate
NOZZLE_MIN = 0.8                        # cuts or plate strips narrower than this print badly


@dataclass
class Stencil:
    mode: str = "text"                  # text | picture
    text: str = "STENCIL"
    font: str = "sans"
    align: str = "center"               # left | center | right | justify (every line scaled to the same width)
    line_spacing: float = 1.2           # times the line size, from one line's bottom to the next line's top
    letter_spacing: float = 0.0         # extra space between letters, as a fraction of the line size
    lines: list = field(default_factory=list)   # per line: size (% of normal), align, font, dx, dy (moves, % of normal size)
    width: float = 150.0                # the artwork fits inside width x height (mm); 0 height = any
    height: float = 0.0
    thickness: float = 1.2
    border: float = 10.0                # plate around the cuts: the rectangle's border, or the margin of an outline
    corner: float = 3.0
    shape: str = "rectangle"            # rectangle | rounded (hull of the cuts) | outline (follows the cuts)
    tie: float = 8.0                    # width of the bars joining separate parts of an outline
    bridge: float = 1.5                 # bridge width
    bridges: str = "pair"               # pair | one
    direction: str = "vertical"         # vertical | horizontal | shortest
    min_island: float = 3.0             # pieces smaller than this (mm²) are cut away, not bridged
    threshold: int = -1                 # 0-255; -1 = automatic
    invert: bool = False
    smooth: float = 0.15                # blur before thresholding, mm
    min_speck: float = 0.5              # cut specks smaller than this (mm²) are dropped
    thicken: float = 0.0                # grow every cut by this much (mm)
    mirror: bool = False
    hang: bool = False                  # a hanging hole in a tab at the top
    page: int = 1                       # PDF page
    printer: str = "bambu-h3c"
    material: str = "PETG"


LIMITS = {"width": (10, 1000), "height": (0, 1000), "thickness": (0.4, 10), "border": (2, 60), "corner": (0, 40),
          "bridge": (0.6, 10), "min_island": (0, 500), "threshold": (-1, 255), "smooth": (0, 3), "min_speck": (0, 50),
          "thicken": (0, 3), "page": (1, 9999), "tie": (2, 30), "line_spacing": (0.5, 3.0), "letter_spacing": (-0.2, 1.0)}
CHOICES = {"shape": ("rectangle", "rounded", "outline"), "mode": ("text", "picture"), "font": tuple(FONTS) + ("upload",), "align": ("left", "center", "right", "justify"),
           "bridges": ("pair", "one"), "direction": ("vertical", "horizontal", "shortest")}


def options(given: dict | None) -> Stencil:
    """Options from a request, checked: numbers clamped to their range, choices from their list."""
    s = Stencil()
    names = {f.name: f for f in fields(Stencil)}
    for k, v in (given or {}).items():
        if k not in names or v is None or v == "":
            continue
        if k == "lines":
            s.lines = _line_specs(v)
            continue
        cur = getattr(s, k)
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
        else:
            v = str(v)
        setattr(s, k, v)
    s.text = s.text.replace("\r\n", "\n")[:2000]
    return s


def _line_specs(v) -> list[dict]:
    """Per-line settings from a request, checked. Missing values mean "as the whole text"."""
    if not isinstance(v, list):
        raise ValueError("lines: a list of per-line settings")
    out = []
    for i, d in enumerate(v[:41]):
        d = d if isinstance(d, dict) else {}
        spec = {}
        for k, lo, hi in (("size", 20, 400), ("dx", -5000, 5000), ("dy", -5000, 5000)):
            if d.get(k) not in (None, ""):
                try:
                    x = float(d[k])
                except (TypeError, ValueError):
                    raise ValueError(f"lines {i + 1}: {k} must be a number") from None
                if math.isfinite(x):
                    spec[k] = min(max(x, lo), hi)
        if d.get("align") in ("left", "center", "right", "justify"):
            spec["align"] = d["align"]
        if d.get("font") in tuple(FONTS) + ("upload",):
            spec["font"] = d["font"]
        out.append(spec)
    return out


# ---------------------------------------------------------------- reading files

def read_document(data: bytes, name: str) -> dict:
    """What an uploaded file offers: its text (Word, text, PDF with a text layer), whether it can be
    used as a picture (pictures, PDFs), and how many pages."""
    ext = Path(name or "").suffix.lower()
    if len(data) > MAX_BYTES:
        raise ValueError(f"the file is over {MAX_BYTES // (1024 * 1024)} MB")
    if ext in PICTURES:
        _open_picture(data)
        return {"kind": "picture", "text": None, "pages": 1}
    if ext in MESHES:
        got = mesh_holes(data, ext)
        return {"kind": "picture", "text": None, "pages": 1, "stencil": True, "width_mm": got["width_mm"],
                "height_mm": got["height_mm"], "thickness_mm": got["thickness_mm"], "holes": got["holes"],
                "volume_cm3": got["volume_cm3"]}
    if ext in (".txt", ".md"):
        return {"kind": "text", "text": _decode(data)[:2000], "pages": 1}
    if ext == ".docx":
        return {"kind": "text", "text": docx_text(data)[:2000], "pages": 1}
    if ext == ".pdf":
        pdf = _pdf(data)
        try:
            text = ""
            for i in range(min(len(pdf), 3)):
                tp = pdf[i].get_textpage()
                text += tp.get_text_range() + "\n"
            return {"kind": "picture", "text": _tidy(text)[:2000] or None, "pages": len(pdf)}
        finally:
            pdf.close()
    if ext == ".svg":
        raise ValueError("SVG isn't read here; export it as a PNG (any size works) and upload that")
    raise ValueError("send a picture (PNG, JPG, WEBP, GIF, BMP, TIFF), a document (PDF, Word .docx, .txt) "
                     "or a stencil you already have (STL, 3MF, OBJ)")


def mesh_holes(data: bytes, ext: str) -> dict:
    """An existing flat stencil (STL, 3MF, OBJ) read back: its holes as a black-on-white picture at
    10 pixels a millimetre, and their real size, so it can be remade with a different plate."""
    import manifold3d as mf
    import trimesh
    from PIL import Image, ImageDraw
    from scipy import ndimage
    try:
        m = trimesh.load(io.BytesIO(data), file_type=ext.lstrip("."), force="mesh")
    except Exception:
        raise ValueError("that model couldn't be read") from None
    if not isinstance(m, trimesh.Trimesh) or not len(m.faces):
        raise ValueError("that model has no triangles in it")
    ex = m.extents
    # Lay it flat: its thinnest direction becomes up.
    thin = int(np.argmin(ex))
    if thin != 2:
        order = [i for i in range(3) if i != thin] + [thin]
        m.vertices = m.vertices[:, order]
        m.fix_normals()
        ex = m.extents
    if ex[2] > 0.3 * min(ex[0], ex[1]) or ex[2] > 12:
        raise ValueError(f"that doesn't look like a flat stencil ({ex[0]:.0f} × {ex[1]:.0f} × {ex[2]:.1f} mm)")
    M = mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32), tri_verts=np.asarray(m.faces, np.uint32)))
    if M.is_empty():
        raise ValueError("that model isn't a closed solid, so its holes can't be read")
    lo, hi = m.bounds
    cs = M.slice(float((lo[2] + hi[2]) / 2))
    polys = [np.asarray(p) for p in cs.to_polygons() if len(p) >= 3]
    if not polys:
        raise ValueError("that model has nothing at half its thickness")
    k = 10.0                                    # pixels a millimetre
    x0, y0, x1, y1 = cs.bounds()
    w, h = int((x1 - x0) * k) + 3, int((y1 - y0) * k) + 3
    if w * h > 40_000_000:
        k = k * math.sqrt(40_000_000 / (w * h))
        w, h = int((x1 - x0) * k) + 3, int((y1 - y0) * k) + 3
    solid = np.zeros((h, w), bool)
    for p in polys:                             # even-odd: each loop flips what's inside it
        im = Image.new("1", (w, h), 0)
        ImageDraw.Draw(im).polygon([((x - x0) * k + 1, (y1 - y) * k + 1) for x, y in p], fill=1)
        solid ^= np.asarray(im, bool)
    holes = ndimage.binary_fill_holes(solid) & ~solid
    n = int(ndimage.label(holes)[1])
    if not holes.any():
        raise ValueError("that model has no holes through it, so there's nothing to cut")
    ys, xs = np.nonzero(holes)
    grey = Image.fromarray(np.where(holes, 0, 255).astype(np.uint8))
    return {"image": grey, "width_mm": round(float(xs.max() - xs.min() + 1) / k, 2), "height_mm": round(float(ys.max() - ys.min() + 1) / k, 2),
            "thickness_mm": round(float(ex[2]), 2), "holes": n, "volume_cm3": round(float(M.volume()) / 1000, 3)}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return _tidy(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return ""


def _tidy(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", out)


def docx_text(data: bytes) -> str:
    """The paragraphs of a Word .docx, as plain text."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        raise ValueError("that isn't a Word .docx file (an old .doc won't work: save it as .docx)") from None
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        p = re.sub(r"<w:tab/>", "\t", p)
        p = re.sub(r"<w:br/>", "\n", p)
        paras.append("".join(unescape(t) for t in re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, flags=re.S)))
    return _tidy("\n".join(paras))


def _pdf(data: bytes):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(data)
    except Exception:
        raise ValueError("that PDF couldn't be opened (is it password protected?)") from None


def _open_picture(data: bytes):
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ValueError("that picture couldn't be read") from None
    if im.width * im.height > 60_000_000:
        raise ValueError("that picture is over 60 megapixels; make it smaller first")
    return ImageOps.exif_transpose(im)


# ---------------------------------------------------------------- the source as a grey picture

def font_file(data: bytes, name: str = "") -> bytes:
    """An uploaded font as plain TrueType/OpenType bytes (WOFF and WOFF2 are unpacked), checked."""
    from fontTools.ttLib import TTFont, TTLibError
    if not data:
        raise ValueError("the font file is empty")
    if len(data) > MAX_FONT_BYTES:
        raise ValueError(f"the font file is over {MAX_FONT_BYTES // (1024 * 1024)} MB")
    try:
        f = TTFont(io.BytesIO(data), lazy=False)
    except (TTLibError, Exception) as e:
        raise ValueError(f"that isn't a font file this can read (TTF, OTF, WOFF or WOFF2): {str(e)[:80]}") from None
    if f.flavor:
        f.flavor = None
        buf = io.BytesIO()
        f.save(buf)
        data = buf.getvalue()
    if "cmap" not in f or not f.getBestCmap():
        raise ValueError("that font has no characters in it")
    return data


def font_info(data: bytes) -> dict:
    """An uploaded font's name, how many characters it has and whether it has weights to choose."""
    from fontTools.ttLib import TTFont
    data = font_file(data)
    f = TTFont(io.BytesIO(data))
    nm = f["name"]
    family = nm.getBestFamilyName() or "Your font"
    style = nm.getBestSubFamilyName() or ""
    return {"name": family, "style": style, "characters": len(f.getBestCmap()), "variable": "fvar" in f,
            "has_letters": all(ord(c) in f.getBestCmap() for c in "AZaz09")}


def _load_font(key: str, size: int, upload: bytes | None):
    """The PIL font *key* at *size* pixels, at a bold weight if it's a variable font, and its character map."""
    from fontTools.ttLib import TTFont
    from PIL import ImageFont
    if key == "upload":
        if not upload:
            raise ValueError("upload a font first, or pick one of the fonts")
        data = font_file(upload)
        font = ImageFont.truetype(io.BytesIO(data), size)
        cmap = TTFont(io.BytesIO(data)).getBestCmap()
        weight = None
    else:
        meta = FONTS[key]
        path = meta["path"]()
        font = ImageFont.truetype(str(path), size)
        cmap = TTFont(str(path)).getBestCmap()
        weight = meta.get("weight")
    if weight:
        try:
            axes = font.get_variation_axes()
            vals = []
            for ax in axes:
                nm = ax.get("name", b"")
                nm = nm.decode() if isinstance(nm, bytes) else str(nm)
                vals.append(min(max(weight, ax["minimum"]), ax["maximum"]) if nm.lower() in ("weight", "wght") else ax["default"])
            font.set_variation_by_axes(vals)
        except (OSError, KeyError, AttributeError):
            pass                                  # not variable after all, or no FreeType support: the default weight
    return font, cmap


ASCENT, DESCENT = 0.8, 0.2     # how far a line reaches above and below its baseline, as a fraction of its size
LAYOUT_PX = 3                  # pixels per layout unit when drawing; a normal line is 100 units


def layout(s: Stencil, measure) -> list[dict]:
    """Where each line goes, in layout units (a line at 100 % is 100 units tall). *measure(text, font,
    size, letter_spacing)* gives a line's width in the same units. The page's preview runs the same
    steps, so dragging a line there lands it in the same place here.

    Lines stack baseline to baseline: the previous line's descent plus this line's ascent, times the
    line spacing. Each line is aligned in the width of the widest line ("justify" scales a line's size
    so it is exactly that wide), then moved by its dx, dy."""
    texts = s.text.strip("\n").split("\n")
    specs = [(s.lines[i] if i < len(s.lines) else {}) for i in range(len(texts))]
    rows = []
    for t, sp in zip(texts, specs):
        font = sp.get("font") or s.font
        size = float(sp.get("size", 100.0))
        rows.append({"text": t, "font": font, "size": size, "align": sp.get("align") or s.align,
                     "dx": float(sp.get("dx", 0.0)), "dy": float(sp.get("dy", 0.0))})
    for r in rows:
        r["width"] = measure(r["text"], r["font"], r["size"], s.letter_spacing) if r["text"].strip() else 0.0
    wide = max([r["width"] for r in rows if r["align"] != "justify"] or [r["width"] for r in rows] or [0.0])
    for r in rows:
        if r["align"] == "justify" and r["width"] > 0 and wide > 0:
            r["size"] = min(max(r["size"] * wide / r["width"], 20.0), 400.0)
            r["width"] = measure(r["text"], r["font"], r["size"], s.letter_spacing)
    y, prev = 0.0, None
    for r in rows:
        y = 0.0 if prev is None else y + s.line_spacing * (DESCENT * prev["size"] + ASCENT * r["size"])
        x = {"left": 0.0, "right": wide - r["width"], "center": (wide - r["width"]) / 2}.get(r["align"], 0.0)
        r["x"], r["baseline"] = x + r["dx"], y + r["dy"]
        prev = r
    return rows


def _grey_text(s: Stencil, upload: bytes | None = None, per_line: bool = False):
    """The text drawn black on white, the height of a capital H in the picture's pixels (smallest
    line), and any characters the fonts don't have. With *per_line*, also each line drawn on its own
    (same size and place), as (line number, picture) pairs, for giving lines their own colours."""
    from PIL import Image, ImageDraw
    text = s.text.strip("\n")
    if not text.strip():
        raise ValueError("type some text")
    if text.count("\n") > 40:
        raise ValueError("that's over 40 lines; a stencil that long is better split into several")
    cache: dict = {}

    def font_at(key, size):
        k = (key, round(size * LAYOUT_PX))
        if k not in cache:
            cache[k] = _load_font(key, max(4, k[1]), upload)
        return cache[k]

    probe = ImageDraw.Draw(Image.new("L", (8, 8)))

    def measure(t, key, size, ls):
        f, _ = font_at(key, size)
        if not ls:
            return probe.textlength(t, font=f) / LAYOUT_PX
        return (sum(probe.textlength(c, font=f) for c in t) + ls * size * LAYOUT_PX * (len(t) - 1)) / LAYOUT_PX

    rows = layout(s, measure)
    missing, caps = set(), []
    boxes = []
    for r in rows:
        if not r["text"].strip():
            continue
        f, cmap = font_at(r["font"], r["size"])
        missing |= {c for c in r["text"] if not c.isspace() and ord(c) not in cmap}
        hb = f.getbbox("H") if ord("H") in cmap else f.getbbox(next(c for c in r["text"] if not c.isspace()))
        caps.append(hb[3] - hb[1])
        boxes.append((r["x"], r["baseline"] - 1.3 * r["size"], r["x"] + r["width"] + r["size"], r["baseline"] + 0.6 * r["size"]))
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    pad = 20
    w, h = int((x1 - x0) * LAYOUT_PX) + 2 * pad, int((y1 - y0) * LAYOUT_PX) + 2 * pad
    if w * h > 120_000_000:
        raise ValueError("that's too much text for one stencil, or a line has been moved very far")
    im = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(im)
    singles = []
    for i, r in enumerate(rows):
        if not r["text"].strip():
            continue
        f, _ = font_at(r["font"], r["size"])
        one = Image.new("L", (w, h), 255) if per_line else None
        for dd in (d, ImageDraw.Draw(one)) if per_line else (d,):
            px_, py_ = (r["x"] - x0) * LAYOUT_PX + pad, (r["baseline"] - y0) * LAYOUT_PX + pad
            if not s.letter_spacing:
                dd.text((px_, py_), r["text"], font=f, fill=0, anchor="ls")
            else:
                for c in r["text"]:
                    dd.text((px_, py_), c, font=f, fill=0, anchor="ls")
                    px_ += dd.textlength(c, font=f) + s.letter_spacing * r["size"] * LAYOUT_PX
        if per_line:
            singles.append((i, one))
    if per_line:
        return im, min(caps) if caps else None, sorted(missing), singles
    return im, min(caps) if caps else None, sorted(missing)


def _grey_picture(data: bytes, name: str, s: Stencil):
    from PIL import Image
    ext = Path(name or "").suffix.lower()
    if ext == ".pdf":
        pdf = _pdf(data)
        try:
            if not 1 <= s.page <= len(pdf):
                raise ValueError(f"page: the PDF has {len(pdf)} page(s)")
            page = pdf[s.page - 1]
            w, h = page.get_size()
            scale = min(4.0, 3000 / max(w, h, 1))
            im = page.render(scale=scale).to_pil()
        finally:
            pdf.close()
    elif ext in PICTURES:
        im = _open_picture(data)
    elif ext in MESHES:
        return mesh_holes(data, ext)["image"]
    else:
        raise ValueError("use a picture (PNG, JPG, ...), a PDF page or a stencil model here; a Word or text file gives its text instead")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    im = im.convert("L")
    if max(im.size) > 4000:
        im.thumbnail((4000, 4000))
    return im


def otsu(a: np.ndarray) -> int:
    """The grey level that best splits a picture into dark and light (Otsu's method)."""
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    total = hist.sum()
    if total == 0:
        return 128
    w0 = np.cumsum(hist)
    w1 = total - w0
    mu = np.cumsum(hist * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mu[-1] * w0 - mu * total) ** 2 / (w0 * w1)
    between[~np.isfinite(between)] = 0
    best = np.nonzero(between >= between.max() * (1 - 1e-9))[0]
    return int(round((best.min() + best.max()) / 2))      # a pure black and white picture: halfway, not 0


# ---------------------------------------------------------------- making it

def make(s: Stencil, data: bytes | None = None, name: str = "", font_data: bytes | None = None) -> dict:
    """The stencil: STL, SVG, a flat preview and what was done (islands, bridges, warnings)."""
    from PIL import Image, ImageDraw, ImageFilter
    from scipy import ndimage

    from . import plate as platemod
    cap_px, missing = None, []
    if s.mode == "text":
        grey, cap_px, missing = _grey_text(s, font_data)
    else:
        if not data:
            raise ValueError("choose a picture or a PDF")
        grey = _grey_picture(data, name, s)

    # Crop to what's there, at the source's own resolution.
    a = np.asarray(grey, dtype=np.uint8)
    t = otsu(a) if s.threshold < 0 else s.threshold
    if s.mode == "text":
        t = 128
    ink0 = (a > t) if s.invert else (a <= t)          # Otsu's level is the last grey of the dark side
    if not ink0.any() or ink0.all():
        raise ValueError("nothing to cut: everything is the same shade at this threshold. Move the threshold or tick Invert")
    ys, xs = np.nonzero(ink0)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    grey = grey.crop((int(x0), int(y0), int(x1), int(y1)))
    src_w, src_h = grey.size

    # Fit the artwork in width x height.
    scale_mm = s.width / src_w
    if s.height > 0:
        scale_mm = min(scale_mm, s.height / src_h)
    art_w, art_h = src_w * scale_mm, src_h * scale_mm
    tab = 10.0 if s.hang else 0.0
    plate_w, plate_h = art_w + 2 * s.border, art_h + 2 * s.border + tab
    px = max(0.06, max(plate_w, plate_h) / MAX_PIXELS)          # mm per pixel
    aw, ah = max(1, round(art_w / px)), max(1, round(art_h / px))
    g = grey.resize((aw, ah), Image.LANCZOS)
    if s.smooth > 0:
        g = g.filter(ImageFilter.GaussianBlur(s.smooth / px))
    a = np.asarray(g, dtype=np.uint8)
    ink_art = (a > t) if s.invert else (a <= t)

    # Clean the cuts: grow them if asked, drop specks.
    if s.thicken > 0:
        r = max(1, round(s.thicken / px))
        yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
        ink_art = ndimage.binary_dilation(ink_art, structure=(xx * xx + yy * yy) <= r * r)
    dropped_specks = 0
    if s.min_speck > 0:
        lab, n = ndimage.label(ink_art, structure=np.ones((3, 3)))
        if n:
            areas = ndimage.sum(ink_art, lab, index=np.arange(1, n + 1)) * px * px
            small = np.nonzero(areas < s.min_speck)[0] + 1
            dropped_specks = int(len(small))
            if dropped_specks:
                ink_art[np.isin(lab, small)] = False
    if not ink_art.any():
        raise ValueError("everything was too small to cut at this size; make it bigger or lower 'Drop specks'")

    # The plate: a rectangle with rounded corners, or a shape that follows the cuts.
    b = round(s.border / px)
    tb = round(tab / px)
    pad = b if s.shape == "rectangle" else round(2.5 * b) + 4    # an outline needs room to be smoothed
    W, H = aw + 2 * pad, ah + 2 * pad + tb
    ink = np.zeros((H, W), bool)
    ink[tb + pad: tb + pad + ah, pad: pad + aw] = ink_art
    ties = 0
    if s.shape == "rectangle":
        shape_im = Image.new("L", (W, H), 0)
        ImageDraw.Draw(shape_im).rounded_rectangle((0, 0, W - 1, H - 1), radius=round(s.corner / px), fill=255)
        plate = np.asarray(shape_im) > 127
        if s.hang:
            cx, cy, r = W / 2, tb / 2 + b * 0.25, 2.5 / px
            yy, xx = np.ogrid[:H, :W]
            ink |= (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    else:
        plate, ties = _outline(ink, b, s, px)
        if s.hang:
            plate, ink = _hang_tab(plate, ink, px)
    mat = plate & ~ink
    ys_, xs_ = np.nonzero(mat)
    k_ = int(np.argmin(xs_))
    anchor = (int(ys_[k_]), int(xs_[k_]))                       # the leftmost bit of plate: always on the outer edge

    mat, bridges, tied, dropped, stranded = _bridge(mat, anchor, s, px)
    if s.mirror:
        mat, plate, ink = mat[:, ::-1], plate[:, ::-1], ink[:, ::-1]
        bridges = [(y0_, y1_, W - x1_, W - x0_) for (y0_, y1_, x0_, x1_) in bridges]

    cs = _trace(mat, px)
    if cs.is_empty():
        raise ValueError("nothing was left of the plate; make the border bigger or the cuts smaller")
    bx = cs.bounds()
    cs = cs.translate([-(bx[0] + bx[2]) / 2, -(bx[1] + bx[3]) / 2])     # centred on the origin, like the other parts
    stl, tri = _extrude(cs, s.thickness)
    bounds = cs.bounds()
    size = [round(bounds[2] - bounds[0], 2), round(bounds[3] - bounds[1], 2), s.thickness]
    density = platemod.DENSITY.get(s.material, 1.25)
    grams = round(cs.area() * s.thickness / 1000 * density, 1)
    # The same cuts in a plain rectangle with this border, for comparison.
    rect_mm2 = (art_w + 2 * s.border) * (art_h + 2 * s.border + tab) - float(ink_art.sum()) * px * px
    rect_grams = round(rect_mm2 * s.thickness / 1000 * density, 1)

    warnings = []
    cut = plate & ~mat
    thin_cuts = _thin(cut, px)
    if thin_cuts:
        warnings.append(f"{thin_cuts} cut(s) are narrower than {NOZZLE_MIN} mm somewhere and may close up when printed. "
                        "Make it bigger, use \"Thicken cuts\", or pick a bolder font.")
    thin_plate = _thin_plate(mat, px)
    if thin_plate > 0.5:
        warnings.append(f"About {thin_plate:.0f} mm² of plate is in strips under {NOZZLE_MIN} mm wide; those bits will be fragile.")
    if stranded:
        warnings.append(f"{stranded} piece(s) couldn't be bridged and will fall out.")
    bed = platemod.BEDS.get(s.printer)
    if bed and not ((size[0] <= bed[0] and size[1] <= bed[1]) or (size[1] <= bed[0] and size[0] <= bed[1])):
        warnings.append(f"At {size[0]:.0f} × {size[1]:.0f} mm it's bigger than the printer's {bed[0]:.0f} × {bed[1]:.0f} mm bed.")
    if missing:
        shown = " ".join(missing[:12]) + (" ..." if len(missing) > 12 else "")
        warnings.append(f"This font has no {shown}, so those come out as empty boxes or nothing. Pick another font or retype them.")
    letter = None
    if cap_px:
        letter = round(cap_px / src_w * art_w, 1) if src_w else None
        if letter is not None and letter < 8:
            warnings.append(f"Capital letters come out {letter} mm tall. Under about 8 mm the bridges and gaps crowd the letters; "
                            "make it wider or use fewer words per line.")
    return {
        "stl": base64.b64encode(stl).decode(), "svg": _svg(cs), "preview": _preview(plate, mat, ink, bridges, s.mirror),
        "size_mm": size, "grams": grams, "rect_grams": rect_grams, "shape": s.shape, "ties": ties, "triangles": tri, "pixel_mm": round(px, 3), "threshold": int(t),
        "islands": tied, "bridges": len(bridges), "dropped_islands": dropped, "dropped_specks": dropped_specks,
        "letter_mm": letter, "warnings": warnings,
    }


def _outline(ink: np.ndarray, b: int, s: Stencil, px: float):
    """A plate that follows the cuts at *b* pixels: "outline" hugs them (smoothed so the edge doesn't
    wiggle round every letter), "rounded" wraps their convex hull. Separate parts are joined by bars."""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    if s.shape == "rounded":
        from scipy.spatial import ConvexHull
        edge = ink & ~ndimage.binary_erosion(ink)
        ys, xs = np.nonzero(edge)
        pts = np.column_stack([xs, ys])
        if len(pts) > 20000:
            pts = pts[np.random.default_rng(0).choice(len(pts), 20000, replace=False)]
        try:
            hull = pts[ConvexHull(pts).vertices]
            im = Image.new("1", (ink.shape[1], ink.shape[0]), 0)
            ImageDraw.Draw(im).polygon([tuple(map(float, p)) for p in hull], fill=1)
            base = np.asarray(im, bool) | ink
        except Exception:                        # all in a line: just the cuts
            base = ink
        plate = ndimage.distance_transform_edt(~base) <= b
        return ndimage.binary_fill_holes(plate), 0
    c = b                                        # closing: gaps up to 2 x (margin + this) between letters fill in
    near = ndimage.distance_transform_edt(~ink)
    grown = near <= b + c
    plate = ndimage.distance_transform_edt(grown) > c
    # Then a blur takes out the ripple along the tops of letters (cut a little low, at 0.45, so it doesn't
    # shrink the plate); the plate never gets closer to a cut than 75 % of the margin.
    plate = (ndimage.gaussian_filter(plate.astype(np.float32), sigma=max(1.0, 0.9 * b)) > 0.45) | (near <= 0.75 * b)
    plate = ndimage.binary_fill_holes(plate | ink)
    return _join(plate, max(2, round(s.tie / px)))


def _join(plate: np.ndarray, w: int):
    """Join separate pieces of plate to the biggest with straight bars *w* pixels wide, each from the
    nearest point to the nearest point."""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    ties = 0
    for _ in range(60):
        lab, n = ndimage.label(plate, structure=np.ones((3, 3)))
        if n <= 1:
            break
        sizes = ndimage.sum(plate, lab, index=np.arange(1, n + 1))
        main = lab == int(np.argmax(sizes)) + 1
        dist, idx = ndimage.distance_transform_edt(~main, return_indices=True)
        dd = np.where(plate & ~main, dist, np.inf)
        p = np.unravel_index(int(np.argmin(dd)), dd.shape)
        q = (int(idx[0][p]), int(idx[1][p]))
        im = Image.new("1", (plate.shape[1], plate.shape[0]), 0)
        d = ImageDraw.Draw(im)
        d.line([(p[1], p[0]), (q[1], q[0])], fill=1, width=w)
        for x, y in ((p[1], p[0]), (q[1], q[0])):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=1)
        plate = plate | np.asarray(im, bool)
        ties += 1
    return plate, ties


def _hang_tab(plate: np.ndarray, ink: np.ndarray, px: float):
    """A round tab with a 5 mm hole on top of an outline plate, above its middle."""
    H, W = plate.shape
    cols = np.nonzero(plate.any(axis=0))[0]
    cx = int(cols[np.argmin(np.abs(cols - (cols.min() + cols.max()) / 2))])
    top = int(np.nonzero(plate[:, cx])[0].min())
    r_hole, r_tab = 2.5 / px, 5.5 / px
    cy = max(r_tab + 1, top - r_hole - 1.5 / px)
    yy, xx = np.ogrid[:H, :W]
    tab = ((xx - cx) ** 2 + (yy - cy) ** 2 <= r_tab ** 2) | ((np.abs(xx - cx) <= r_tab) & (yy >= cy) & (yy <= top + r_tab))
    plate = plate | tab
    ink = ink | ((xx - cx) ** 2 + (yy - cy) ** 2 <= r_hole ** 2)
    return plate, ink


def _bridge(mat, anchor, s: Stencil, px: float):
    """Tie every loose piece of plate to the border with bridges. Returns the plate, the bridges
    as (y0, y1, x0, x1) pixel boxes, how many pieces got bridges, how many small pieces were cut
    away and how many stayed loose."""
    from scipy import ndimage
    mat = mat.copy()
    w = max(1, round(s.bridge / px))
    h2 = w // 2
    bridges: list[tuple] = []
    dropped = tied = 0
    min_px = s.min_island / (px * px)
    for _ in range(16):
        lab, n = ndimage.label(mat)
        main = lab[anchor]
        if main == 0:
            raise ValueError("the border is cut through; make it wider")
        ids = [i for i in range(1, n + 1) if i != main]
        if not ids:
            return mat, bridges, tied, dropped, 0
        areas = ndimage.sum(mat, lab, index=ids)
        objs = ndimage.find_objects(lab)
        progress = False
        for i, area in sorted(zip(ids, areas), key=lambda t: -t[1]):
            if area < min_px:
                mat[lab == i] = False
                dropped += 1
                progress = True
                continue
            sl = objs[i - 1]
            got = _rays(mat, lab, i, sl, h2)
            pick = _choose(got, s, sl)
            tied += bool(pick)
            for d in pick:
                y0, y1, x0, x1 = got[d][1]
                mat[y0:y1, x0:x1] = True
                bridges.append((y0, y1, x0, x1))
                progress = True
        if not progress:
            break
    lab, n = ndimage.label(mat)
    return mat, bridges, tied, dropped, n - 1


def _rays(mat, lab, i, sl, h2):
    """For one piece, the shortest straight bridge out of it in each direction: {dir: (length, box)}.
    A bridge starts at the piece's edge and crosses the cut to the first other bit of plate."""
    H, W = mat.shape
    ys, xs = sl
    piece = lab[ys, xs] == i
    out = {}
    cy, cx = [float(np.mean(v)) for v in np.nonzero(piece)]
    cy += ys.start
    cx += xs.start
    # Up and down: one candidate per column.
    for d in ("up", "down", "left", "right"):
        vertical = d in ("up", "down")
        span = range(xs.start + h2, xs.stop - h2) if vertical else range(ys.start + h2, ys.stop - h2)
        if len(span) == 0:
            span = range((xs.start + xs.stop) // 2, (xs.start + xs.stop) // 2 + 1) if vertical else range((ys.start + ys.stop) // 2, (ys.start + ys.stop) // 2 + 1)
        best = []
        for c in span:
            line = (lab[:, c] == i) if vertical else (lab[c, :] == i)
            idx = np.nonzero(line)[0]
            if not len(idx):
                continue
            if d in ("up", "left"):
                edge = idx.min()
                run = (mat[:edge, c] if vertical else mat[c, :edge])[::-1]
            else:
                edge = idx.max()
                run = mat[edge + 1:, c] if vertical else mat[c, edge + 1:]
            hit = np.nonzero(run)[0]
            if not len(hit):
                continue
            k = int(hit[0])
            if k == 0:
                continue
            best.append((k, c, edge))
        if not best:
            continue
        kmin = min(b[0] for b in best)
        centre = cx if vertical else cy
        # Near the shortest, prefer the one nearest the middle of the piece: it looks deliberate.
        k, c, edge = min((b for b in best if b[0] <= kmin * 1.3 + 3), key=lambda b: abs(b[1] - centre))
        lo, hi = max(0, c - h2), min(W if vertical else H, c - h2 + max(1, 2 * h2 + 1))
        if d == "up":
            box = (edge - k - 1, edge + 1, lo, hi)
        elif d == "down":
            box = (edge, edge + k + 2, lo, hi)
        elif d == "left":
            box = (lo, hi, edge - k - 1, edge + 1)
        else:
            box = (lo, hi, edge, edge + k + 2)
        box = (max(0, box[0]), min(H, box[1]), max(0, box[2]), min(W, box[3]))
        out[d] = (k, box)
    return out


def _choose(got: dict, s: Stencil, sl) -> list[str]:
    pairs = {"vertical": [("up", "down"), ("left", "right")], "horizontal": [("left", "right"), ("up", "down")],
             "shortest": sorted([("up", "down"), ("left", "right")],
                                key=lambda p: sum(got[d][0] for d in p) if all(d in got for d in p) else 1e18)}[s.direction]
    if s.bridges == "pair":
        for p in pairs:
            if all(d in got for d in p):
                return list(p)
    order = [d for p in pairs for d in p]
    have = [d for d in order if d in got]
    if not have:
        return []
    if s.direction == "shortest":
        return [min(have, key=lambda d: got[d][0])]
    first = [d for d in pairs[0] if d in got]
    return [min(first, key=lambda d: got[d][0])] if first else [min(have, key=lambda d: got[d][0])]


def _thin(cut: np.ndarray, px: float) -> int:
    """How many separate cuts are narrower than NOZZLE_MIN at their widest point."""
    from scipy import ndimage
    lab, n = ndimage.label(cut, structure=np.ones((3, 3)))
    if not n:
        return 0
    dist = ndimage.distance_transform_edt(cut) * px
    widest = ndimage.maximum(dist, lab, index=np.arange(1, n + 1)) * 2
    return int((widest < NOZZLE_MIN).sum())


def _thin_plate(mat: np.ndarray, px: float) -> float:
    """Area (mm²) of plate in strips narrower than NOZZLE_MIN."""
    from scipy import ndimage
    r = max(1, round(NOZZLE_MIN / 2 / px))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    opened = ndimage.binary_opening(mat, structure=(xx * xx + yy * yy) <= r * r)
    thin = mat & ~opened
    lab, n = ndimage.label(thin, structure=np.ones((3, 3)))
    if not n:
        return 0.0
    areas = ndimage.sum(thin, lab, index=np.arange(1, n + 1)) * px * px
    return float(areas[areas > 1.5].sum())      # sharp corner tips are tiny; real strips are long


def _trace(mat: np.ndarray, px: float):
    """The plate's outline and holes as a manifold CrossSection, in mm, Y up."""
    import contourpy
    import manifold3d as mf
    z = np.pad(mat.astype(float), 1)
    gen = contourpy.contour_generator(z=z, fill_type=contourpy.FillType.OuterOffset)
    pts, offs = gen.filled(0.5, 1.5)
    H = mat.shape[0]
    loops = []
    for p, o in zip(pts, offs):
        for j, (a, b) in enumerate(zip(o[:-1], o[1:])):
            q = p[a:b]
            if len(q) < 4:
                continue
            xy = np.column_stack([(q[:, 0] - 1) * px, (H - (q[:, 1] - 1)) * px])
            # Each polygon's first boundary is its outline, the rest are holes. Outlines run
            # anticlockwise and holes clockwise, so the "positive" fill rule (the only one
            # manifold3d 4 has) cuts the holes out.
            area = 0.5 * float(np.dot(xy[:, 0], np.roll(xy[:, 1], -1)) - np.dot(xy[:, 1], np.roll(xy[:, 0], -1)))
            if (area < 0) == (j == 0):
                xy = xy[::-1]
            loops.append(xy)
    cs = mf.CrossSection(loops)
    return cs.simplify(px * 0.35)


def _extrude(cs, thickness: float):
    import manifold3d as mf
    import trimesh
    m = mf.Manifold.extrude(cs, thickness)
    mm = m.to_mesh()
    t = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=False)
    return t.export(file_type="stl"), int(len(t.faces))


def _svg(cs) -> str:
    """The plate as one SVG path (even-odd fill), in millimetres, for laser and vinyl cutters."""
    polys = cs.to_polygons()
    x0, y0, x1, y1 = cs.bounds()
    w, h = x1 - x0, y1 - y0
    d = []
    for p in polys:
        q = np.asarray(p)
        d.append("M" + " L".join(f"{x - x0:.3f},{y1 - y:.3f}" for x, y in q) + " Z")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" viewBox="0 0 {w:.3f} {h:.3f}">'
            f'<path fill="#000" fill-rule="evenodd" d="{" ".join(d)}"/></svg>\n')


def _preview(plate, mat, ink, bridges, mirror: bool) -> str:
    """A flat PNG: plate teal, cuts white, bridges red, outside the plate grey."""
    from PIL import Image
    H, W = mat.shape
    img = np.empty((H, W, 3), np.uint8)
    img[:] = (226, 232, 240)
    img[plate] = (255, 255, 255)
    img[mat] = (20, 184, 166)
    br = np.zeros((H, W), bool)
    for y0, y1, x0, x1 in bridges:
        br[y0:y1, x0:x1] = True
    img[br & mat] = (239, 68, 68)
    im = Image.fromarray(img)
    im.thumbnail((1000, 1000), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()
