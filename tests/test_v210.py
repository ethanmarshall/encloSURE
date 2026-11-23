"""v2.10: describe a custom part. The model is faked; the routing, checking, retries and the fence are real."""

import json

import pytest
from fastapi.testclient import TestClient

from enclosure import ask as describe, sandbox, web

GOOD = '''from build123d import *

def make():
    w = 40
    body = Box(w, 20, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body = body - Pos(0, 0, -1) * Cylinder(3, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return body
'''


def fake(*answers):
    left, seen = list(answers), []

    def ask(system, user, max_tokens=0):
        seen.append(user)
        return left.pop(0)
    ask.seen = seen
    return ask


def test_routes_to_a_listed_part_and_fills_it_in():
    ask = fake(json.dumps({"route": "part", "kinds": ["shaft_collar", "nonsense"], "why": "a collar"}),
               '```json\n' + json.dumps({"kind": "shaft_collar", "params": {"shaft_d": 12.7, "width": 12}, "say": "A collar for a half inch shaft.", "unsure": ["width"]}) + '\n```')
    got = describe.describe("a collar for a 1/2 inch shaft, 12 mm wide", ask)
    assert got["type"] == "part" and got["kind"] == "shaft_collar" and got["params"]["shaft_d"] == 12.7 and got["unsure"] == ["width"]


def test_a_refused_setting_goes_back_to_the_model_once():
    ask = fake(json.dumps({"route": "part", "kinds": ["shaft_collar"]}),
               json.dumps({"kind": "shaft_collar", "params": {"shaft_d": -4}}),
               json.dumps({"kind": "shaft_collar", "params": {"shaft_d": 8}}))
    got = describe.describe("a collar for an 8 mm shaft", ask)
    assert got["params"]["shaft_d"] == 8 and "refused" in ask.seen[2]


def test_routes_to_a_case_and_sizes_it_from_the_sections():
    secs = [{"kind": "space", "name": "meter", "x": 150, "y": 60, "z": 25}, {"kind": "break"}, {"kind": "cells", "name": "bits", "count": 6, "x": 20, "y": 20}]
    ask = fake(json.dumps({"route": "case", "kinds": []}), json.dumps({"case": {"size": [1, 1, 20], "sections": secs, "bogus": 1}, "say": "A case."}))
    got = describe.describe("a hinged case for my multimeter and six compartments", ask)
    assert got["type"] == "case" and "bogus" not in got["case"] and got["case"]["size"][0] > 150 and got["case"]["size"][2] >= 25


def test_a_new_shape_is_run_and_a_broken_recipe_is_retried():
    bad = GOOD.replace("return body", "return bodyy")
    ask = fake(json.dumps({"route": "custom", "kinds": []}), '{"say": "x"}\n```python\n' + bad + "```",
               '{"say": "A plate with a hole.", "unsure": []}\n```python\n' + GOOD + "```")
    got = describe.describe("a 40 x 20 x 5 plate with a 6 mm hole in the middle", ask)
    assert got["type"] == "custom" and got["size"] == [40, 20, 5] and got["stl"][:5] and got["say"] == "A plate with a hole." and "bodyy" in ask.seen[2]


def test_changing_a_custom_part_sends_the_recipe_back():
    ask = fake('{"say": "Thicker."}\n```python\n' + GOOD.replace("20, 5", "20, 8") + "```")
    got = describe.describe("make it 8 thick", ask, previous={"code": GOOD})
    assert got["size"][2] == 8 and "def make" in ask.seen[0]


def test_gives_up_plainly_after_three_bad_recipes():
    ask = fake(json.dumps({"route": "custom"}), *["```python\nimport os\ndef make():\n    return 1\n```"] * 3)
    with pytest.raises(ValueError, match="three tries"):
        describe.describe("something odd", ask)


@pytest.mark.parametrize("code", [
    "import os\ndef make():\n    return 1\n", "from build123d import *\ndef make():\n    return open('/etc/passwd')\n",
    "from build123d import *\ndef make():\n    return Box(1,1,1).__class__\n", "from build123d import *\nx = 1\n",
    "from build123d import *\ndef make():\n    export_stl(Box(1,1,1), '/tmp/x')\n", "from build123d import *\ndef make():\n    return getattr(Box, 'x')\n",
    "from build123d import *\ndef make():\n    with BuildPart() as p:\n        Box(1,1,1)\n    return p.part\n"])
def test_the_fence_refuses(code):
    with pytest.raises(sandbox.RecipeError):
        sandbox.check(code)


def test_the_recipe_cannot_see_the_servers_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-key")
    monkeypatch.setenv("ENCLOSURE_PASSWORD", "pw")
    with pytest.raises(sandbox.RecipeError):      # even if the reading got past the check, nothing is there to read
        sandbox.run("from build123d import *\nimport math\ndef make():\n    return math.os.environ['ANTHROPIC_API_KEY']\n")


def test_endpoints(monkeypatch):
    monkeypatch.delenv("ENCLOSURE_PASSWORD", raising=False)
    c = TestClient(web.app)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert c.get("/api/ask").json() == {"ready": False}
    assert c.post("/api/ask", json={"text": "a bracket"}).status_code == 503
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(describe, "ask", fake(json.dumps({"route": "custom"}), "```python\n" + GOOD + "```"))
    got = c.post("/api/ask", json={"text": "a plate with a hole"}).json()
    assert got["type"] == "custom" and got["base"] and "stl" not in got and "step" not in got
    assert c.post("/api/custom", json={"code": GOOD}).json()["size"] == [40, 20, 5]
    z = c.post("/api/custom", json={"code": GOOD, "download": True, "text": "plate with a hole"})
    assert z.headers["content-type"] == "application/zip" and len(z.content) > 2000
    assert c.post("/api/custom", json={"code": "import os"}).status_code == 400


def test_a_plate_takes_a_case_and_a_described_part(monkeypatch):
    monkeypatch.delenv("ENCLOSURE_PASSWORD", raising=False)
    c = TestClient(web.app)
    body = {"box": None, "parts": [{"kind": "shaft_collar", "params": {}, "qty": 2}], "cases": [{"case": {"size": [100, 60, 30]}, "qty": 1}],
            "customs": [{"code": GOOD, "name": "my plate", "qty": 2}], "bed": "bambu-h3c", "material": "PETG"}
    got = c.post("/api/plate", json=body).json()
    names = [n for p in got["parts"] for n in p]
    assert {"tray", "lid", "my_plate_1", "my_plate_2", "shaft_collar_1_1"} <= set(names) and got["estimate"]["grams"] > 0
    assert c.post("/api/plate", json={"customs": [{"code": "import os"}]}).status_code == 400
