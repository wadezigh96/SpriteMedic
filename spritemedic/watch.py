"""Live watch: poll a running app, treat on failure, gated redeploy.

Two health sources:
- HTTP: GET a health URL; 2xx/3xx is healthy, anything else (or a
  connection error) is an incident.
- Fly Machines API: list the app's machines and check their states
  (started = healthy). Auth via FLY_API_TOKEN, or a Sprites connector
  gateway (SPRITEMEDIC_FLY_GATEWAY) with a placeholder bearer so the
  real token never enters the Sprite — same pattern as OpenRouter.

On an unhealthy check with a case folder configured, watch runs the
repair loop and produces the usual patch proposal. Redeploy (restarting
the app's Fly machines) is triple-gated and dry-run by default: it only
executes with execute_redeploy=True AND SPRITEMEDIC_ALLOW_REDEPLOY=1
AND a valid single-use bouncer capability pass (approve-redeploy on
fly:<app>, see spritemedic/bouncer.py), and only after a test-verified
repair. No token, no entry; SpriteMedic never redeploys on its own.

Honest status: the HTTP watch is verified against a local server in the
test suite. The Fly API paths are implemented against the documented
Machines API but were not live-verified in the build environment (no
Fly token there) — dry-run prints the exact request that would be sent.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from .bouncer import verify as bouncer_verify
from .llm_repair import treat_llm

FLY_API = "https://api.machines.dev/v1"


def check_url(url: str, timeout: int = 10) -> tuple[bool, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "SpriteMedic"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # DNS, refused, timeout...
        return False, f"{type(exc).__name__}: {exc}"


def _fly_request(method: str, path: str) -> tuple[str, dict]:
    gateway = os.environ.get("SPRITEMEDIC_FLY_GATEWAY", "")
    if gateway:
        return (gateway.rstrip("/") + path,
                {"Authorization": "Bearer placeholder-injected-by-sprites-gateway"})
    token = os.environ.get("FLY_API_TOKEN", "")
    return FLY_API + path, {"Authorization": f"Bearer {token}"}


def fly_machines(app: str, timeout: int = 15) -> list:
    url, headers = _fly_request("GET", f"/apps/{app}/machines")
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def check_fly_app(app: str) -> tuple[bool, str]:
    try:
        machines = fly_machines(app)
    except Exception as exc:
        return False, f"Fly API error: {type(exc).__name__}: {exc}"
    if not machines:
        return False, "no machines"
    states = [m.get("state", "?") for m in machines]
    healthy = all(s == "started" for s in states)
    return healthy, "machine states: " + ", ".join(states)


def fly_restart(app: str, machine_id: str, dry_run: bool = True) -> str:
    """Restart one machine. Dry-run (default) sends nothing and returns
    the exact request that would be made."""
    path = f"/apps/{app}/machines/{machine_id}/restart"
    url, _ = _fly_request("POST", path)
    if dry_run:
        return f"DRY-RUN POST {url} (nothing sent)"
    _, headers = _fly_request("POST", path)
    req = urllib.request.Request(url, data=b"", method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return f"POST {url} -> HTTP {resp.status}"


def watch_once(url: str | None = None, fly_app: str | None = None,
               case_dir: Path | None = None, redeploy: bool = False,
               execute_redeploy: bool = False, llm_call=None,
               target: str = "app.py", test_cmd: str | None = None,
               approval_token: str | None = None) -> dict:
    """One health check; on failure, treat the case folder if given."""
    checks = []
    if url:
        checks.append(("http",) + check_url(url))
    if fly_app:
        checks.append(("fly",) + check_fly_app(fly_app))
    healthy = bool(checks) and all(ok for _, ok, _ in checks)
    report = {"healthy": healthy,
              "checks": [{"source": s, "ok": ok, "detail": d}
                         for s, ok, d in checks],
              "incident": None, "redeploy": None}
    if healthy or not case_dir:
        return report

    incident = treat_llm(Path(case_dir), llm_call=llm_call,
                         target=target, test_cmd=test_cmd)
    report["incident"] = incident.to_dict()
    if redeploy and incident.repaired and fly_app:
        # Peek without consuming: a dry-run must not burn the pass.
        admitted, why = bouncer_verify(approval_token or "",
                                       "approve-redeploy",
                                       f"fly:{fly_app}", consume=False)
        if execute_redeploy and os.environ.get("SPRITEMEDIC_ALLOW_REDEPLOY") == "1" and admitted:
            admitted, why = bouncer_verify(approval_token or "",
                                           "approve-redeploy",
                                           f"fly:{fly_app}")  # consume
            if not admitted:
                report["redeploy"] = [f"redeploy NOT executed: {why}"]
                return report
            machines = fly_machines(fly_app)
            report["redeploy"] = [fly_restart(fly_app, m["id"], dry_run=False)
                                  for m in machines]
        else:
            # Dry-run needs machine ids; without API access, show the shape.
            try:
                ids = [m["id"] for m in fly_machines(fly_app)]
            except Exception:
                ids = ["<machine-id>"]
            report["redeploy"] = [fly_restart(fly_app, i, dry_run=True)
                                  for i in ids] + [
                "redeploy NOT executed: needs --execute-redeploy AND "
                "SPRITEMEDIC_ALLOW_REDEPLOY=1 AND a bouncer pass "
                f"(approve-redeploy on fly:{fly_app}); bouncer said: {why}"]
    return report


def watch(url=None, fly_app=None, case_dir=None, interval: int = 60,
          checks: int = 1, **kw) -> list:
    reports = []
    for i in range(checks):
        reports.append(watch_once(url=url, fly_app=fly_app,
                                  case_dir=case_dir, **kw))
        if i + 1 < checks:
            time.sleep(interval)
    return reports
