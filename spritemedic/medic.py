"""SpriteMedic core: reproduce a crash, diagnose it, apply a tested repair.

Runs anywhere Python runs; on Fly it lives inside a Sprite. The connector
layer (incident memory / report archive) is injected, so the same core works
with a Sprites connector on Fly and a local store in tests. Repairs are only
kept when the app's own tests pass afterwards; otherwise the original source
is restored and the incident is reported as unrepaired. SpriteMedic proposes the repair as a patch artifact for a human to
review - it never merges or touches production itself.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Incident:
    case: str
    kind: str  # wrong-port | startup-crash | memory-growth | unknown
    evidence: str
    repaired: bool = False
    tests_passed: bool = False
    fix_summary: str = ""
    recalled: list = field(default_factory=list)

    def to_dict(self):
        return {
            "case": self.case, "kind": self.kind, "evidence": self.evidence,
            "repaired": self.repaired, "tests_passed": self.tests_passed,
            "fix_summary": self.fix_summary, "recalled_similar": self.recalled,
        }


# --- diagnosis: classify from the reproduction output + source -------------
def diagnose(output: str, source: str) -> str:
    if "PORT" in source and re.search(r"^\s*PORT\s*=\s*\d+", source, re.M):
        return "wrong-port"
    if "KeyError" in output and "environ" in source:
        return "startup-crash"
    if re.search(r"cache\s*=\s*\{\}", source) and "cache[" in source \
            and "maxsize" not in source and "lru_cache" not in source:
        return "memory-growth"
    if ".get(url)" in source and "timeout" not in source:
        return "missing-timeout"
    if "execute(f" in source and "SELECT" in source:
        return "sql-injection"
    return "unknown"


# --- repairs: small, reviewable source transforms --------------------------
def _fix_wrong_port(src: str) -> str:
    if "import os" not in src:
        src = "import os\n" + src
    return re.sub(r"^(\s*)PORT\s*=\s*\d+.*$",
                  r'\1PORT = int(os.environ.get("PORT", "8080"))',
                  src, count=1, flags=re.M)


def _fix_startup_crash(src: str) -> str:
    # Required-at-import env var -> read lazily with a clear, non-crashing
    # default so the app boots and reports config state instead of dying.
    return re.sub(r'os\.environ\[("[A-Z_]+")\]',
                  r'os.environ.get(\1, "")', src)


def _fix_memory_growth(src: str) -> str:
    # Bound the hand-rolled cache: evict oldest entry past MAX_CACHE.
    src = src.replace("cache = {}",
                      "MAX_CACHE = 128\ncache = {}", 1)
    return re.sub(r"^(\s*)(cache\[.+\]\s*=.*)$",
                  r"\1if len(cache) >= MAX_CACHE:\n"
                  r"\1    cache.pop(next(iter(cache)))\n\1\2",
                  src, count=1, flags=re.M)


def _fix_missing_timeout(src: str) -> str:
    return src.replace(".get(url)", ".get(url, timeout=10)", 1)


def _fix_sql_injection(src: str) -> str:
    return re.sub(r"execute\(f\"SELECT \* FROM users WHERE name = '\{(\w+)\}'\"\)",
                  r'execute("SELECT * FROM users WHERE name = ?", (\1,))', src)


REPAIRS = {
    "wrong-port": (_fix_wrong_port,
                   "Read PORT from the environment instead of hardcoding it"),
    "startup-crash": (_fix_startup_crash,
                      "Missing env var no longer crashes startup"),
    "memory-growth": (_fix_memory_growth,
                      "Bounded the unbounded cache (oldest entry evicted)"),
    "missing-timeout": (_fix_missing_timeout,
                        "Added a 10s timeout so requests cannot hang forever"),
    "sql-injection": (_fix_sql_injection,
                      "Parameterized the SQL query (no string interpolation)"),
}


_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")


def scrubbed_env() -> dict:
    """Test subprocess env with secrets removed: candidate code executes
    during verification and must not be able to read API keys from env."""
    return {k: v for k, v in os.environ.items()
            if not any(m in k.upper() for m in _SECRET_MARKERS)}


JS_TEST_GLOBS = ("*.test.js", "*.test.mjs", "test_*.js", "*_test.js",
                 "test_*.mjs")


def discover_test_cmds(case_dir: Path) -> list:
    """Default test commands by language present: Python unittest and/or
    Node's built-in test runner. Both run when both are present."""
    case_dir = Path(case_dir)
    cmds = []
    if list(case_dir.rglob("test_*.py")):
        cmds.append(["python3", "-m", "unittest", "discover",
                     "-p", "test_*.py", "-v"])
    js = sorted({p.relative_to(case_dir).as_posix()
                 for g in JS_TEST_GLOBS for p in case_dir.rglob(g)
                 if "node_modules" not in p.parts})
    if js:
        cmds.append(["node", "--test"] + js)
    return cmds or [["python3", "-m", "unittest", "discover",
                     "-p", "test_*.py", "-v"]]


def run_tests_detailed(case_dir: Path, test_cmd: str | None = None,
                       timeout: int = 120):
    """Sandboxed test run (see sandbox.py). Returns SandboxResult with
    the isolation mode actually used, stated honestly."""
    from .sandbox import run_sandboxed, SandboxResult
    cmds = [shlex.split(test_cmd)] if test_cmd \
        else discover_test_cmds(Path(case_dir))
    outputs, modes = [], []
    for cmd in cmds:
        # python3 (not sys.executable) so the sandbox /usr bind applies
        if cmd and Path(cmd[0]).name.startswith("python"):
            cmd = ["python3"] + cmd[1:]
        result = run_sandboxed(Path(case_dir), cmd, timeout=timeout)
        outputs.append(result.output)
        modes.append(result.mode)
        if not result.ok:
            return SandboxResult(False, "\n".join(outputs)[-2000:],
                                 "+".join(modes), result.returncode)
    return SandboxResult(True, "\n".join(outputs)[-2000:], "+".join(modes), 0)


def run_tests(case_dir: Path, test_cmd: str | None = None,
              timeout: int = 120) -> tuple[bool, str]:
    """Run the app's own tests, sandboxed: explicit command if given,
    else auto-discovered Python and/or JavaScript tests."""
    result = run_tests_detailed(case_dir, test_cmd, timeout)
    return result.ok, result.output


class LocalMemory:
    """Persistent incident memory on the Sprite disk: survives sleeps and
    restarts, recalled by failure class on the next wake."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.items = json.loads(self.path.read_text()) \
            if self.path.exists() else []

    def recall(self, kind: str) -> list:
        return [i for i in self.items if i["kind"] == kind and i["repaired"]]

    def remember(self, incident):
        """Persist one incident on the Sprite disk, so it survives
        sleeps/restarts and is recalled on the next wake."""
        from datetime import datetime, timezone
        entry = incident.to_dict() if hasattr(incident, "to_dict") \
            else dict(incident)
        entry.setdefault("ts", datetime.now(timezone.utc).isoformat())
        # Dedupe: re-running the same demo case is the same incident
        # seen again, not a new one — count sightings, don't inflate.
        key = (entry.get("case"), entry.get("kind"),
               entry.get("fix_summary"), bool(entry.get("repaired")))
        for old in self.items:
            if (old.get("case"), old.get("kind"), old.get("fix_summary"),
                    bool(old.get("repaired"))) == key:
                old["seen"] = old.get("seen", 1) + 1
                old["ts"] = entry["ts"]
                self.path.write_text(json.dumps(self.items, indent=2))
                return old
        entry["seen"] = 1
        self.items.append(entry)
        self.path.write_text(json.dumps(self.items, indent=2))
        return entry

    def _unique(self) -> list:
        seen, out = set(), []
        for i in self.items:
            key = (i.get("case"), i.get("kind"), i.get("fix_summary"),
                   bool(i.get("repaired")))
            if key not in seen:
                seen.add(key)
                out.append(i)
        return out

    def stats(self) -> dict:
        unique = self._unique()
        repaired = sum(1 for i in unique if i.get("repaired"))
        return {"incidents": len(unique), "repaired": repaired,
                "sightings": len(self.items),
                "kinds": sorted({i.get("kind", "?") for i in unique})}


def treat(case_dir: Path, memory: LocalMemory | None = None) -> Incident:
    """Reproduce -> diagnose -> repair -> verify. Restores on failure."""
    case_dir = Path(case_dir)
    app = case_dir / "app.py"
    original = app.read_text()

    ok, output = run_tests(case_dir)          # 1. reproduce
    kind = diagnose(output, original)          # 2. diagnose
    incident = Incident(case=case_dir.name, kind=kind,
                        evidence=output.strip().splitlines()[-1]
                        if output.strip() else "no output")
    if memory:
        incident.recalled = list(dict.fromkeys(
            i["fix_summary"] for i in memory.recall(kind)))[:3]
    if ok:
        incident.fix_summary = "Tests already pass; nothing to repair."
        return incident
    if kind not in REPAIRS:
        incident.fix_summary = "Unknown failure class; left for a human."
        return incident

    repair, summary = REPAIRS[kind]            # 3. repair
    app.write_text(repair(original))
    ok, _ = run_tests(case_dir)                # 4. verify with app tests
    if ok:
        incident.repaired = incident.tests_passed = True
        incident.fix_summary = summary
    else:
        app.write_text(original)               # never keep a broken repair
        incident.fix_summary = "Repair did not pass tests; original restored."
    if memory:
        memory.remember(incident)
    return incident


def report_markdown(incident: Incident) -> str:
    """Incident report, ready to archive (e.g. via a Box connector)."""
    lines = [f"# SpriteMedic incident: {incident.case}", "",
             f"- Failure class: `{incident.kind}`",
             f"- Evidence: `{incident.evidence}`",
             f"- Repaired: {'yes' if incident.repaired else 'no'}",
             f"- App tests after repair: "
             f"{'pass' if incident.tests_passed else 'not passing'}",
             f"- Fix: {incident.fix_summary}"]
    if incident.recalled:
        lines += ["", "Similar past incidents recalled:",
                  *[f"- {r}" for r in incident.recalled]]
    lines += ["", "SpriteMedic proposes this repair as a tested patch; "
              "a human reviews and merges. Production is never changed "
              "automatically."]
    return "\n".join(lines) + "\n"
