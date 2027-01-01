"""LLM repair loop: the part that faces bugs SpriteMedic has never seen.

Flow: reproduce (run the app's own tests) -> send source + tests + failure
output to an LLM -> safety-gate the candidate -> apply -> run tests again.
A failed candidate is rolled back to the checkpoint and retried (max 3)
with the new error. Only a candidate whose test run passes is kept, and it
is kept as a proposal artifact (patch.diff + PR_BODY.md) for a human.

Scope: Python AND JavaScript, single- or multi-file. Targets may be any
.py/.js/.mjs/.cjs files in the case folder (``targets=[...]`` / CLI
``--files a.py,b.js``); tests auto-discover test_*.py (unittest) and/or
*.test.js / test_*.js (node --test), or any explicit test command.
Sibling source files are read-only context. Only declared target files
are ever written (path traversal / undeclared files in an LLM reply are
rejected), test files are hash-checked before/after, and every test run
executes in the sandbox (sandbox.py) against a throwaway copy.

Connector story (the Fly Sprites point): inside a Sprite, set
SPRITEMEDIC_OPENROUTER_GATEWAY to the Sprites connector gateway URL. The
gateway injects the real OpenRouter key; this code sends a placeholder
bearer and the key never enters the Sprite. OPENROUTER_API_KEY is a
local-development fallback only. With neither configured, the loop reports
itself unavailable honestly instead of pretending.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .hermes_bridge import consult_hermes
from .medic import JS_TEST_GLOBS, run_tests_detailed
from .safety import check_candidate_for

MODEL = os.environ.get("SPRITEMEDIC_MODEL", "deepseek/deepseek-v4.1-flash")

PROMPT = """You are SpriteMedic, an on-call repair agent. An app's own
tests fail. Fix the target file(s) so the tests pass. Change only the
target file(s), keep it minimal and reviewable, do not weaken or game
the tests. No subprocess/child_process, sockets/network, eval/exec,
file writes, or deleting public functions/exports — a safety gate
rejects such candidates before they run, and tests execute sandboxed.
{context}
{targets_block}
--- tests (do not modify) ---
{test}
--- failing test output (attempt {attempt}) ---
{output}
{prev}
Reply with ONLY the complete corrected file(s), one block per target
file, exactly in this format:
```file:<path>
<complete corrected file>
```"""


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
    hermes: str = ""          # Hermes consult outcome, stated honestly

    def to_dict(self):
        return {"case": self.case, "repaired": self.repaired,
                "attempts": [vars(a) for a in self.attempts],
                "evidence": self.evidence, "note": self.note,
                "hermes": self.hermes}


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
    m = re.search(r"```(?:python|javascript|js)?\n(.*?)```", reply, re.S)
    code = (m.group(1) if m else reply).strip()
    return code + "\n" if code else None


def extract_files(reply: str, targets: list) -> dict | None:
    """Parse ```file:<path> blocks. Only declared targets are accepted;
    anything else (undeclared path, traversal) rejects the whole reply.
    A single-target reply may also be one plain code block (back-compat)."""
    blocks = re.findall(r"```file:([^\n`]+)\n(.*?)```", reply, re.S)
    if not blocks:
        if len(targets) == 1:
            code = extract_code(reply)
            return {targets[0]: code} if code else None
        return None
    files = {}
    for path, code in blocks:
        path = path.strip()
        if path not in targets or ".." in Path(path).parts:
            return None
        files[path] = code.strip() + "\n"
    return files or None


def _test_files(case_dir: Path) -> list:
    found = {p for p in case_dir.rglob("test_*.py")}
    for g in JS_TEST_GLOBS:
        found |= {p for p in case_dir.rglob(g)
                  if "node_modules" not in p.parts}
    return sorted(found)


def _test_hashes(case_dir: Path) -> dict:
    return {p.relative_to(case_dir).as_posix():
            hashlib.sha256(p.read_bytes()).hexdigest()
            for p in _test_files(case_dir)}


def _context(case_dir: Path, targets: list) -> str:
    """Sibling source files (not targets, not tests) as read-only context."""
    tests = {p.resolve() for p in _test_files(case_dir)}
    parts = []
    for p in sorted(case_dir.rglob("*")):
        if (p.suffix not in (".py", ".js", ".mjs", ".cjs")
                or p.relative_to(case_dir).as_posix() in targets
                or p.resolve() in tests
                or "node_modules" in p.parts or "__pycache__" in p.parts):
            continue
        parts.append(f"--- {p.relative_to(case_dir).as_posix()} "
                     "(read-only context) ---\n" + p.read_text()[:3000])
    return ("\n" + "\n".join(parts) + "\n") if parts else ""


def treat_llm(case_dir: Path, max_attempts: int = 3, llm_call=None,
              target: str = "app.py", targets: list | None = None,
              test_cmd: str | None = None,
              hermes: bool = False, hermes_consult=None) -> LLMIncident:
    """Reproduce -> LLM patch (1..n files, Python/JS) -> safety gate ->
    sandboxed verify, rollback + retry. Only declared targets written."""
    case_dir = Path(case_dir)
    targets = list(targets) if targets else [target]
    for t in targets:
        if ".." in Path(t).parts or Path(t).is_absolute():
            raise ValueError(f"unsafe target path: {t}")
    originals = {t: (case_dir / t).read_text() for t in targets}
    test_src = "\n".join(
        f"# {p.relative_to(case_dir).as_posix()}\n" + p.read_text()
        for p in _test_files(case_dir)) or "(no tests found)"
    hashes_before = _test_hashes(case_dir)
    incident = LLMIncident(case=case_dir.name)

    result = run_tests_detailed(case_dir, test_cmd)      # reproduce, sandboxed
    ok, output = result.ok, result.output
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

    hermes_block = ""
    if hermes:
        plan = (hermes_consult or consult_hermes)(
            targets[0], originals[targets[0]], output)
        if plan.available:
            hermes_block = plan.prompt_block()
            incident.hermes = (f"Hermes planner consulted: {plan.diagnosis} "
                               f"Strategy: {plan.strategy}")
        else:
            incident.hermes = (f"Hermes consult unavailable ({plan.reason}); "
                               "repair loop proceeded without it.")

    targets_block = "\n".join(
        f"--- target {t} ---\n{originals[t]}" for t in targets)
    prev = ""
    for n in range(1, max_attempts + 1):
        prompt = PROMPT.format(context=_context(case_dir, targets),
                               targets_block=targets_block,
                               test=test_src, attempt=n,
                               output=output[-1500:],
                               prev=hermes_block + prev)
        try:
            files = extract_files(llm_call(prompt), targets)
        except Exception as exc:                    # connector/network failure
            incident.attempts.append(Attempt(n, False, f"LLM call failed: {exc}"))
            break
        if not files or all(files.get(t, originals[t]) == originals[t]
                            for t in targets):
            incident.attempts.append(Attempt(
                n, False, "empty/no-op/undeclared-file candidate"))
            prev = ("\nYour previous reply was empty, unchanged, or named "
                    "an undeclared file. Reply with ```file:<path> blocks "
                    "for target file(s) only: " + ", ".join(targets))
            continue
        violations = []
        for t, candidate in files.items():
            violations += [f"{t}: {v}" for v in
                           check_candidate_for(t, originals[t], candidate)]
        if violations:                              # safety gate, pre-run
            incident.attempts.append(Attempt(
                n, False, "safety gate rejected: " + "; ".join(violations)))
            prev = ("\nYour previous candidate was rejected by the safety "
                    "gate and never ran: " + "; ".join(violations)
                    + "\nSend different complete target file(s).")
            continue
        for t, candidate in files.items():          # apply candidate set
            (case_dir / t).write_text(candidate)
        result = run_tests_detailed(case_dir, test_cmd)   # sandboxed verify
        ok, output = result.ok, result.output
        incident.attempts.append(Attempt(
            n, ok, "" if ok else output.strip().splitlines()[-1]
            if output.strip() else ""))
        if ok and _test_hashes(case_dir) == hashes_before:
            incident.repaired = True
            _write_proposal(case_dir, originals, files, incident,
                            sandbox_mode=result.mode)
            incident.note = (
                f"Repaired on attempt {n}/{max_attempts} "
                f"({len(files)} file(s): {', '.join(sorted(files))}); "
                "patch.diff + PR_BODY.md written for human review. "
                f"Tests verified sandboxed ({result.mode}); "
                "test files hash-verified untouched.")
            return incident
        for t in targets:                           # rollback checkpoint
            (case_dir / t).write_text(originals[t])
        prev = ("\nYour previous candidate still failed:\n" + output[-1200:]
                + "\nIt was rolled back. Send different complete "
                  "target file(s).")
    incident.note = (f"Not repaired after {len(incident.attempts)} attempt(s); "
                     "originals restored, incident left for a human.")
    return incident


def _write_proposal(case_dir: Path, originals: dict, files: dict,
                    incident: LLMIncident, sandbox_mode: str = ""):
    diff = "".join(
        "".join(difflib.unified_diff(
            originals[t].splitlines(keepends=True),
            files[t].splitlines(keepends=True),
            fromfile=f"a/{t}", tofile=f"b/{t}"))
        for t in sorted(files))
    (case_dir / "patch.diff").write_text(diff)
    (case_dir / "PR_BODY.md").write_text(
        f"## SpriteMedic repair proposal: {incident.case}\n\n"
        f"- Reproduced failure: `{incident.evidence}`\n"
        f"- Files changed: {', '.join(sorted(files))}\n"
        f"- Attempts: {len(incident.attempts)} "
        f"({sum(a.passed for a in incident.attempts)} passed; failed or "
        "safety-rejected attempts were rolled back / never ran)\n"
        "- Candidate passed the static safety gate (no subprocess/"
        "child_process/network/eval/file-writes, public names/exports "
        "preserved, bounded diff).\n"
        f"- Verified by the app's own test suite in the sandbox "
        f"({sandbox_mode or 'mode unrecorded'}: throwaway copy, scrubbed "
        "env, rlimits; bubblewrap namespaces when available); test "
        "files hash-verified untouched.\n"
        + (f"- {incident.hermes}\n" if incident.hermes else "")
        + "- Passing tests is evidence, not proof of correctness. "
        "A human reviews and merges; production is never changed "
        "automatically.\n\n```diff\n" + diff + "```\n")
