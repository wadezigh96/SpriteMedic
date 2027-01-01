import json
import math
import os
import unittest
from unittest import mock

from spritemedic.pinecone_memory import (EMBED_DIM, PineconeNotConfigured,
                                         embed_text, recall_similar,
                                         remember_incident)


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PineconeMemoryTest(unittest.TestCase):
    def test_embedding_deterministic_normalized(self):
        a = embed_text("KeyError in pagination handler")
        b = embed_text("KeyError in pagination handler")
        self.assertEqual(a, b)
        self.assertEqual(len(a), EMBED_DIM)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in a)), 1.0)

    def test_embedding_lexical_similarity(self):
        def cos(x, y):
            return sum(p * q for p, q in zip(x, y))
        base = embed_text("timezone naive aware datetime comparison crash")
        near = embed_text("naive aware datetime timezone error")
        far = embed_text("sql injection login form")
        self.assertGreater(cos(base, near), cos(base, far))

    def test_not_configured_honest(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(PineconeNotConfigured):
                recall_similar("anything")
            with self.assertRaises(PineconeNotConfigured):
                remember_incident("case", "text", True)

    def test_upsert_and_query_via_fake_gateway(self):
        seen = []

        def opener(req, timeout=None):
            seen.append((req.full_url, json.loads(req.data.decode()),
                         req.headers.get("Api-key")))
            if req.full_url.endswith("/vectors/upsert"):
                return FakeResp({"upsertedCount": 1})
            return FakeResp({"matches": [{
                "id": "timezone-abc", "score": 0.91,
                "metadata": {"case": "timezone", "repaired": True,
                             "summary": "naive aware crash"}}]})

        vid = remember_incident("timezone", "naive aware crash", True,
                                gateway="https://gw.example", opener=opener)
        self.assertTrue(vid.startswith("timezone-"))
        vec = seen[0][1]["vectors"][0]
        self.assertEqual(len(vec["values"]), EMBED_DIM)
        self.assertEqual(seen[0][2], "placeholder")  # key never in Sprite

        matches = recall_similar("timezone crash",
                                 gateway="https://gw.example",
                                 opener=opener)
        self.assertEqual(matches[0]["case"], "timezone")
        self.assertTrue(matches[0]["repaired"])
        self.assertEqual(seen[1][1]["topK"], 3)


if __name__ == "__main__":
    unittest.main()
