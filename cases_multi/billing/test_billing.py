import unittest
from pricing import subtotal
class T(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal([10, 20]), 30)
