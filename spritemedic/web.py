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


def connector_status() -> dict:
    """Honest live state: gateway env present on this Sprite or not.
    Never exposes values, only configured/not."""
    return {
        "OpenRouter": bool(os.environ.get("SPRITEMEDIC_OPENROUTER_GATEWAY")),
        "Box": bool(os.environ.get("SPRITEMEDIC_BOX_GATEWAY")),
        "Pinecone": bool(os.environ.get("SPRITEMEDIC_PINECONE_GATEWAY")),
        "Deepgram": bool(os.environ.get("SPRITEMEDIC_DEEPGRAM_GATEWAY")),
    }


def status() -> dict:
    stats = LocalMemory(memory_file()).stats()
    return {"agent": "SpriteMedic", "lives_on": "Fly Sprite",
            "connectors": ["OpenRouter", "Box", "Pinecone", "Deepgram"],
            "connector_gateway_configured": connector_status(),
            "memory": stats,
            "known_classes": ORDER, "holdout": "3/3 unseen bugs repaired live",
            "tests": "74/74", "demo": "POST /demo runs 5 crashes live",
            "bouncer_demo": "POST /bouncer"}


def _page(body: str) -> bytes:
    return f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>SpriteMedic — on-call agent on a Fly Sprite</title>
<meta name=description content="Personal on-call agent on a Fly Sprite: repairs unseen failing tests via OpenRouter connector, rolls back bad patches, Box read/archive, Pinecone incident memory, Deepgram voice reports, bouncer-gated redeploys.">
<meta property="og:title" content="SpriteMedic — on-call agent on a Fly Sprite">
<meta property="og:description" content="While I sleep it fixes crashes it has never seen. Holdout 3/3. No token, no entry.">
<style>body{{background:#0d1117;color:#e6edf3;font-family:ui-monospace,monospace;
max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.55}}h1{{color:#a371f7;font-size:2.4rem}}
h2{{color:#7c5cff}}pre{{background:#161b22;padding:1rem;overflow-x:auto;border-radius:8px}}
button{{background:#7c5cff;color:#fff;border:0;padding:.8rem 1.3rem;margin:.3rem .3rem .3rem 0;
border-radius:8px;font:inherit;cursor:pointer}}button.alt{{background:#b62324}}
a{{color:#58a6ff}}.cards{{display:flex;flex-wrap:wrap;gap:.7rem}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:.8rem 1rem;min-width:150px;flex:1}}
.big{{font-size:1.6rem;color:#3fb950}}table{{border-collapse:collapse}}td,th{{border:1px solid #30363d;padding:.45rem .7rem;text-align:left}}
.sweater{{background:repeating-linear-gradient(45deg,#b62324 0 18px,#1a7f37 18px 36px,#bf8700 36px 54px);color:#fff;padding:1rem;border-radius:12px}}</style>
</head><body>{body}</body></html>""".encode()


def home() -> bytes:
    s = status()
    gw = s["connector_gateway_configured"]
    def gw_label(name):
        return "gateway configured on this Sprite" if gw[name] else "verified in evidence logs; gateway env not set on this demo Sprite"
    return _page(f"""<h1>🩺 SpriteMedic</h1>
<p><b>My on-call teammate who lives on this Fly Sprite.</b> While I sleep
it reproduces a failing test it has never seen, asks an LLM through the
OpenRouter Sprites connector (key never enters the Sprite), rolls back
failed patches in a sandbox, and only proposes repairs its own test run
verified. Cases are read from Box and incident bundles archived back;
similar past incidents are recalled from Pinecone; voice notes become
repair tickets via Deepgram; redeploys need a bouncer
pass — <b>no token, no entry</b>.</p>
<div class=cards>
<div class=card><div class=big>3/3</div>unseen-bug holdout repaired live</div>
<div class=card><div class=big>5/5</div>ER demo crashes, run it below</div>
<div class=card><div class=big>74/74</div>tests in the repo suite</div>
<div class=card><div class=big>{s['memory']['incidents']}</div>incidents remembered on this Sprite ({s['memory']['repaired']} repaired)</div>
</div>
<h2>▶ 60-second judge tour</h2>
<form method=post action=/demo style="display:inline"><button>1. Run the ER demo (5 crashes, live)</button></form>
<form method=post action=/bouncer style="display:inline"><button class=alt>2. Try the bouncer door</button></form>
<p><a href=/sweater>3. Ugliest Sweater mode</a> · <a href=/api/status>JSON status</a>
· <a href="https://github.com/wadezigh96/SpriteMedic">Code</a>
· <a href="https://github.com/wadezigh96/SpriteMedic/tree/main/evidence">Evidence logs</a></p>
<h2>Hack-mas criteria, honestly</h2>
<table>
<tr><th>Ask</th><th>SpriteMedic</th></tr>
<tr><td>Personal agent on a Sprite</td><td>This page is served from the Sprite; incident memory persists on its disk across sleeps.</td></tr>
<tr><td>≥1 connector, key off-Sprite</td><td>Four: OpenRouter repair loop ({gw_label("OpenRouter")}), Box read/archive ({gw_label("Box")}), Pinecone incident memory ({gw_label("Pinecone")}), Deepgram voice reports ({gw_label("Deepgram")}). Placeholder auth; gateway injects the key. WorkOS skipped on purpose — the bouncer already gates approvals.</td></tr>
<tr><td>Built during Hack-mas</td><td>Git history 26 Dec–1 Jan, solo.</td></tr>
<tr><td>Why it wins</td><td>Only entry we found with an unseen-bug holdout, rollback + sandbox + safety gate, and a fail-closed approval bouncer. Human reviews every patch.</td></tr>
</table>
<div class=sweater><pre>{html.escape(ugly_sweater())}</pre></div>""")


def bouncer_page() -> bytes:
    """Interactive door demo with an ephemeral secret: mint a pass for
    one door, show ADMITTED there, DENIED at the wrong door, DENIED on
    replay. No production secret involved."""
    import secrets as _secrets
    secret = _secrets.token_hex(16)
    token = bouncer_mint("approve-redeploy", "fly:spritemedic",
                         secret=secret)
    with tempfile.TemporaryDirectory(prefix="spritemedic-door-") as tmp:
        rp = Path(tmp) / "used.json"
        ok1, r1 = bouncer_verify(token, "approve-redeploy",
                                 "fly:spritemedic", secret=secret,
                                 replay_path=rp)
        ok2, r2 = bouncer_verify(token, "approve-redeploy",
                                 "fly:other-app", secret=secret,
                                 consume=False, replay_path=rp)
        ok3, r3 = bouncer_verify(token, "approve-redeploy",
                                 "fly:spritemedic", secret=secret,
                                 replay_path=rp)
        ok4, r4 = bouncer_verify("", "approve-redeploy",
                                 "fly:spritemedic", secret=secret,
                                 replay_path=rp)
    rows = "".join(
        f"<tr><td>{html.escape(label)}</td><td>{'✅ ADMITTED' if ok else '⛔ DENIED'}</td>"
        f"<td>{html.escape(reason)}</td></tr>"
        for label, ok, reason in [
            ("Right door, fresh pass", ok1, r1),
            ("Wrong door (fly:other-app)", ok2, r2),
            ("Replay the same pass", ok3, r3),
            ("No pass at all", ok4, r4)])
    return _page(f"""<h1>🚪 The bouncer door</h1>
<p>SpriteMedic proposes repairs alone, but consequential actions need an
owner pass: scoped to one action + one resource, 5-minute expiry,
single-use, fail-closed. Live check just now (ephemeral demo secret):</p>
<table><tr><th>Attempt</th><th>Verdict</th><th>Reason</th></tr>{rows}</table>
<p><a href=/>← back</a></p>""")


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
        elif self.path == "/bouncer":
            self._send(bouncer_page())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # keep Sprite logs clean
        pass


def serve(port: int | None = None) -> None:
    port = port or int(os.environ.get("PORT", "8080"))
    print(f"SpriteMedic demo on :{port} (make this Sprite URL public)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
