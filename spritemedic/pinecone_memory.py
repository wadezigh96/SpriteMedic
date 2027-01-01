"""Incident memory in Pinecone through the Fly Sprites connector.

SpriteMedic already remembers incidents on the Sprite disk. Pinecone adds
the cross-Sprite version: every treated incident is upserted as a vector,
and before a new repair the medic recalls the most similar past incidents
("have I seen this crash before?").

Honest scope: embeddings are a deterministic local hashing embedding
(bag of word tokens hashed into a fixed-dimension, L2-normalized
vector). That is lexical similarity, not a semantic embedding model —
good enough to surface incidents sharing vocabulary (error names, file
names, symptoms), and it needs no extra API. The module says so wherever
results are shown.

Inside a Sprite the connector gateway injects the real Pinecone API key;
the app sends placeholder headers and never sees credentials. Set
SPRITEMEDIC_PINECONE_GATEWAY to the gateway base URL for your index
(data-plane host) from the connector detail page. The index dimension
must match EMBED_DIM. Without a gateway every call reports
not-configured honestly instead of pretending.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request

EMBED_DIM = 128
_TOKEN = re.compile(r"[a-z0-9_]+")


class PineconeNotConfigured(RuntimeError):
    pass


def embed_text(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic hashing embedding: lexical, not semantic."""
    vec = [0.0] * dim
    for tok in _TOKEN.findall(text.lower()):
        h = int(hashlib.sha256(tok.encode()).hexdigest()[:8], 16)
        vec[h % dim] += 1.0 if (h >> 8) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        return vec
    return [v / norm for v in vec]


def _gateway(gateway: str | None = None) -> str:
    gw = gateway or os.environ.get("SPRITEMEDIC_PINECONE_GATEWAY", "")
    if not gw:
        raise PineconeNotConfigured(
            "no SPRITEMEDIC_PINECONE_GATEWAY; inside a Sprite the "
            "Pinecone connector gateway injects the key")
    return gw.rstrip("/")


def _post(path: str, payload: dict, gateway: str | None = None,
          opener=None) -> dict:
    req = urllib.request.Request(
        _gateway(gateway) + path, method="POST",
        data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer placeholder",
                 "Api-Key": "placeholder",
                 "Content-Type": "application/json"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=30) as resp:
        body = resp.read()
    return json.loads(body.decode()) if body else {}


def incident_id(case: str, text: str) -> str:
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    return f"{case}-{digest}"


def remember_incident(case: str, text: str, repaired: bool,
                      gateway: str | None = None, opener=None) -> str:
    """Upsert one incident vector; returns its id."""
    vid = incident_id(case, text)
    _post("/vectors/upsert", {"vectors": [{
        "id": vid,
        "values": embed_text(text),
        "metadata": {"case": case, "repaired": repaired,
                     "summary": text[:500]},
    }]}, gateway, opener)
    return vid


def recall_similar(text: str, top_k: int = 3,
                   gateway: str | None = None, opener=None) -> list[dict]:
    """Query the most lexically similar past incidents."""
    data = _post("/query", {"vector": embed_text(text), "topK": top_k,
                            "includeMetadata": True}, gateway, opener)
    return [{"id": m.get("id"), "score": m.get("score"),
             "case": (m.get("metadata") or {}).get("case"),
             "repaired": (m.get("metadata") or {}).get("repaired"),
             "summary": (m.get("metadata") or {}).get("summary", "")}
            for m in data.get("matches", [])]
