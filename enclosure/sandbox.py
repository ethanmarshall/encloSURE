"""Run a short build123d recipe that an AI model wrote, fenced in.

The recipe is text from a language model, so it is treated as hostile: it is read before it is run
and refused if it reaches for anything but geometry, and then it runs in a separate process that
has no secrets in its environment, a short time limit, and a throwaway folder. What comes back is
the solid it made, as STL and STEP, or the reason it failed.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ALLOWED_IMPORTS = {"build123d", "math"}
# Names a recipe has no business using: ways out to the system, to files, or to its own machinery.
BANNED_NAMES = {"__import__", "eval", "exec", "compile", "open", "input", "breakpoint", "help", "exit", "quit", "globals", "locals", "vars",
                "getattr", "setattr", "delattr", "memoryview", "type", "object", "super", "classmethod", "staticmethod", "property",
                "os", "sys", "subprocess", "socket", "shutil", "pathlib", "importlib", "builtins", "ctypes", "pickle",
                "Mesher", "ExportSVG", "ExportDXF", "Drawing"}
MAX_CODE = 12000
MAX_SIZE = 600.0      # mm, the longest side a recipe's part may have


class RecipeError(ValueError):
    """The recipe was refused, or it ran and failed. The message is fit to show, and to hand back to the model."""


def check(code: str) -> None:
    """Refuse a recipe that does anything but import build123d and math and compute geometry."""
    if len(code) > MAX_CODE:
        raise RecipeError("the recipe is too long")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise RecipeError(f"the recipe isn't valid Python: {e.msg} on line {e.lineno}") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    raise RecipeError(f"the recipe may only import build123d and math, not {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "") not in ALLOWED_IMPORTS or node.level:
                raise RecipeError(f"the recipe may only import build123d and math, not {node.module}")
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_NAMES:
                raise RecipeError(f"the recipe may not use .{node.attr}")
            if node.attr.startswith("_"):
                raise RecipeError(f"the recipe may not use private attributes (.{node.attr})")
            if node.attr.startswith(("export_", "import_")) or node.attr in ("system", "popen", "environ", "write", "read", "save", "load", "format", "format_map"):
                raise RecipeError(f"the recipe may not read or write files (.{node.attr})")
        elif isinstance(node, ast.Name):
            if node.id in BANNED_NAMES or node.id.startswith("__") or node.id.startswith(("export_", "import_")):
                raise RecipeError(f"the recipe may not use {node.id}")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.ClassDef, ast.AsyncFunctionDef, ast.Await, ast.With, ast.AsyncWith, ast.Try, ast.Raise, ast.Delete)):
            raise RecipeError(f"the recipe may not use '{type(node).__name__.lower()}' statements: keep it to plain geometry")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "make" for n in tree.body):
        raise RecipeError("the recipe must define a function make() that returns the part")


# The runner is a separate program, so nothing of the server's is in reach of the recipe.
_RUNNER = r'''
import json, sys, math
code_path, out_dir = sys.argv[1], sys.argv[2]
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (75, 80))
    resource.setrlimit(resource.RLIMIT_FSIZE, (80 * 1024 * 1024, 80 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
except Exception:
    pass
import builtins as _b
import build123d
_real_import = _b.__import__
def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name not in ("build123d", "math"):
        raise ImportError("only build123d and math may be imported")
    return _real_import(name, globals, locals, fromlist, level)
_safe = {k: getattr(_b, k) for k in (
    "abs", "all", "any", "bool", "dict", "enumerate", "filter", "float", "int", "isinstance", "len", "list", "map", "max", "min", "pow", "print",
    "range", "reversed", "round", "set", "sorted", "str", "sum", "tuple", "zip", "True", "False", "None", "ValueError", "Exception", "divmod")
    if hasattr(_b, k)}
_safe["__import__"] = _import
ns = {"__builtins__": _safe, "__name__": "recipe"}
def fail(msg):
    json.dump({"ok": False, "error": msg[:900]}, open(out_dir + "/result.json", "w")); sys.exit(0)
try:
    exec(compile(open(code_path).read(), "recipe", "exec"), ns)
    part = ns["make"]()
except Exception as e:
    import traceback
    tb = traceback.extract_tb(e.__traceback__)
    line = next((f.lineno for f in reversed(tb) if f.filename == "recipe"), None)
    fail(f"{type(e).__name__}: {e}" + (f" (line {line} of the recipe)" if line else ""))
from build123d import Compound, Shape, export_step, export_stl, Pos
if hasattr(part, "part") and not isinstance(part, Shape):
    part = part.part                     # a BuildPart
if isinstance(part, (list, tuple)):
    part = Compound(children=list(part))
if not isinstance(part, Shape):
    fail("make() must return a build123d solid (a Part), not " + type(part).__name__)
solids = part.solids()
if not solids:
    fail("make() returned a shape with no solid in it (a sketch or an empty result): extrude or revolve it into a solid")
bb = part.bounding_box()
size = [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)]
if max(size) > %(max_size)s or min(size) <= 0:
    fail("the part is %%s mm: it must be between 0 and %(max_size)s mm each way" %% size)
if not part.is_valid:
    fail("the solid is not valid (a boolean left a broken surface): simplify the step that joins or cuts, or offset touching faces slightly")
part = Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * part
export_stl(part, out_dir + "/part.stl", tolerance=0.05, angular_tolerance=0.3)
export_step(part, out_dir + "/part.step")
json.dump({"ok": True, "size": size, "volume": round(part.volume, 1), "solids": len(solids)}, open(out_dir + "/result.json", "w"))
''' % {"max_size": MAX_SIZE}


def run(code: str, timeout: float = 90.0) -> dict:
    """Check and run a recipe. Returns {size, volume, solids, stl (bytes), step (bytes)}; raises RecipeError with the reason."""
    check(code)
    with tempfile.TemporaryDirectory(prefix="recipe_") as d:
        (Path(d) / "recipe.py").write_text(code, encoding="utf-8")
        (Path(d) / "runner.py").write_text(_RUNNER, encoding="utf-8")
        out = Path(d) / "out"
        out.mkdir()
        # Nothing of the server's environment goes along: no passwords, no keys, no proxy settings.
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": d, "TMPDIR": d, "PYTHONDONTWRITEBYTECODE": "1"}
        drop = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            # The server runs as root in its container: the recipe runs as "nobody", so it can't read the server's
            # own memory or environment (/proc), its files, or signal it.
            os.chmod(d, 0o755)
            os.chmod(out, 0o777)

            def drop():
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            env["HOME"] = env["TMPDIR"] = str(out)
        try:
            proc = subprocess.run([sys.executable, "-I", str(Path(d) / "runner.py"), str(Path(d) / "recipe.py"), str(out)],
                                  cwd=str(out), env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=drop)
        except subprocess.TimeoutExpired:
            raise RecipeError(f"the recipe ran for more than {timeout:g} seconds: it is doing too much (too many booleans, or a loop that is too long)") from None
        result = out / "result.json"
        if not result.exists():
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["no output"]
            raise RecipeError(f"the recipe stopped without a result: {tail[0][:300]}")
        got = json.loads(result.read_text())
        if not got.get("ok"):
            raise RecipeError(got.get("error") or "the recipe failed")
        return {"size": got["size"], "volume": got["volume"], "solids": got["solids"],
                "stl": (out / "part.stl").read_bytes(), "step": (out / "part.step").read_bytes()}
