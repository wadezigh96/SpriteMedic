import shutil, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from spritemedic.llm_repair import treat_llm, extract_code
from spritemedic.medic import treat
HOLDOUT = Path(__file__).parents[1] / "cases_holdout"

GOOD = "```python\ndef page(items, page_no, per_page=10):\n    start = (page_no - 1) * per_page\n    return items[start:start + per_page]\n```"
BAD = "```python\ndef page(items, page_no, per_page=10):\n    return items[:per_page]\n```"

class HoldoutTest(unittest.TestCase):
    def copy(self, name, tmp):
        dst = Path(tmp) / name
        shutil.copytree(HOLDOUT / name, dst)
        return dst
    def test_regex_repairs_cannot_fix_holdout(self):
        for name in ["pagination", "mutable_default", "timezone"]:
            with tempfile.TemporaryDirectory() as tmp:
                inc = treat(self.copy(name, tmp))
                self.assertFalse(inc.repaired, name)
    def test_llm_loop_rollback_then_repair(self):
        replies = iter([BAD, GOOD])
        with tempfile.TemporaryDirectory() as tmp:
            dst = self.copy("pagination", tmp)
            inc = treat_llm(dst, llm_call=lambda p: next(replies))
            self.assertTrue(inc.repaired)
            self.assertEqual([a.passed for a in inc.attempts], [False, True])
            self.assertTrue((dst / "patch.diff").exists())
            self.assertIn("human", (dst / "PR_BODY.md").read_text())
    def test_llm_loop_restores_original_on_total_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = self.copy("pagination", tmp)
            original = (dst / "app.py").read_text()
            inc = treat_llm(dst, max_attempts=2, llm_call=lambda p: BAD)
            self.assertFalse(inc.repaired)
            self.assertEqual((dst / "app.py").read_text(), original)
    def test_no_llm_configured_is_honest(self):
        import os
        saved = {k: os.environ.pop(k, None) for k in
                 ("SPRITEMEDIC_OPENROUTER_GATEWAY", "OPENROUTER_API_KEY")}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                inc = treat_llm(self.copy("pagination", tmp))
                self.assertFalse(inc.repaired)
                self.assertIn("unavailable", inc.note)
        finally:
            for k, v in saved.items():
                if v: os.environ[k] = v
    def test_extract_code(self):
        self.assertEqual(extract_code(GOOD).strip().splitlines()[0],
                         "def page(items, page_no, per_page=10):")
if __name__ == "__main__": unittest.main()
