import unittest, app
class T(unittest.TestCase):
    def test_boots(self): self.assertTrue(app.ready())
