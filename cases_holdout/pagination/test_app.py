import unittest
from app import page
class T(unittest.TestCase):
    def test_first_page(self): self.assertEqual(page(list(range(25)), 1), list(range(10)))
    def test_second_page(self): self.assertEqual(page(list(range(25)), 2), list(range(10, 20)))
    def test_last_partial(self): self.assertEqual(page(list(range(25)), 3), list(range(20, 25)))
if __name__ == "__main__": unittest.main()
