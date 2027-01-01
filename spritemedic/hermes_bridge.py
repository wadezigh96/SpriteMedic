"""Hermes bridge: optional second-opinion planner via Hermes Agent.

Hermes Agent (NousResearch) is a personal-agent framework with a one-shot
CLI: `hermes -z '<prompt>' --provider openrouter -m <model>`. When the
`hermes` binary is installed alongside SpriteMedic (e.g. in the same
Sprite), SpriteMedic consults it before the first patch attempt: Hermes
reads the failing test output and returns a structured diagnosis +
repair strategy, which is injected into the patch model's prompt as a
second opinion. Hermes never writes code here and never bypasses the
safety gate or the test verification — it only advises.

Honest fallback: if the binary is missing, times out, exits non-zero, or
returns unparseable output, the consult reports itself unavailable with
the reason and the repair loop proceeds exactly as before. Nothing is
faked: a plan is only used when Hermes actually produced it.

Env:
  HERMES_BIN            path to the hermes binary (default: PATH lookup)
  SPRITEMEDIC_HERMES_MODEL   model for the consult
                        (default deepseek/deepseek-v4.1-flash)
  SPRITEMEDIC_HERMES_TIMEOUT seconds (default 180)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass

CONSULT_PROMPT = """You are Hermes, consulted as a second-opinion planner
by SpriteMedic, an on-call repair agent. A Python app's own tests fail.
Do NOT write code. Reply with ONLY one JSON object:
{{"diagnosis": "<root cause in one sentence>",
  "strategy": "<minimal repair strategy in 1-3 sentences>",
  "risk": "<what a careless fix would break>"}}
--- {target} ---
{source}
--- failing test output ---
{output}"""


@dataclass
class HermesPlan:
    available: bool
    diagnosis: str = ""
    strategy: str = ""
    risk: str = ""
    reason: str = ""          # why unavailable, when available is False

    def prompt_block(self) -> str:
        if not self.available:
            return ""
        return ("\nSecond opinion (Hermes Agent planner consult):\n"
                f"- Diagnosis: {self.diagnosis}\n"
                f"- Strategy: {self.strategy}\n"
                f"- Risk to avoid: {self.risk}\n"
                "Use it if it fits the evidence; the tests decide.\n")


def hermes_binary() -> str | None:
    return os.environ.get("HERMES_BIN") or shutil.which("hermes")


def hermes_status() -> dict:
    binary = hermes_binary()
    return {"installed": bool(binary), "binary": binary or "",
            "model": os.environ.get("SPRITEMEDIC_HERMES_MODEL",
                                    "deepseek/deepseek-v4.1-flash")}


def _parse_plan(text: str) -> HermesPlan:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return HermesPlan(False, reason="Hermes reply contained no JSON object")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        return HermesPlan(False, reason=f"Hermes reply was not valid JSON: {exc}")
    diagnosis = str(data.get("diagnosis", "")).strip()
    strategy = str(data.get("strategy", "")).strip()
    if not diagnosis or not strategy:
        return HermesPlan(False,
                          reason="Hermes plan missing diagnosis/strategy")
    return HermesPlan(True, diagnosis=diagnosis, strategy=strategy,
                      risk=str(data.get("risk", "")).strip())


def consult_hermes(target: str, source: str, output: str,
                   runner=None) -> HermesPlan:
    """One Hermes one-shot consult. Never raises; unavailable is a result."""
    binary = hermes_binary()
    if not binary:
        return HermesPlan(
            False, reason="hermes binary not found (set HERMES_BIN or "
                          "install Hermes Agent alongside SpriteMedic)")
    prompt = CONSULT_PROMPT.format(target=target, source=source[:4000],
                                   output=output[-1500:])
    cmd = [binary, "-z", prompt, "--provider", "openrouter", "-m",
           hermes_status()["model"]]
    timeout = int(os.environ.get("SPRITEMEDIC_HERMES_TIMEOUT", "180"))
    try:
        if runner is not None:
            proc = runner(cmd, timeout)
        else:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout)
    except subprocess.TimeoutExpired:
        return HermesPlan(False, reason=f"Hermes consult timed out "
                                        f"after {timeout}s")
    except OSError as exc:
        return HermesPlan(False, reason=f"Hermes consult could not run: {exc}")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return HermesPlan(False, reason="Hermes exited "
                          f"{proc.returncode}: {tail[-1] if tail else ''}")
    return _parse_plan(proc.stdout or "")
