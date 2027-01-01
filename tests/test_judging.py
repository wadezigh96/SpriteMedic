"""Hack-mas criteria: persistent Sprite memory, Box connector wiring,
Ugliest Sweater mode."""
import tempfile
import unittest
from pathlib import Path

from spritemedic.__main__ import archive_bundle, demo, main
from spritemedic.chart import ugly_sweater
from spritemedic.medic import Incident, LocalMemory


class TestPersistentMemory(unittest.TestCase):
    def test_memory_survives_restart_and_recalls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "memory.json"
            LocalMemory(path).remember(Incident(
                case="port", kind="wrong-port", evidence="x",
                repaired=True, tests_passed=True, fix_summary="env PORT"))
            reopened = LocalMemory(path)  # next wake on the same Sprite
            self.assertEqual(reopened.stats()["incidents"], 1)
            self.assertEqual(reopened.stats()["repaired"], 1)
            self.assertEqual(reopened.recall("wrong-port")[0]["fix_summary"],
                             "env PORT")
            self.assertIn("ts", reopened.items[0])

    def test_demo_records_into_persistent_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            incidents = demo(memory_file=path)
            self.assertEqual(len(incidents), 5)
            self.assertEqual(LocalMemory(path).stats()["incidents"], 5)
            # second run recalls the first run's repairs
            again = demo(memory_file=path)
            self.assertTrue(all(i.recalled for i in again))


class TestBoxWiring(unittest.TestCase):
    def test_archive_bundle_calls_connector_archiver(self):
        seen = {}
        def fake(markdown, name):
            seen["name"] = name
            return {"entries": [{"id": "1"}]}
        result = archive_bundle("# bundle", archiver=fake)
        self.assertEqual(seen["name"], "spritemedic-incident-bundle.md")
        self.assertEqual(result["entries"][0]["id"], "1")

    def test_archive_skips_honestly_without_gateway(self):
        self.assertIsNone(archive_bundle("# bundle",
                                         archiver=lambda m, name: None))


class TestSweaterAndHistory(unittest.TestCase):
    def test_sweater_is_tacky_and_labelled(self):
        self.assertIn("sweater", ugly_sweater())

    def test_history_command_runs(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("SPRITEMEDIC_HOME")
            os.environ["SPRITEMEDIC_HOME"] = tmp
            try:
                self.assertEqual(main(["history"]), 0)
            finally:
                if old is None:
                    os.environ.pop("SPRITEMEDIC_HOME", None)
                else:
                    os.environ["SPRITEMEDIC_HOME"] = old


if __name__ == "__main__":
    unittest.main()
