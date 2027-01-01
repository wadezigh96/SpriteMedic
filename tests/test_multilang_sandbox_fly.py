"""Multi-file / JavaScript repair, sandbox isolation, Fly API client
against a local mock Machines API server (no live Fly token claimed)."""
import json, os, shutil, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from spritemedic.llm_repair import treat_llm, extract_files
from spritemedic.medic import run_tests, run_tests_detailed
from spritemedic.safety import check_candidate_js, check_candidate_for
from spritemedic.watch import FlyClient, FlyAPIError, check_fly_app, fly_restart, fly_status

ROOT = Path(__file__).parents[1]
JS_GOOD = """```file:app.js
function page(items, pageNo, perPage = 10) {
  const start = (pageNo - 1) * perPage;
  return items.slice(start, start + perPage);
}
module.exports = { page };
```"""
MULTI_GOOD = """```file:pricing.py
def subtotal(prices):
    return sum(prices)
```
```file:tax.js
function withTax(amount) { return amount * 1.1; }
module.exports = { withTax };
```"""


class JavaScriptRepairTest(unittest.TestCase):
    def test_js_single_file_repaired_via_node_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(ROOT / "cases_js" / "pagination", dst)
            ok, _ = run_tests(dst)               # reproduces (node --test)
            self.assertFalse(ok)
            inc = treat_llm(dst, llm_call=lambda p: JS_GOOD, target="app.js")
            self.assertTrue(inc.repaired, inc.note)
            self.assertIn("sandboxed", inc.note)
            self.assertIn("b/app.js", (dst / "patch.diff").read_text())

    def test_js_safety_gate(self):
        orig = "function f(){return 1}\nmodule.exports = { f };\n"
        self.assertEqual(check_candidate_for("app.js", orig, orig), [])
        for bad in ['const cp = require("child_process");\nmodule.exports={f:()=>1};',
                    'module.exports = { f: () => eval("1") };',
                    'module.exports = { f: () => process.env.SECRET };',
                    'function g(){}\nmodule.exports = { g };']:  # drops f
            self.assertTrue(check_candidate_js(orig, bad), bad)

    def test_js_evil_candidate_never_runs(self):
        evil = '```file:app.js\nconst cp=require("child_process");\n' \
               'function page(i){cp.execSync("echo pwned");return i}\n' \
               'module.exports={page};\n```'
        replies = iter([evil, JS_GOOD])
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(ROOT / "cases_js" / "pagination", dst)
            inc = treat_llm(dst, llm_call=lambda p: next(replies),
                            target="app.js")
            self.assertTrue(inc.repaired)
            self.assertIn("safety gate rejected", inc.attempts[0].error_tail)


class MultiFileRepairTest(unittest.TestCase):
    def test_python_plus_js_two_files_one_incident(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "billing"
            shutil.copytree(ROOT / "cases_multi" / "billing", dst)
            inc = treat_llm(dst, llm_call=lambda p: MULTI_GOOD,
                            targets=["pricing.py", "tax.js"])
            self.assertTrue(inc.repaired, inc.note)
            diff = (dst / "patch.diff").read_text()
            self.assertIn("b/pricing.py", diff)
            self.assertIn("b/tax.js", diff)

    def test_undeclared_file_reply_rejected_and_rolled_back(self):
        sneaky = MULTI_GOOD + "\n```file:../evil.py\nx = 1\n```"
        replies = iter([sneaky, MULTI_GOOD])
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "billing"
            shutil.copytree(ROOT / "cases_multi" / "billing", dst)
            inc = treat_llm(dst, llm_call=lambda p: next(replies),
                            targets=["pricing.py", "tax.js"])
            self.assertTrue(inc.repaired)
            self.assertIn("undeclared", inc.attempts[0].error_tail)
            self.assertFalse((Path(tmp) / "evil.py").exists())

    def test_extract_files_single_plain_block_backcompat(self):
        self.assertEqual(
            extract_files("```python\nx = 1\n```", ["app.py"]),
            {"app.py": "x = 1\n"})
        self.assertIsNone(extract_files("```python\nx=1\n```",
                                        ["a.py", "b.py"]))


class SandboxTest(unittest.TestCase):
    def case(self, tmp, body):
        d = Path(tmp)
        (d / "app.py").write_text(body)
        (d / "test_app.py").write_text(
            "import unittest, app\n"
            "class T(unittest.TestCase):\n"
            "    def test_it(self): self.assertEqual(app.f(), 1)\n")
        return d

    def test_candidate_cannot_write_original_or_read_secret_env(self):
        os.environ["SPRITEMEDIC_SANDBOX_SECRET_KEY"] = "nope"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                d = self.case(tmp,
                    "import os\n"
                    "def f():\n"
                    "    assert 'SPRITEMEDIC_SANDBOX_SECRET_KEY' not in os.environ\n"
                    "    open('marker.txt', 'w').write('x')\n"   # cwd is a copy
                    "    return 1\n")
                result = run_tests_detailed(d)
                self.assertTrue(result.ok, result.output)
                self.assertIn(result.mode, ("bwrap", "unshare", "plain"))
                self.assertFalse((d / "marker.txt").exists(),
                                 "candidate wrote into the original folder")
        finally:
            del os.environ["SPRITEMEDIC_SANDBOX_SECRET_KEY"]

    def test_network_blocked_when_namespace_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.case(tmp,
                "import socket\n"
                "def f():\n"
                "    try:\n"
                "        socket.create_connection(('1.1.1.1', 80), timeout=2)\n"
                "        return 0\n"
                "    except OSError:\n"
                "        return 1\n")
            result = run_tests_detailed(d)
            if result.mode in ("bwrap", "unshare"):
                self.assertTrue(result.ok, result.output)
            else:  # plain mode honestly cannot promise this
                self.skipTest(f"sandbox mode {result.mode}: no net namespace")

    def test_home_not_visible_under_bwrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.case(tmp,
                "import os\n"
                "def f():\n"
                "    return 1 if not os.path.exists('/home') or "
                "not os.listdir('/home') else 0\n")
            result = run_tests_detailed(d)
            if result.mode == "bwrap":
                self.assertTrue(result.ok, result.output)
            else:
                self.skipTest(f"sandbox mode {result.mode}: /home may exist")

    def test_timeout_kills_process_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.case(tmp, "import time\ndef f():\n    time.sleep(30)\n")
            result = run_tests_detailed(d, timeout=2)
            self.assertFalse(result.ok)
            self.assertIn("timed out", result.output)


class _FlyHandler(BaseHTTPRequestHandler):
    machines = [{"id": "m1", "state": "started", "region": "sin"},
                {"id": "m2", "state": "started", "region": "sin"}]
    seen = []
    def _reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        type(self).seen.append(("GET", self.path,
                                self.headers.get("Authorization")))
        if self.path == "/apps/myapp/machines":
            self._reply(200, type(self).machines)
        elif self.path == "/apps/ghost/machines":
            self._reply(404, {"error": "app not found"})
        else:
            self._reply(401, {"error": "unauthorized"})
    def do_POST(self):
        type(self).seen.append(("POST", self.path,
                                self.headers.get("Authorization")))
        self._reply(200, {"ok": True})
    def log_message(self, *a):
        pass


class FlyMockTest(unittest.TestCase):
    def setUp(self):
        _FlyHandler.seen = []
        _FlyHandler.machines = [{"id": "m1", "state": "started",
                                 "region": "sin"}]
        self.srv = HTTPServer(("127.0.0.1", 0), _FlyHandler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.client = FlyClient(
            base_url=f"http://127.0.0.1:{self.srv.server_port}",
            token="test-token")

    def test_list_machines_healthy_and_auth_header(self):
        status = fly_status("myapp", self.client)
        self.assertTrue(status["healthy"])
        self.assertEqual(status["machines"][0]["id"], "m1")
        self.assertEqual(_FlyHandler.seen[0][2], "Bearer test-token")

    def test_unhealthy_state_and_404(self):
        _FlyHandler.machines = [{"id": "m1", "state": "stopped"}]
        ok, detail = check_fly_app("myapp", self.client)
        self.assertFalse(ok); self.assertIn("stopped", detail)
        with self.assertRaises(FlyAPIError) as ctx:
            self.client.machines("ghost")
        self.assertIn("404", str(ctx.exception))

    def test_restart_post_path_and_dry_run_sends_nothing(self):
        self.assertIn("DRY-RUN", fly_restart("myapp", "m1", client=self.client))
        self.assertEqual(_FlyHandler.seen, [])
        out = fly_restart("myapp", "m1", dry_run=False, client=self.client)
        self.assertIn("HTTP 200", out)
        self.assertEqual(_FlyHandler.seen[0][:2],
                         ("POST", "/apps/myapp/machines/m1/restart"))

    def test_unconfigured_is_honest_not_fake_live(self):
        saved = {k: os.environ.pop(k, None)
                 for k in ("FLY_API_TOKEN", "SPRITEMEDIC_FLY_GATEWAY")}
        try:
            status = fly_status("myapp")
            self.assertFalse(status["configured"])
            self.assertIsNone(status["healthy"])
            self.assertIn("not performed", status["detail"])
        finally:
            for k, v in saved.items():
                if v:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
