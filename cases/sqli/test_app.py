import unittest
import app
class Fake:
    def execute(self, query, params=()):
        assert "?" in query and params, "query must be parameterized"
        return (query, params)
class T(unittest.TestCase):
    def test_parameterized(self):
        q, p = app.find_user(Fake(), "x' OR '1'='1")
        self.assertEqual(p, ("x' OR '1'='1",))
