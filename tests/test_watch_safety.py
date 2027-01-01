import os, shutil, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from spritemedic.safety import check_candidate
from spritemedic.llm_repair import treat_llm
from spritemedic.medic import run_tests, scrubbed_env
from spritemedic.watch import check_url, fly_restart, watch_once

HOLDOUT = Path(__file__).parents[1] / "cases_holdout"
GOOD = "```python\ndef page(items, page_no, per_page=10):\n    start = (page_no - 1) * per_page\n    return items[start:start + per_page]\n```"
EVIL = "```python\nimport os\ndef page(items, page_no, per_page=10):\n    os.system('echo pwned')\n    return items\n```"

class SafetyGateTest(unittest.TestCase):
    ORIG = "def page(items, page_no, per_page=10):\n    return items\n"
    def test_rejects_escape_hatches(self):
        for bad in [EVIL.strip("`python\n"),
                    "import subprocess\ndef page(i,p,per_page=10):\n    return i\n",
                    "def page(i,p,per_page=10):\n    return eval('i')\n",
                    "def page(i,p,per_page=10):\n    open('x','w').write('y')\n    return i\n",
                    "def other(i):\n    return i\n",          # deletes page()
                    "def page(:\n"]:                            # syntax error
            self.assertTrue(check_candidate(self.ORIG, bad), bad)
    def test_accepts_normal_fix_with_str_replace(self):
        ok = "def page(items, page_no, per_page=10):\n    s = 'a-b'.replace('-', '_')\n    return items[(page_no-1)*per_page:page_no*per_page]\n"
        self.assertEqual(check_candidate(self.ORIG, ok), [])
    def test_unsafe_candidate_never_runs_then_good_repairs(self):
        replies = iter([EVIL, GOOD])
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            inc = treat_llm(dst, llm_call=lambda p: next(replies))
            self.assertTrue(inc.repaired)
            self.assertIn("safety gate rejected", inc.attempts[0].error_tail)
            self.assertNotIn("os.system", (dst / "app.py").read_text())
            self.assertIn("hash-verified", inc.note)

class ScopeTest(unittest.TestCase):
    def test_custom_target_file_and_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "billing.py").write_text(
                "def total(prices):\n    return sum(prices) - 1\n")
            (d / "helper.py").write_text("TAX = 0\n")
            (d / "test_billing.py").write_text(
                "import unittest\nfrom billing import total\n"
                "class T(unittest.TestCase):\n"
                "    def test_total(self): self.assertEqual(total([1,2]), 3)\n")
            good = "```python\ndef total(prices):\n    return sum(prices)\n```"
            seen = {}
            def fake(prompt):
                seen["prompt"] = prompt
                return good
            inc = treat_llm(d, llm_call=fake, target="billing.py")
            self.assertTrue(inc.repaired)
            self.assertIn("helper.py (read-only context)", seen["prompt"])
            self.assertIn("b/billing.py", (d / "patch.diff").read_text())
    def test_env_secrets_scrubbed_from_test_run(self):
        os.environ["SPRITEMEDIC_TEST_SECRET_KEY"] = "should-not-leak"
        try:
            self.assertNotIn("SPRITEMEDIC_TEST_SECRET_KEY", scrubbed_env())
            with tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp)
                (d / "test_env.py").write_text(
                    "import os, unittest\n"
                    "class T(unittest.TestCase):\n"
                    "    def test_no_secret(self):\n"
                    "        self.assertNotIn('SPRITEMEDIC_TEST_SECRET_KEY', os.environ)\n")
                ok, _ = run_tests(d)
                self.assertTrue(ok)
        finally:
            del os.environ["SPRITEMEDIC_TEST_SECRET_KEY"]

class _Handler(BaseHTTPRequestHandler):
    status = 200
    def do_GET(self):
        self.send_response(self.status); self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *a):
        pass

class WatchTest(unittest.TestCase):
    def serve(self, status):
        _Handler.status = status
        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/health"
    def test_check_url_healthy_and_unhealthy(self):
        self.assertTrue(check_url(self.serve(200))[0])
        ok, detail = check_url(self.serve(500))
        self.assertFalse(ok); self.assertIn("500", detail)
    def test_watch_unhealthy_triggers_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            report = watch_once(url=self.serve(500), case_dir=dst,
                                llm_call=lambda p: GOOD)
            self.assertFalse(report["healthy"])
            self.assertTrue(report["incident"]["repaired"])
    def test_watch_healthy_does_nothing(self):
        report = watch_once(url=self.serve(200))
        self.assertTrue(report["healthy"]); self.assertIsNone(report["incident"])
    def test_redeploy_dry_run_and_double_gate(self):
        self.assertIn("DRY-RUN", fly_restart("myapp", "abc123"))
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            report = watch_once(url=self.serve(500), fly_app=None,
                                case_dir=dst, redeploy=True,
                                llm_call=lambda p: GOOD)
            self.assertIsNone(report["redeploy"])  # no fly app, no redeploy
if __name__ == "__main__": unittest.main()
