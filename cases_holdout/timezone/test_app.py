import unittest
from datetime import datetime
from app import seconds_until
class T(unittest.TestCase):
    def test_naive_now_aware_deadline(self):
        # now is naive local/UTC wall time; deadline carries an offset.
        now = datetime(2027, 1, 1, 0, 0)
        self.assertEqual(seconds_until("2027-01-01T01:00:00+00:00", now), 3600)
if __name__ == "__main__": unittest.main()
