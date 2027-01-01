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


def run_tests(case_dir: Path, test_cmd: str | None = None,
              timeout: int = 120) -> tuple[bool, str]:
    """Run the app's own tests: an explicit command if given, else
    unittest discovery over every test_*.py in the case folder."""
    cmd = shlex.split(test_cmd) if test_cmd else [
        sys.executable, "-m", "unittest", "discover", "-p", "test_*.py", "-v"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, cwd=case_dir,
                              env=scrubbed_env())
    except subprocess.TimeoutExpired:
        return False, f"test run timed out after {timeout}s"
    return proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]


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
        self.items.append(entry)
        self.path.write_text(json.dumps(self.items, indent=2))
        return entry

    def stats(self) -> dict:
        repaired = sum(1 for i in self.items if i.get("repaired"))
        return {"incidents": len(self.items), "repaired": repaired,
                "kinds": sorted({i.get("kind", "?") for i in self.items})}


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
