"""Describe a part in plain words and get it made.

A language model reads the description and does one of three things: picks one of the site's own
part generators and fills in its settings; lays out a hinged case from a list of sections; or, when
nothing the site has fits, writes a short build123d recipe for a new shape, which is run fenced in
(sandbox.py). The model is reached over Anthropic's Messages API with a key from the environment;
without a key the feature says it is switched off.

The model's answers are checked the same way a person's would be: settings go through the real
generator, a case through the real planner, a recipe through the sandbox, and a failure goes back
to the model once or twice with the reason before giving up.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from . import sandbox

API_URL = "https://api.anthropic.com/v1/messages"
MAX_TEXT = 2000


def configured() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def ask(system: str, user: str | list, max_tokens: int = 3000) -> str:
    """One question to the model, one answer back as text. *user* is the text, or a list of content
    blocks (text and pictures) for a question that comes with a picture (optimize.py)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("this needs an Anthropic API key on the server (ANTHROPIC_API_KEY)")
    body = json.dumps({"model": os.environ.get("ENCLOSURE_AI_MODEL", "claude-sonnet-5-5"), "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": os.environ.get("ENCLOSURE_AI_VERSION", "2023-06-01"), "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:
            pass
        if e.code in (401, 403):
            raise RuntimeError("the AI service refused the server's API key: check ANTHROPIC_API_KEY") from None
        if e.code == 404:
            raise RuntimeError(f"the AI service doesn't know the model set on the server ({os.environ.get('ENCLOSURE_AI_MODEL', 'claude-sonnet-5-5')}): "
                               "set ENCLOSURE_AI_MODEL to one your key can use") from None
        if e.code == 429:
            raise RuntimeError("the AI service is busy or the key is out of credit: try again in a minute") from None
        raise RuntimeError(f"the AI service answered with an error ({e.code}{': ' + detail[:200] if detail else ''})") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"the AI service couldn't be reached ({e})") from None
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _json(text: str) -> dict:
    """The JSON object in a model's answer, whether or not it wrapped it in a code fence or a sentence."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    try:
        got = json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError("the AI's answer couldn't be read: try wording the description differently") from None
    if not isinstance(got, dict):
        raise ValueError("the AI's answer couldn't be read: try wording the description differently")
    return got


def _code(text: str) -> str:
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip() + "\n"


def _catalog_lines() -> str:
    from . import hardware
    cat = hardware.catalog()["kinds"]
    return "\n".join(f"{k} | {v['label']} | {(v.get('doc') or '').split('. ')[0][:150]}" for k, v in cat.items() if v.get("printed_only") or v.get("modes"))


def _fields(kind: str) -> str:
    from . import hardware
    v = hardware.catalog()["kinds"][kind]
    skip = {"fit_test"}
    lines = [f"{kind}: {v['label']}. {v.get('doc') or ''}"]
    for f in v["fields"]:
        if f["name"] in skip:
            continue
        opts = f" one of {json.dumps(f['options'])}" if f.get("options") else ""
        unit = " (mm)" if f["type"] in ("len", "size") else ""
        lines.append(f"  {f['name']} [{f['type']}{unit}] default {json.dumps(f.get('default'))}: {f['label']}{opts}")
    if v.get("modes"):
        lines.append('  mode [select] one of ["print"]: always "print"')
    return "\n".join(lines)


ROUTE_SYSTEM = """You help a 3D-printing tool decide how to make what a person describes. The tool has parametric generators for parts, and a hinged
latching case that is laid out from a list of sections. Answer with one JSON object and nothing else:
{"route": "part" | "case" | "custom", "kinds": ["up to three generator ids, best first"], "why": "one short sentence"}

- "part": one of the generators below can make it by setting its options. Give the ids that could fit.
- "case": the person wants a hinged or latching storage case or organiser box laid out round specific things (things to drop in, holders with holes, rows of compartments).
- "custom": nothing below can make it, even roughly. Only then.
Prefer "part" whenever a generator is a reasonable fit: its output is tested, a custom shape is not.

Generators (id | name | what it is):
"""

PART_SYSTEM = """You fill in the settings of a parametric part generator from a person's description. Answer with one JSON object and nothing else:
{"kind": "the generator id", "params": {"setting": value, ...}, "say": "one or two plain sentences on what you set and why", "unsure": ["anything you had to guess that the person should check"]}

Rules:
- Use only the settings listed for the generator you pick, spelled exactly. Leave a setting out to keep its default.
- Lengths are millimetres as plain numbers. Convert inches (25.4 mm) and centimetres. A [size] setting may also be a string such as "1/4" for a fraction of an inch.
- [select] settings take exactly one of the listed strings. [bool] is true or false. [num] is a plain number.
- Do not invent dimensions the person didn't give unless the generator needs them: keep the default and list it under "unsure".
- If the description gives a clearance or fit, use it; otherwise leave fits at their defaults.
"""

CASE_SYSTEM = """You lay out a hinged, latching storage case for a 3D-printing tool from a person's description. Answer with one JSON object and nothing else:
{"case": {"size": [160, 100, H], "sections": [...], "section_wall": 1.2, "lid_ribs": true}, "say": "one or two plain sentences", "unsure": ["guesses to check"]}

"size" is [length, width, inside height] in mm; length and width are worked out from the sections, so only the height matters: make it at least the tallest thing plus 2.
"sections" is a list, in order. The first row runs along the back by the hinges; {"kind": "break"} starts a new row in front of it, nearer the latches. Kinds:
- {"kind": "space", "name": str, "x": length, "y": width, "z": height, "fit": room added in total (default 1), "turn": "auto" | "as typed" | "turned", "notch": finger notch width in the wall in front (0 none), "notch_depth": mm, "notch_round": mm}
  a space to drop a thing into. x, y, z are the THING's own size.
- {"kind": "holes", "name": str, "count": n, "d": hole diameter, "depth": hole depth, "ds": [a diameter for each hole, if they differ], "slot_l": lying slot length (0 none), "slot_w": slot width, "slot_d": slot depth}
  a solid block with upright holes for bits, tips or pens, and optionally one lying slot.
- {"kind": "cells", "name": str, "count": n, "x": least length, "y": least width, "scoop": radius of a finger scoop at the front of each floor (0 none)}
  n open compartments for small parts.
- {"kind": "open", "name": str}  whatever is left of the row.
All sizes in mm as plain numbers; convert inches and centimetres. Give holes about 1 mm more than the thing that goes in them unless told otherwise. Up to 16 entries.
"""

CUSTOM_SYSTEM = """You write a short Python recipe that models one 3D-printable part with the build123d library (version 0.10 or later), for a tool that runs it
and returns STL and STEP. Answer with a JSON object on the first line, then the recipe in one ```python block:
{"say": "one or two plain sentences on what you made and its main sizes", "unsure": ["anything you guessed"]}

The recipe must:
- start with `from build123d import *` and may `import math`. No other imports, no file access, no classes, no `with` blocks, no try/except, no names starting with an underscore.
- define `make()` with no arguments, returning ONE solid: a build123d Part made in algebra mode.
- use millimetres, sit on the bed at z = 0 the way it should print, and avoid overhangs steeper than 45 degrees where the design allows.

Algebra mode, the only style to use:
- solids: Box(x, y, z), Cylinder(radius, height), Sphere(radius), Cone(bottom_radius, top_radius, height), Torus(major, minor). By default they are centred on the origin;
  pass align=(Align.CENTER, Align.CENTER, Align.MIN) to stand one on z = 0.
- place: Pos(x, y, z) * shape; turn: Rot(rx, ry, rz) * shape (degrees); both: Pos(...) * Rot(...) * shape.
- join with +, cut with -, intersect with &. Build the result up in a variable: body = body + other; body = body - hole.
- profiles: extrude(Rectangle(w, h), amount=t), extrude(Circle(r), amount=t), extrude(RectangleRounded(w, h, r), amount=t), extrude(Polygon((x, y), ..., align=None), amount=t),
  extrude(RegularPolygon(radius, sides), amount=t). Sketches lie in the XY plane and extrude up Z. revolve(Plane.XZ * Polygon(... , align=None), Axis.Z) spins a profile round Z.
- edges: fillet(body.edges().filter_by(Axis.Z), radius) for upright edges; chamfer(body.edges().group_by(Axis.Z)[-1], length) for the top edges. Keep radii smaller than the walls they are on.
- Make holes longer than the wall they cut (start below, end above) so no skin is left. Offset touching faces by 0.01 so booleans join cleanly.
Keep it simple and robust: a few dozen operations at most, plain arithmetic for positions, loops for repeats. Put the main sizes in named variables at the top of make().
"""


def _route(text: str, ask_) -> dict:
    got = _json(ask_(ROUTE_SYSTEM + _catalog_lines(), text, 400))
    from . import hardware
    kinds = [k for k in got.get("kinds") or [] if k in hardware.KINDS][:3]
    route = got.get("route") if got.get("route") in ("part", "case", "custom") else ("part" if kinds else "custom")
    if route == "part" and not kinds:
        route = "custom"
    return {"route": route, "kinds": kinds, "why": str(got.get("why") or "")[:300]}


def _part(text: str, kinds: list, ask_) -> dict:
    from . import hardware
    specs = "\n\n".join(_fields(k) for k in kinds)
    user = f"Generators you may pick from:\n\n{specs}\n\nThe description:\n{text}"
    err = None
    for _ in range(2):
        got = _json(ask_(PART_SYSTEM, user + (f"\n\nYour last answer was refused by the generator: {err}\nFix it." if err else ""), 1500))
        kind, params = got.get("kind"), got.get("params") if isinstance(got.get("params"), dict) else {}
        if kind not in kinds:
            err = f"kind must be one of {kinds}"
            continue
        if hardware.catalog()["kinds"][kind].get("modes"):
            params = {**params, "mode": "print"}
        try:
            made = hardware.make(kind, **params)
        except (ValueError, TypeError) as e:
            err = str(e)
            continue
        return {"type": "part", "kind": kind, "params": params, "label": made["label"], "size": made["size"],
                "say": str(got.get("say") or "")[:600], "unsure": [str(u)[:200] for u in (got.get("unsure") or [])][:6]}
    raise ValueError(f"the AI couldn't set that part up ({err}). Try giving the sizes more plainly, or pick the part from the list")


def _case(text: str, ask_) -> dict:
    from . import case
    err = None
    for _ in range(2):
        got = _json(ask_(CASE_SYSTEM, text + (f"\n\nYour last answer was refused: {err}\nFix it." if err else ""), 2500))
        c = got.get("case") if isinstance(got.get("case"), dict) else {}
        fields = case.Case.__dataclass_fields__
        c = {k: v for k, v in c.items() if k in fields}
        try:
            if not c.get("sections"):
                raise ValueError("a case needs at least one section")
            plan = case.plan_sections(c["sections"], float(c.get("section_wall") or 1.2))
            size = c.get("size") or [160, 100, 30]
            c["size"] = [round(plan["L"], 2), round(plan["W"], 2), max(float(size[2]) if len(size) > 2 else 30.0, plan["H"], 14.0)]
            case.Case(**{**c, "size": tuple(c["size"])}).check()
        except (ValueError, TypeError, KeyError, IndexError) as e:
            err = str(e)
            continue
        return {"type": "case", "case": c, "say": str(got.get("say") or "")[:600], "unsure": [str(u)[:200] for u in (got.get("unsure") or [])][:6]}
    raise ValueError(f"the AI couldn't lay that case out ({err}). Try listing what goes in it with sizes")


def _custom(text: str, ask_, previous: str | None = None) -> dict:
    user = text if not previous else (f"Here is the recipe for the part as it is now:\n```python\n{previous}```\n\nChange it like this, and give the whole new recipe:\n{text}")
    err, last = None, ""
    for _ in range(3):
        answer = ask_(CUSTOM_SYSTEM, user + (f"\n\nYour last recipe failed:\n```python\n{last}```\nThe error: {err}\nGive a corrected recipe." if err else ""), 4000)
        code = _code(answer)
        try:
            meta = _json(answer[: answer.find("```")] if "```" in answer else "{}")
        except ValueError:
            meta = {}
        try:
            made = sandbox.run(code)
        except sandbox.RecipeError as e:
            err, last = str(e), code
            continue
        return {"type": "custom", "code": code, "size": made["size"], "volume": made["volume"], "solids": made["solids"], "stl": made["stl"], "step": made["step"],
                "say": str(meta.get("say") or "")[:600], "unsure": [str(u)[:200] for u in (meta.get("unsure") or [])][:6]}
    raise ValueError(f"the AI's recipe for that shape didn't work after three tries ({err}). Try describing it more simply, or in steps")


def describe(text: str, ask_=None, previous: dict | None = None) -> dict:
    """What the description comes to: {type: part | case | custom, ...}. `previous` is {code} to change a custom part already made."""
    ask_ = ask_ or ask
    text = str(text or "").strip()
    if len(text) < 4:
        raise ValueError("describe what you want to make: what it is, what it holds or fits, and the sizes you know")
    if len(text) > MAX_TEXT:
        raise ValueError(f"keep the description under {MAX_TEXT} characters")
    if previous and previous.get("code"):
        return _custom(text, ask_, str(previous["code"]))
    r = _route(text, ask_)
    if r["route"] == "part":
        try:
            return {**_part(text, r["kinds"], ask_), "why": r["why"]}
        except ValueError:
            if len(r["kinds"]) == 0:
                raise
            # The site's own part wouldn't take it: fall through to a shape made for the purpose.
    elif r["route"] == "case":
        return {**_case(text, ask_), "why": r["why"]}
    return {**_custom(text, ask_), "why": r["why"]}
