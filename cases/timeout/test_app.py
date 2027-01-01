import unittest
import app
class Fake:
    def get(self, url, timeout=None):
        assert timeout, "request without timeout can hang forever"
        return (url, timeout)
class T(unittest.TestCase):
    def test_fetch_has_timeout(self):
        self.assertEqual(app.fetch(Fake(), "https://example.com")[1], 10)
