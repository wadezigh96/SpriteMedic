"""One-command SpriteMedic demo: `python3 -m spritemedic demo`.

Copies the three crash cases to a temp folder (originals untouched), treats
each one, and prints the incident reports. This is the exact command to run
inside a Fly Sprite for the Hack-mas demo recording.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .medic import LocalMemory, report_markdown, treat

CASES = Path(__file__).resolve().parent.parent / "cases"
ORDER = ["port", "startup", "memory", "timeout", "sqli"]


def demo(cases_dir: Path = CASES) -> list:
    incidents = []
    with tempfile.TemporaryDirectory(prefix="spritemedic-") as tmp:
        memory = LocalMemory(Path(tmp) / "memory.json")
        for name in ORDER:
            dst = Path(tmp) / name
            shutil.copytree(cases_dir / name, dst)
            incidents.append(treat(dst, memory))
    return incidents


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv != ["demo"]:
        print("Usage: python3 -m spritemedic demo")
        return 2
    incidents = demo()
    for incident in incidents:
        print(report_markdown(incident))
    repaired = sum(1 for i in incidents if i.repaired and i.tests_passed)
    print(f"SpriteMedic demo: {repaired}/{len(incidents)} crashes "
          "reproduced, repaired, and verified by the app's own tests.")
    return 0 if repaired == len(incidents) else 1


if __name__ == "__main__":
    raise SystemExit(main())
