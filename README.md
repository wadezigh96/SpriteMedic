<p align="center"><img src="assets/logo.svg" width="120" alt="SpriteMedic logo"></p>

<h1 align="center">SpriteMedic</h1>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img alt="13 tests passing" src="https://img.shields.io/badge/tests-13%20passing-brightgreen">
  <img alt="stdlib only" src="https://img.shields.io/badge/dependencies-stdlib%20only-lightgrey">
  <img alt="Fly.io Hack-mas" src="https://img.shields.io/badge/Fly.io-Hack--mas-7c5cff">
</p>

**My on-call teammate who lives on a Fly Sprite.** While I sleep it
reproduces a failing test it has never seen, asks an LLM through the
OpenRouter connector (the key never enters the Sprite) for a patch, rolls
back failed attempts, and only proposes a repair its own test run verified —
with the incident chart archived to Box.

Built during Fly.io Hack-mas (26 Dec 2026 – 1 Jan 2027), solo.

## Why a Sprite + connectors
The agent runs inside its own Fly Sprite, so reproduction happens in an
isolated environment, not on my laptop or production. Connector gateways
inject credentials: this code sends a placeholder bearer and never sees the
real OpenRouter or Box keys. That is the security story — an autonomous
repair agent that holds no secrets.

## Architecture

<p align="center"><img src="assets/architecture.svg" width="900" alt="SpriteMedic architecture diagram"></p>

```mermaid
flowchart LR
    A[Failing tests] --> B[Fly Sprite: reproduce + checkpoint]
    B --> C{Known crash class?}
    C -- yes --> D[Offline deterministic repair]
    C -- no --> E[OpenRouter connector<br/>key never enters Sprite]
    E --> F[Candidate patch]
    F --> G{App tests pass?}
    G -- no, attempts left --> H[Rollback + retry with new error]
    H --> E
    G -- yes --> I[patch.diff + PR_BODY.md]
    D --> I
    I --> J[Human review]
    I --> K[ER chart archived to Box]
```

## How it works
1. **Reproduce** — run the app's own tests; a failure is the incident.
2. **Known classes, offline** — five crash classes (wrong port, startup
   crash, memory growth, missing timeout, SQL injection) have small,
   reviewable deterministic repairs. No LLM, no network.
3. **Unseen bugs, LLM loop** — anything else goes to the LLM repair loop:
   source + tests + failure output go through the OpenRouter connector, the
   candidate patch is applied, tests run again. A failed candidate is
   **rolled back to the checkpoint** and retried (max 3) with the new error.
4. **Verify** — a repair is kept only if the app's own tests pass.
   Otherwise the original is restored and the incident is reported honestly.
5. **Propose, never merge** — output is `patch.diff` + `PR_BODY.md` for a
   human to review and open as a PR. Production is never changed
   automatically, and SpriteMedic does not claim to open PRs itself.
6. **Archive** — the incident report can be archived to Box through the
   Sprites Box connector (`spritemedic/box_archive.py`).

Terminal output is an ER chart (vitals / symptom / diagnosis / treatment /
discharge) — memorable, and every line is real incident data.

## Run it
```
python3 -m spritemedic demo     # 5 known crashes, offline repairs
python3 -m spritemedic holdout  # 3 unseen bugs via the LLM loop
python3 -m spritemedic treat <case-dir>   # your own app.py + test_app.py
python3 -m unittest discover -s tests -v  # 13 tests, stdlib only
```
For `holdout`/`treat`, set `SPRITEMEDIC_OPENROUTER_GATEWAY` to the Sprites
connector gateway URL inside a Sprite (preferred; key stays off-Sprite), or
`OPENROUTER_API_KEY` for local development only. With neither set, the loop
says so and leaves the incident for a human — it never fakes a repair.

## Measured results (evidence/ in this repo)
- **Known classes:** demo 5/5 reproduced, repaired, test-verified
  (`evidence/demo-2027-01-01.txt`), including inside a real Fly Sprite on
  30 Dec 2026.
- **Unseen holdout:** 3/3 bugs with *no* hardcoded repair (off-by-one
  pagination, mutable default argument, naive/aware timezone) repaired by
  the LLM loop on attempt 1 and verified by the apps' own tests, live run
  1 Jan 2027 (`evidence/holdout-live-2027-01-01.txt`). The deterministic
  repairs provably cannot fix these — that is a test in the suite.
- **Connectors from inside the Sprite:** OpenRouter called 30 Dec 2026;
  Box archived a real incident report
  (`spritemedic-incident-report.txt`, the then-3/3 demo output) on
  1 Jan 2027 through the Sprites Box connector gateway.
- Test suite: 13/13. No dependencies beyond the Python standard library.

## Honest limits
- Scope today: small, reproducible, test-covered Python bugs. Passing tests
  is evidence, not proof of correctness — a human reviews every patch.
- It does not watch a live Fly app or redeploy anything; it treats a case
  folder (app + tests) you give it, inside the Sprite.
- LLM patches can be wrong; that is why rollback, retry limits, and
  human review exist.
