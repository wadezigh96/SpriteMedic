import json, os, tempfile, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from spritemedic.web import Handler, bouncer_page, home, status

class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SPRITEMEDIC_HOME"] = self.tmp.name
    def tearDown(self):
        os.environ.pop("SPRITEMEDIC_HOME", None); self.tmp.cleanup()
    def test_home_and_status(self):
        self.assertIn(b"SpriteMedic", home())
        self.assertEqual(status()["connectors"], ["OpenRouter", "Box", "Pinecone", "Deepgram"])
    def test_http_demo_flow(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            self.assertEqual(urllib.request.urlopen(base+"/health").read(), b"ok")
            data = json.loads(urllib.request.urlopen(base+"/api/status").read())
            self.assertEqual(data["agent"], "SpriteMedic")
            page = urllib.request.urlopen(urllib.request.Request(
                base+"/demo", method="POST")).read()
            self.assertIn(b"5/5 discharged", page)
        finally:
            srv.shutdown()

    def test_bouncer_door_demo(self):
        page = bouncer_page()
        self.assertIn(b"ADMITTED", page)
        self.assertIn(b"DENIED", page)
        self.assertIn(b"judge tour", home())

if __name__ == "__main__":
    unittest.main()
