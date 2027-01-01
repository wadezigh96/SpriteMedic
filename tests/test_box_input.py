import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from spritemedic import __main__ as cli
from spritemedic.box_input import (BoxNotConfigured, download_file,
                                   fetch_case, list_folder, search_files)

GW = "https://gateway.example/box/conn1"
ENTRIES = [
    {"id": "1", "name": "app.py", "type": "file", "size": 40},
    {"id": "2", "name": "test_app.py", "type": "file", "size": 60},
    {"id": "3", "name": "photo.png", "type": "file", "size": 999},
    {"id": "4", "name": "sub", "type": "folder"},
    {"id": "5", "name": "../../evil.py", "type": "file", "size": 10},
]
CONTENT = {"1": b"def f():\n    return 1\n",
           "2": b"import unittest\n",
           "5": b"x = 1\n"}


def fake_opener(req, timeout=30):
    url = req.full_url
    assert req.headers.get("Authorization") == "Bearer placeholder"
    if "/folders/" in url and "/items" in url:
        body = json.dumps({"entries": ENTRIES}).encode()
    elif "/search?" in url:
        body = json.dumps({"entries": ENTRIES[:1]}).encode()
    elif "/files/" in url and url.endswith("/content"):
        body = CONTENT[url.split("/files/")[1].split("/")[0]]
    else:
        raise AssertionError(url)
    return io.BytesIO(body)


class BoxInputTest(unittest.TestCase):
    def test_list_and_search(self):
        self.assertEqual(len(list_folder("0", GW, fake_opener)), 5)
        self.assertEqual(search_files("app", GW, fake_opener)[0]["name"],
                         "app.py")

    def test_download(self):
        self.assertIn(b"def f", download_file("1", GW, fake_opener))

    def test_fetch_case_filters_and_sanitizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "case"
            fetched = fetch_case("0", dest, GW, fake_opener)
            self.assertEqual(sorted(fetched),
                             ["app.py", "evil.py", "test_app.py"])
            self.assertTrue((dest / "evil.py").exists())  # no traversal
            self.assertFalse((Path(tmp) / "evil.py").exists())

    def test_not_configured_is_honest(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(BoxNotConfigured):
                list_folder("0", None, fake_opener)
            self.assertEqual(cli.main(["box-list"]), 1)

    def test_cli_box_list_via_gateway_env(self):
        with mock.patch.dict("os.environ",
                             {"SPRITEMEDIC_BOX_GATEWAY": GW}):
            with mock.patch("spritemedic.box_input.urllib.request.urlopen",
                            fake_opener):
                self.assertEqual(cli.main(["box-list"]), 0)
                self.assertEqual(cli.main(["box-search", "app"]), 0)


if __name__ == "__main__":
    unittest.main()
