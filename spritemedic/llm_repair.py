"""LLM repair loop: the part that faces bugs SpriteMedic has never seen.

Flow: reproduce (run the app's own tests) -> send source + test + failure
output to an LLM -> apply the candidate -> run tests again. A failed
candidate is rolled back to the checkpoint and retried (max 3) with the new
error. Only a candidate whose test run passes is kept, and it is kept as a
proposal artifact (patch.diff + PR_BODY.md) for a human to review.

Connector story (the Fly Sprites point): inside a Sprite, set
SPRITEMEDIC_OPENROUTER_GATEWAY to the Sprites connector gateway URL. The
gateway injects the real OpenRouter key; this code sends a placeholder
bearer and the key never enters the Sprite. OPENROUTER_API_KEY is a
local-development fallback only. With neither configured, the loop reports
itself unavailable honestly instead of pretending.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .medic import run_tests

MODEL = os.environ.get("SPRITEMEDIC_MODEL", "deepseek/deepseek-v4.1-flash")

PROMPT = """You are SpriteMedic, an on-call repair agent. A small Python app's
own tests fail. Fix app.py so the tests pass. Change only app.py, keep it
minimal and reviewable, do not weaken or game the tests.

--- app.py ---
{source}
--- test_app.py (do not modify) ---
{test}
--- failing test output (attempt {attempt}) ---
{output}
{prev}
Reply with ONLY the complete corrected app.py inside one ```python block."""


@dataclass
class Attempt:
    n: int
    passed: bool
    error_tail: str = ""


@dataclass
class LLMIncident:
    case: str
    repaired: bool = False
    attempts: list = field(default_factory=list)
    evidence: str = ""
    note: str = ""

    def to_dict(self):
        return {"case": self.case, "repaired": self.repaired,
                "attempts": [vars(a) for a in self.attempts],
                "evidence": self.evidence, "note": self.note}


def llm_available() -> bool:
    return bool(os.environ.get("SPRITEMEDIC_OPENROUTER_GATEWAY")
                or os.environ.get("OPENROUTER_API_KEY"))


def call_llm(prompt: str) -> str:
    """One chat completion via the Sprites gateway (preferred) or local key."""
    gateway = os.environ.get("SPRITEMEDIC_OPENROUTER_GATEWAY", "")
    if gateway:
        url = gateway.rstrip("/") + "/chat/completions"
        auth = "Bearer placeholder-injected-by-sprites-gateway"
    else:
        url = "https://openrouter.ai/api/v1/chat/completions"
        auth = "Bearer " + os.environ["OPENROUTER_API_KEY"]
    body = json.dumps({"model": MODEL, "temperature": 0.2,
                       "messages": [{"role": "user", "content": prompt}]
                       }).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": auth, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode())
    return data["choices"][0]["message"]["content"]


def extract_code(reply: str) -> str | None:
    m = re.search(r"```(?:python)?\n(.*?)```", reply, re.S)
    code = (m.group(1) if m else reply).strip()
    return code + "\n" if code else None


def treat_llm(case_dir: Path, max_attempts: int = 3, llm_call=None) -> LLMIncident:
    """Reproduce -> LLM patch -> verify, with checkpoint rollback + retry."""
    case_dir = Path(case_dir)
    app = case_dir / "app.py"
    original = app.read_text()
    test_src = (case_dir / "test_app.py").read_text()
    incident = LLMIncident(case=case_dir.name)

    ok, output = run_tests(case_dir)               # reproduce
    incident.evidence = output.strip().splitlines()[-1] if output.strip() else ""
    if ok:
        incident.repaired = True
        incident.note = "Tests already pass; nothing to repair."
        return incident
    if llm_call is None and not llm_available():
        incident.note = ("LLM unavailable: set SPRITEMEDIC_OPENROUTER_GATEWAY "
                         "(Sprites connector) or OPENROUTER_API_KEY (local). "
                         "Incident left for a human, unrepaired.")
        return incident
    llm_call = llm_call or call_llm

    prev = ""
    for n in range(1, max_attempts + 1):
        prompt = PROMPT.format(source=original, test=test_src, attempt=n,
                               output=output[-1500:], prev=prev)
        try:
            candidate = extract_code(llm_call(prompt))
        except Exception as exc:                    # connector/network failure
            incident.attempts.append(Attempt(n, False, f"LLM call failed: {exc}"))
            break
        if not candidate or candidate == original:
            incident.attempts.append(Attempt(n, False, "empty/no-op candidate"))
            prev = "\nYour previous reply was empty or unchanged. Send a real fix."
            continue
        app.write_text(candidate)                   # apply candidate
        ok, output = run_tests(case_dir)            # verify with app tests
        incident.attempts.append(Attempt(
            n, ok, "" if ok else output.strip().splitlines()[-1:][0] if output.strip() else ""))
        if ok:
            incident.repaired = True
            _write_proposal(case_dir, original, candidate, incident)
            incident.note = (f"Repaired on attempt {n}/{max_attempts}; "
                             "patch.diff + PR_BODY.md written for human review.")
            return incident
        app.write_text(original)                    # rollback checkpoint
        prev = ("\nYour previous candidate still failed:\n" + output[-1200:]
                + "\nIt was rolled back. Send a different complete app.py.")
    incident.note = (f"Not repaired after {len(incident.attempts)} attempt(s); "
                     "original restored, incident left for a human.")
    return incident


def _write_proposal(case_dir: Path, original: str, fixed: str,
                    incident: LLMIncident):
    diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True), fixed.splitlines(keepends=True),
        fromfile="a/app.py", tofile="b/app.py"))
    (case_dir / "patch.diff").write_text(diff)
    (case_dir / "PR_BODY.md").write_text(
        f"## SpriteMedic repair proposal: {incident.case}\n\n"
        f"- Reproduced failure: `{incident.evidence}`\n"
        f"- Attempts: {len(incident.attempts)} "
        f"({sum(a.passed for a in incident.attempts)} passed; failed "
        "attempts were rolled back)\n"
        "- Verified by the app's own test suite after the patch.\n"
        "- Passing tests is evidence, not proof of correctness. "
        "A human reviews and merges; production is never changed "
        "automatically.\n\n```diff\n" + diff + "```\n")
