import unittest, app
class T(unittest.TestCase):
    def test_bounded(self):
        for i in range(500): app.put(i,i)
        self.assertLessEqual(len(app.cache), 128)
