"""SpriteMedic CLI.

  python3 -m spritemedic demo     five known crash classes, offline repairs
  python3 -m spritemedic holdout  three unseen bugs via the LLM repair loop
                                  (needs the OpenRouter connector gateway
                                  inside a Sprite, or OPENROUTER_API_KEY local)
  python3 -m spritemedic treat <case-dir>   LLM loop on your own case folder

Cases are copied to a temp folder first; originals are never touched.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .chart import er_chart
from .llm_repair import treat_llm
from .medic import LocalMemory, report_markdown, treat

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "cases"
HOLDOUT = ROOT / "cases_holdout"
ORDER = ["port", "startup", "memory", "timeout", "sqli"]
HOLDOUT_ORDER = ["pagination", "mutable_default", "timezone"]


def demo(cases_dir: Path = CASES) -> list:
    incidents = []
    with tempfile.TemporaryDirectory(prefix="spritemedic-") as tmp:
        memory = LocalMemory(Path(tmp) / "memory.json")
        for name in ORDER:
            dst = Path(tmp) / name
            shutil.copytree(cases_dir / name, dst)
            incidents.append(treat(dst, memory))
    return incidents


def holdout(cases_dir: Path = HOLDOUT, llm_call=None) -> list:
    incidents = []
    with tempfile.TemporaryDirectory(prefix="spritemedic-holdout-") as tmp:
        for name in HOLDOUT_ORDER:
            dst = Path(tmp) / name
            shutil.copytree(cases_dir / name, dst)
            incidents.append(treat_llm(dst, llm_call=llm_call))
    return incidents


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["demo"]:
        incidents = demo()
        for i in incidents:
            print(er_chart(i.case, i.evidence, i.kind, i.fix_summary,
                           i.repaired and i.tests_passed))
            print(report_markdown(i))
        repaired = sum(1 for i in incidents if i.repaired and i.tests_passed)
        print(f"SpriteMedic demo: {repaired}/{len(incidents)} known crashes "
              "reproduced, repaired, and verified by the app's own tests.")
        return 0 if repaired == len(incidents) else 1
    if argv == ["holdout"]:
        incidents = holdout()
        for i in incidents:
            print(er_chart(i.case, i.evidence,
                           "unseen bug (no hardcoded repair)",
                           i.note, i.repaired))
        repaired = sum(1 for i in incidents if i.repaired)
        print(f"SpriteMedic holdout: {repaired}/{len(incidents)} unseen bugs "
              "repaired by the LLM loop and verified by the app's own tests.")
        return 0 if repaired == len(incidents) else 1
    if len(argv) == 2 and argv[0] == "treat":
        incident = treat_llm(Path(argv[1]))
        print(er_chart(incident.case, incident.evidence, "unseen bug",
                       incident.note, incident.repaired))
        return 0 if incident.repaired else 1
    print("Usage: python3 -m spritemedic demo|holdout|treat <case-dir>")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
