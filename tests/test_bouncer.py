import os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).parents[1]))
from spritemedic.bouncer import mint, verify
from spritemedic.__main__ import main
from spritemedic.watch import watch_once

SECRET = "owner-secret-for-tests"
HOLDOUT = Path(__file__).parents[1] / "cases_holdout"
GOOD = ("```python\ndef page(items, page_no, per_page=10):\n"
        "    start = (page_no - 1) * per_page\n"
        "    return items[start:start + per_page]\n```")

class BouncerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.replay = Path(self.tmp.name) / "used.json"
    def tearDown(self):
        self.tmp.cleanup()
    def check(self, token, scope="approve-redeploy", resource="fly:myapp",
              **kw):
        return verify(token, scope, resource, secret=SECRET,
                      replay_path=self.replay, **kw)

    def test_valid_pass_admitted_once_then_replay_denied(self):
        tok = mint("approve-redeploy", "fly:myapp", secret=SECRET)
        ok, why = self.check(tok)
        self.assertTrue(ok, why); self.assertIn("ADMITTED", why)
        ok, why = self.check(tok)                      # same pass again
        self.assertFalse(ok); self.assertIn("replay", why)

    def test_peek_does_not_consume(self):
        tok = mint("approve-redeploy", "fly:myapp", secret=SECRET)
        self.assertTrue(self.check(tok, consume=False)[0])
        self.assertTrue(self.check(tok)[0])            # still spendable

    def test_fail_closed_matrix(self):
        tok = mint("approve-redeploy", "fly:myapp", secret=SECRET)
        cases = [
            ("", "approve-redeploy", "fly:myapp", {}),                 # none
            ("garbage", "approve-redeploy", "fly:myapp", {}),          # shape
            (tok[:-2] + "xx", "approve-redeploy", "fly:myapp", {}),    # sig
            (tok, "approve-patch", "fly:myapp", {}),                   # scope
            (tok, "approve-redeploy", "fly:other", {}),                # door
            (tok, "approve-redeploy", "fly:myapp",
             {"secret": "wrong"}),                                     # secret
        ]
        for token, scope, resource, kw in cases:
            ok, why = verify(token, scope, resource,
                             secret=kw.get("secret", SECRET),
                             replay_path=self.replay, consume=False)
            self.assertFalse(ok, (token, scope, resource))
            self.assertIn("DENIED", why)
        # No secret configured at all: deny even a real pass.
        ok, why = verify(tok, "approve-redeploy", "fly:myapp", secret="",
                         replay_path=self.replay)
        self.assertFalse(ok); self.assertIn("fail-closed", why)

    def test_expiry_and_ttl_cap(self):
        tok = mint("approve-patch", "case:pagination", ttl=999999,
                   secret=SECRET, now=1000)
        self.assertTrue(verify(tok, "approve-patch", "case:pagination",
                               secret=SECRET, now=1000 + 3599,
                               consume=False,
                               replay_path=self.replay)[0])
        ok, why = verify(tok, "approve-patch", "case:pagination",
                         secret=SECRET, now=1000 + 3601, consume=False,
                         replay_path=self.replay)
        self.assertFalse(ok); self.assertIn("expired", why)

    def test_mint_requires_secret_and_known_scope(self):
        with self.assertRaises(ValueError):
            mint("approve-redeploy", "fly:myapp", secret="")
        with self.assertRaises(ValueError):
            mint("do-anything", "fly:myapp", secret=SECRET)

    def test_cli_mint_and_verify_roundtrip(self):
        env = {"SPRITEMEDIC_BOUNCER_SECRET": SECRET,
               "SPRITEMEDIC_HOME": self.tmp.name}
        with mock.patch.dict(os.environ, env):
            import io, contextlib
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["bouncer", "mint", "--scope", "approve-patch",
                           "--resource", "case:pagination"])
            self.assertEqual(rc, 0)
            tok = out.getvalue().strip()
            self.assertTrue(tok.startswith("sm1."))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["bouncer", "verify", "--token", tok,
                                       "--scope", "approve-patch",
                                       "--resource", "case:pagination"]), 0)
                self.assertEqual(main(["bouncer", "verify", "--token", tok,
                                       "--scope", "approve-redeploy",
                                       "--resource", "case:pagination"]), 1)

    def test_treat_require_approval_denies_without_pass(self):
        env = {"SPRITEMEDIC_BOUNCER_SECRET": SECRET,
               "SPRITEMEDIC_HOME": self.tmp.name}
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            with mock.patch.dict(os.environ, env):
                rc = main(["treat", str(dst), "--require-approval"])
            self.assertEqual(rc, 1)                    # denied at the door

    def test_redeploy_execution_denied_without_pass(self):
        # Healthy=False via fly_app check failing (no token -> API error
        # path is avoided by mocking); repair succeeds; execute requested
        # with env gate open but NO bouncer pass -> nothing restarts.
        env = {"SPRITEMEDIC_BOUNCER_SECRET": SECRET,
               "SPRITEMEDIC_HOME": self.tmp.name,
               "SPRITEMEDIC_ALLOW_REDEPLOY": "1"}
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            with mock.patch.dict(os.environ, env), \
                 mock.patch("spritemedic.watch.check_fly_app",
                            return_value=(False, "machine states: stopped")), \
                 mock.patch("spritemedic.watch.fly_machines",
                            return_value=[{"id": "m1"}]), \
                 mock.patch("spritemedic.watch.fly_restart",
                            side_effect=lambda a, i, dry_run=True:
                            "DRY" if dry_run else "RESTARTED") as restart:
                report = watch_once(fly_app="myapp", case_dir=dst,
                                    redeploy=True, execute_redeploy=True,
                                    llm_call=lambda p: GOOD)
            self.assertTrue(report["incident"]["repaired"])
            self.assertNotIn("RESTARTED", report["redeploy"])
            self.assertTrue(any("bouncer" in r for r in report["redeploy"]))
            # Only dry-run shape calls, never a real restart.
            self.assertTrue(all(c.kwargs.get("dry_run", True)
                                for c in restart.call_args_list))

    def test_redeploy_execution_admitted_with_pass(self):
        env = {"SPRITEMEDIC_BOUNCER_SECRET": SECRET,
               "SPRITEMEDIC_HOME": self.tmp.name,
               "SPRITEMEDIC_ALLOW_REDEPLOY": "1"}
        tok = mint("approve-redeploy", "fly:myapp", secret=SECRET)
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "pagination"
            shutil.copytree(HOLDOUT / "pagination", dst)
            with mock.patch.dict(os.environ, env), \
                 mock.patch("spritemedic.watch.check_fly_app",
                            return_value=(False, "machine states: stopped")), \
                 mock.patch("spritemedic.watch.fly_machines",
                            return_value=[{"id": "m1"}]), \
                 mock.patch("spritemedic.watch.fly_restart",
                            return_value="RESTARTED") as restart:
                report = watch_once(fly_app="myapp", case_dir=dst,
                                    redeploy=True, execute_redeploy=True,
                                    llm_call=lambda p: GOOD,
                                    approval_token=tok)
            self.assertEqual(report["redeploy"], ["RESTARTED"])
            restart.assert_called_once_with("myapp", "m1", dry_run=False)
            # Pass was consumed: presenting it again is a replay.
            with mock.patch.dict(os.environ, env):
                ok, why = verify(tok, "approve-redeploy", "fly:myapp",
                                 secret=SECRET)
            self.assertFalse(ok); self.assertIn("replay", why)

if __name__ == "__main__":
    unittest.main()
