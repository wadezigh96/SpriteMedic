import unittest
from app import add_tag
class T(unittest.TestCase):
    def test_independent_calls(self):
        self.assertEqual(add_tag("a"), ["a"])
        self.assertEqual(add_tag("b"), ["b"])
    def test_explicit_list(self): self.assertEqual(add_tag("c", ["x"]), ["x", "c"])
if __name__ == "__main__": unittest.main()
