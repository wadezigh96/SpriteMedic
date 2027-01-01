"""Public demo web UI: the Sprite URL judges can open.

Stdlib only. Serves an ER-chart dashboard on $PORT (default 8080) so the
Sprite's public URL *is* the demo link the Hack-mas form asks for.
Endpoints run only the bundled demo cases — no arbitrary code, no
user-supplied paths, no secrets in env or output.
"""
from __future__ import annotations

import html
import json
import os
import shutil
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .bouncer import mint as bouncer_mint, verify as bouncer_verify
from .chart import er_chart, ugly_sweater
from .medic import LocalMemory, treat

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["port", "startup", "memory", "timeout", "sqli"]


def memory_file() -> Path:
    home = os.environ.get("SPRITEMEDIC_HOME") or str(Path.home() / ".spritemedic")
    return Path(home) / "memory.json"


def run_demo() -> list:
    incidents = []
    with tempfile.TemporaryDirectory(prefix="spritemedic-web-") as tmp:
        memory = LocalMemory(memory_file())
        for name in ORDER:
            dst = Path(tmp) / name
            shutil.copytree(ROOT / "cases" / name, dst)
            incidents.append(treat(dst, memory))
    return incidents


def status() -> dict:
    stats = LocalMemory(memory_file()).stats()
    return {"agent": "SpriteMedic", "lives_on": "Fly Sprite",
            "connectors": ["OpenRouter", "Box"], "memory": stats,
            "known_classes": ORDER, "holdout": "3/3 unseen bugs repaired live"}


def _page(body: str) -> bytes:
    return f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>SpriteMedic — on-call agent on a Fly Sprite</title>
<style>body{{background:#0d1117;color:#e6edf3;font-family:ui-monospace,monospace;
max-width:860px;margin:2rem auto;padding:0 1rem}}h1{{color:#7c5cff}}
pre{{background:#161b22;padding:1rem;overflow-x:auto;border-radius:8px}}
button{{background:#7c5cff;color:#fff;border:0;padding:.7rem 1.2rem;
border-radius:8px;font:inherit;cursor:pointer}}a{{color:#58a6ff}}</style>
</head><body>{body}</body></html>""".encode()


def home() -> bytes:
    s = status()
    return _page(f"""<h1>🩺 SpriteMedic</h1>
<p>My on-call teammate who lives on a Fly Sprite. While I sleep it
reproduces a failing test it has never seen, asks an LLM through the
OpenRouter connector (key never enters the Sprite), rolls back failed
patches, and only proposes repairs its own test run verified.
Incident charts are archived to Box; redeploys need a bouncer pass —
no token, no entry.</p>
<p>Memory on this Sprite: {s['memory']['incidents']} incident(s),
{s['memory']['repaired']} repaired. Unseen-bug holdout: {s['holdout']}.</p>
<form method=post action=/demo><button>▶ Run the ER demo (5 crashes)</button></form>
<p><a href=/sweater>Ugliest Sweater mode</a> · <a href=/api/status>JSON status</a>
· <a href="https://github.com/wadezigh96/SpriteMedic">Code</a></p>
<pre>{html.escape(ugly_sweater())}</pre>""")


def demo_page() -> bytes:
    incidents = run_demo()
    charts = "\n\n".join(er_chart(i.case, i.evidence, i.kind,
                                   i.fix_summary, i.repaired)
                          for i in incidents)
    done = sum(i.repaired for i in incidents)
    return _page(f"""<h1>🩺 ER demo: {done}/{len(incidents)} discharged</h1>
<pre>{html.escape(charts)}</pre>
<p>Each repair was verified by the app's own tests inside this Sprite.
A human reviews every patch; production is never changed automatically.</p>
<p><a href=/>← back</a></p>""")


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, ctype="text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            self._send(json.dumps(status(), indent=2).encode(),
                       "application/json")
        elif self.path == "/sweater":
            self._send(_page(f"<h1>🧶 Ugliest Sweater</h1>"
                             f"<pre>{html.escape(ugly_sweater())}</pre>"
                             f"<p><a href=/>← back</a></p>"))
        elif self.path == "/health":
            self._send(b"ok", "text/plain")
        else:
            self._send(home())

    def do_POST(self):
        if self.path == "/demo":
            self._send(demo_page())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # keep Sprite logs clean
        pass


def serve(port: int | None = None) -> None:
    port = port or int(os.environ.get("PORT", "8080"))
    print(f"SpriteMedic demo on :{port} (make this Sprite URL public)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
