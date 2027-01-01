"""Hermes bridge tests. The 'hermes' binary here is a fake script that
mimics the real one-shot CLI contract (`hermes -z <prompt> ...` printing
a reply); these tests prove SpriteMedic's side of the integration —
invocation, JSON parsing, prompt injection, honest fallback — not that
Hermes itself ran. Live Hermes evidence is labelled separately."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spritemedic.hermes_bridge import consult_hermes, hermes_status
from spritemedic.llm_repair import treat_llm

FAKE_HERMES = """#!/usr/bin/env python3
import json, sys
assert sys.argv[1] == "-z", sys.argv
print(json.dumps({"diagnosis": "off-by-one in slice end",
                  "strategy": "use start:start+size",
                  "risk": "breaking empty-page behaviour"}))
"""

BAD_HERMES = """#!/usr/bin/env python3
print("I think the bug is somewhere, good luck!")
"""


def _write_binary(tmp: Path, body: str) -> str:
    p = tmp / "hermes"
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


class TestHermesBridge(unittest.TestCase):
    def test_missing_binary_is_honest_unavailable(self):
        with mock.patch.dict(os.environ, {"HERMES_BIN": ""}), \
                mock.patch("spritemedic.hermes_bridge.shutil.which",
                           return_value=None):
            plan = consult_hermes("app.py", "x=1", "FAIL")
        self.assertFalse(plan.available)
        self.assertIn("not found", plan.reason)
        self.assertEqual(plan.prompt_block(), "")

    def test_fake_binary_plan_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = _write_binary(Path(tmp), FAKE_HERMES)
            with mock.patch.dict(os.environ, {"HERMES_BIN": binary}):
                plan = consult_hermes("app.py", "def page(): ...", "FAIL")
                self.assertTrue(hermes_status()["installed"])
        self.assertTrue(plan.available)
        self.assertIn("off-by-one", plan.diagnosis)
        self.assertIn("Hermes Agent planner", plan.prompt_block())

    def test_unparseable_reply_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = _write_binary(Path(tmp), BAD_HERMES)
            with mock.patch.dict(os.environ, {"HERMES_BIN": binary}):
                plan = consult_hermes("app.py", "x=1", "FAIL")
        self.assertFalse(plan.available)
        self.assertIn("no JSON", plan.reason)

    def test_plan_injected_into_repair_prompt(self):
        prompts = []

        def fake_llm(prompt):
            prompts.append(prompt)
            return "```python\ndef add(a, b):\n    return a + b  # fixed\n```"

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            case.mkdir()
            (case / "app.py").write_text(
                "def add(a, b):\n    return a - b\n")
            (case / "test_app.py").write_text(
                "import unittest\nfrom app import add\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self): self.assertEqual(add(2, 3), 5)\n")
            binary = _write_binary(Path(tmp), FAKE_HERMES)
            with mock.patch.dict(os.environ, {"HERMES_BIN": binary}):
                incident = treat_llm(case, llm_call=fake_llm, hermes=True)
        self.assertTrue(incident.repaired)
        self.assertIn("Hermes planner consulted", incident.hermes)
        self.assertIn("Second opinion (Hermes Agent planner", prompts[0])
        self.assertIn("off-by-one", prompts[0])

    def test_unavailable_hermes_does_not_block_repair(self):
        def fake_llm(prompt):
            assert "Second opinion" not in prompt
            return "```python\ndef add(a, b):\n    return a + b  # fixed\n```"

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            case.mkdir()
            (case / "app.py").write_text(
                "def add(a, b):\n    return a - b\n")
            (case / "test_app.py").write_text(
                "import unittest\nfrom app import add\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self): self.assertEqual(add(2, 3), 5)\n")
            with mock.patch.dict(os.environ, {"HERMES_BIN": ""}), \
                    mock.patch("spritemedic.hermes_bridge.shutil.which",
                               return_value=None):
                incident = treat_llm(case, llm_call=fake_llm, hermes=True)
        self.assertTrue(incident.repaired)
        self.assertIn("unavailable", incident.hermes)


if __name__ == "__main__":
    unittest.main()
