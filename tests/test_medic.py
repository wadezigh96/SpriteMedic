import shutil, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from spritemedic.medic import treat, LocalMemory, report_markdown
CASES = Path(__file__).parents[1] / "cases"
class MedicTest(unittest.TestCase):
    def run_case(self, name, tmp):
        dst = Path(tmp) / name
        shutil.copytree(CASES / name, dst)
        return treat(dst, LocalMemory(Path(tmp) / "memory.json"))
    def check(self, name, kind):
        with tempfile.TemporaryDirectory() as tmp:
            inc = self.run_case(name, tmp)
            self.assertEqual(inc.kind, kind); self.assertTrue(inc.repaired); self.assertTrue(inc.tests_passed)
    def test_wrong_port(self): self.check("port", "wrong-port")
    def test_startup_crash(self): self.check("startup", "startup-crash")
    def test_memory_growth(self): self.check("memory", "memory-growth")
    def test_report_and_recall(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = self.run_case("port", tmp)
            self.assertIn("pull request", report_markdown(inc))
            shutil.rmtree(Path(tmp)/"port")
            inc2 = self.run_case("port", tmp)
            self.assertTrue(inc2.recalled)
if __name__ == "__main__": unittest.main()

class DemoTest(unittest.TestCase):
    def test_demo_repairs_all_three(self):
        from spritemedic.__main__ import demo
        incidents = demo()
        self.assertEqual([i.kind for i in incidents],
                         ["wrong-port", "startup-crash", "memory-growth"])
        self.assertTrue(all(i.repaired and i.tests_passed for i in incidents))
