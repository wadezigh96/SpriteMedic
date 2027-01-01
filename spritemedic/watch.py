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

Verification status, stated honestly: HTTP watch and the Fly Machines
API client are verified against a local mock Machines API server in the
test suite (list machines, health states, restart POST path + auth
header, 401/404 handling). A live Fly call needs the owner's token or
Sprites gateway — `python3 -m spritemedic fly-status --fly-app APP`
performs the real read-only call when one is configured and says so
plainly when none is. No live Fly verification is claimed without it.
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


class FlyAPIError(RuntimeError):
    pass


class FlyClient:
    """Fly Machines API client. Base URL + auth resolve from the Sprites
    gateway (placeholder bearer, token off-Sprite) or FLY_API_TOKEN.
    ``base_url``/``opener`` are injectable so tests run the exact client
    code against a local mock Machines API server."""

    def __init__(self, base_url: str | None = None, token: str | None = None,
                 opener=None):
        gateway = os.environ.get("SPRITEMEDIC_FLY_GATEWAY", "")
        if base_url:
            self.base = base_url.rstrip("/")
            self.auth = "Bearer " + (token or "placeholder-injected-by-sprites-gateway")
            self.via = "explicit base_url"
        elif gateway:
            self.base = gateway.rstrip("/")
            self.auth = "Bearer placeholder-injected-by-sprites-gateway"
            self.via = "Sprites connector gateway (token off-Sprite)"
        else:
            self.base = FLY_API
            self.auth = "Bearer " + (token or os.environ.get("FLY_API_TOKEN", ""))
            self.via = "FLY_API_TOKEN"
        self._opener = opener or urllib.request.urlopen

    @property
    def configured(self) -> bool:
        return self.via != "FLY_API_TOKEN" or self.auth != "Bearer "

    def request(self, method: str, path: str, timeout: int = 15):
        req = urllib.request.Request(
            self.base + path, method=method,
            data=b"" if method == "POST" else None,
            headers={"Authorization": self.auth,
                     "Content-Type": "application/json"})
        try:
            with self._opener(req, timeout=timeout) as resp:
                body = resp.read().decode()
                return resp.status, json.loads(body) if body else None
        except urllib.error.HTTPError as exc:
            raise FlyAPIError(
                f"Fly API {method} {path} -> HTTP {exc.code}") from exc

    def machines(self, app: str) -> list:
        _, data = self.request("GET", f"/apps/{app}/machines")
        if not isinstance(data, list):
            raise FlyAPIError(f"Fly API machines for {app}: unexpected payload")
        return data

    def restart(self, app: str, machine_id: str) -> str:
        path = f"/apps/{app}/machines/{machine_id}/restart"
        status, _ = self.request("POST", path, timeout=30)
        return f"POST {self.base}{path} -> HTTP {status}"


def fly_status(app: str, client: FlyClient | None = None) -> dict:
    """Read-only live check. Without a token/gateway it reports
    not-configured instead of pretending; with one it makes the real
    Machines API call."""
    client = client or FlyClient()
    if not client.configured:
        return {"app": app, "configured": False, "healthy": None,
                "detail": "no FLY_API_TOKEN or SPRITEMEDIC_FLY_GATEWAY "
                          "configured; live Fly check not performed"}
    try:
        machines = client.machines(app)
    except Exception as exc:
        return {"app": app, "configured": True, "via": client.via,
                "healthy": False, "detail": f"{type(exc).__name__}: {exc}"}
    states = [m.get("state", "?") for m in machines]
    return {"app": app, "configured": True, "via": client.via,
            "healthy": bool(machines) and all(s == "started" for s in states),
            "machines": [{"id": m.get("id"), "state": m.get("state"),
                          "region": m.get("region")} for m in machines],
            "detail": "machine states: " + (", ".join(states) or "none")}


def _fly_request(method: str, path: str) -> tuple[str, dict]:
    client = FlyClient()
    return client.base + path, {"Authorization": client.auth}


def fly_machines(app: str, timeout: int = 15, client: FlyClient | None = None) -> list:
    return (client or FlyClient()).machines(app)


def check_fly_app(app: str, client: FlyClient | None = None) -> tuple[bool, str]:
    status = fly_status(app, client)
    return bool(status["healthy"]), status["detail"]


def fly_restart(app: str, machine_id: str, dry_run: bool = True,
                client: FlyClient | None = None) -> str:
    """Restart one machine. Dry-run (default) sends nothing and returns
    the exact request that would be made."""
    client = client or FlyClient()
    path = f"/apps/{app}/machines/{machine_id}/restart"
    if dry_run:
        return f"DRY-RUN POST {client.base}{path} (nothing sent)"
    return client.restart(app, machine_id)


def watch_once(url: str | None = None, fly_app: str | None = None,
               case_dir: Path | None = None, redeploy: bool = False,
               execute_redeploy: bool = False, llm_call=None,
               target: str = "app.py", targets: list | None = None,
               test_cmd: str | None = None,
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
                         target=target, targets=targets, test_cmd=test_cmd)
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
