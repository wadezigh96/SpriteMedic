import os, unittest
os.environ["PORT"]="9090"
import app
class T(unittest.TestCase):
    def test_uses_env_port(self): self.assertEqual(app.bind_port(), 9090)
