"""Bouncer: capability-token approval gate (no token, no entry).

SpriteMedic can propose repairs on its own, but the consequential
actions — running a repair under owner approval, restarting production
machines — sit behind a bouncer. The owner mints a short-lived,
single-use capability token scoped to exactly one action on exactly
one resource; SpriteMedic verifies it fail-closed before acting.

Token:  sm1.<base64url(payload-json)>.<base64url(HMAC-SHA256)>
Payload: {v, sub, scope[], resource, iat, exp, jti}
Secret:  SPRITEMEDIC_BOUNCER_SECRET (owner-held; minting needs it,
         verifying needs it — it is never embedded in a token).
TTL:     default 5 minutes, hard cap 60 minutes.
Replay:  each jti is consumed once, persisted on the Sprite disk
         (SPRITEMEDIC_HOME/bouncer-used.json) across sleeps.

Fail-closed means: no secret, malformed token, bad signature, expired,
wrong scope, wrong resource, or a replayed jti all DENY. There is no
"probably fine" path — that is the whole point of a bouncer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

PREFIX = "sm1"
MAX_TTL = 3600          # hard cap: one hour, no exceptions
DEFAULT_TTL = 300       # five minutes
SCOPES = ("approve-patch", "approve-redeploy")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def bouncer_secret() -> str:
    return os.environ.get("SPRITEMEDIC_BOUNCER_SECRET", "")


def _sign(secret: str, body: str) -> str:
    mac = hmac.new(secret.encode(), f"{PREFIX}.{body}".encode(),
                   hashlib.sha256)
    return _b64(mac.digest())


def mint(scope: str, resource: str, ttl: int = DEFAULT_TTL,
         secret: str | None = None, now: float | None = None,
         subject: str = "owner") -> str:
    """Mint a capability token. Owner-side: requires the secret."""
    secret = bouncer_secret() if secret is None else secret
    if not secret:
        raise ValueError("SPRITEMEDIC_BOUNCER_SECRET is not set; "
                         "the bouncer cannot mint passes without it")
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}; known: {', '.join(SCOPES)}")
    if not resource:
        raise ValueError("resource is required (a pass names its door)")
    ttl = max(1, min(int(ttl), MAX_TTL))
    now = time.time() if now is None else now
    payload = {"v": 1, "sub": subject, "scope": [scope],
               "resource": resource, "iat": int(now),
               "exp": int(now) + ttl, "jti": secrets.token_hex(8)}
    body = _b64(json.dumps(payload, separators=(",", ":"),
                           sort_keys=True).encode())
    return f"{PREFIX}.{body}.{_sign(secret, body)}"


def _replay_path() -> Path:
    home = os.environ.get("SPRITEMEDIC_HOME") or str(Path.home() / ".spritemedic")
    return Path(home) / "bouncer-used.json"


def _load_used(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _consume(jti: str, exp: int, path: Path, now: float) -> bool:
    """Record jti as used. False if it was already spent (replay)."""
    used = {k: v for k, v in _load_used(path).items()
            if isinstance(v, (int, float)) and v > now}   # prune expired
    if jti in used:
        return False
    used[jti] = exp
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(used))
    tmp.replace(path)                                      # atomic-ish
    return True


def verify(token: str, scope: str, resource: str,
           secret: str | None = None, now: float | None = None,
           consume: bool = True, replay_path: Path | None = None
           ) -> tuple[bool, str]:
    """Check a pass at the door. Returns (admitted, reason). Fail-closed."""
    secret = bouncer_secret() if secret is None else secret
    if not secret:
        return False, "DENIED: bouncer secret not configured (fail-closed)"
    if not token:
        return False, "DENIED: no capability token presented"
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        return False, "DENIED: malformed token"
    body, sig = parts[1], parts[2]
    if not hmac.compare_digest(sig, _sign(secret, body)):
        return False, "DENIED: bad signature"
    try:
        payload = json.loads(_unb64(body))
    except Exception:
        return False, "DENIED: unreadable payload"
    now = time.time() if now is None else now
    if payload.get("v") != 1:
        return False, "DENIED: unknown token version"
    if now > payload.get("exp", 0):
        return False, "DENIED: pass expired"
    if now < payload.get("iat", 0) - 60:
        return False, "DENIED: pass not yet valid"
    if scope not in payload.get("scope", []):
        return False, (f"DENIED: pass scope {payload.get('scope')} "
                       f"does not cover {scope}")
    if payload.get("resource") != resource:
        return False, (f"DENIED: pass is for {payload.get('resource')!r}, "
                       f"not {resource!r}")
    if consume and not _consume(payload.get("jti", ""), payload["exp"],
                                 replay_path or _replay_path(), now):
        return False, "DENIED: pass already used (replay)"
    return True, (f"ADMITTED: {scope} on {resource} "
                  f"(pass {payload.get('jti')}, expires in "
                  f"{int(payload['exp'] - now)}s)")
