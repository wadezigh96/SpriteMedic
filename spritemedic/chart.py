"""ER-chart terminal output: memorable, still informative."""
from __future__ import annotations

PULSE_OK = "____/\\____/\\____/\\____  stable"
PULSE_BAD = "____/\\/\\__/\\/\\____/\\__  arrhythmic"


def er_chart(case: str, evidence: str, diagnosis: str, treatment: str,
             discharged: bool) -> str:
    pulse = PULSE_OK if discharged else PULSE_BAD
    status = "DISCHARGED - tests green, proposal ready for human review" \
        if discharged else "ADMITTED - not repaired, human paged"
    return "\n".join([
        "+--------------------------------------------------------------+",
        f"| SpriteMedic ER chart: {case:<38} |",
        f"| VITALS    {pulse:<50} |",
        f"| SYMPTOM   {evidence[:50]:<50} |",
        f"| DIAGNOSIS {diagnosis[:50]:<50} |",
        f"| TREATMENT {treatment[:50]:<50} |",
        f"| STATUS    {status[:50]:<50} |",
        "+--------------------------------------------------------------+",
    ])
