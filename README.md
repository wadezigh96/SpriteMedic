# SpriteMedic

A personal on-call agent that lives on a Fly Sprite: it watches your Fly app,
reproduces a crash inside its own Sprite, fixes it, runs the tests, and opens
a tested pull request — so a solo developer gets an on-call teammate without
opening a terminal.

Built during Fly.io Hack-mas (26 Dec 2026 – 1 Jan 2027).

## How it works
1. **Reproduce** — run the app's own tests in the Sprite; a failure is the incident.
2. **Diagnose** — classify the failure (wrong port, startup crash, memory growth, missing timeout, SQL injection).
3. **Recall** — check incident memory for a similar past crash and its proven fix
   (connector-backed on Fly; local store as fallback).
4. **Repair** — apply a small, reviewable source fix.
5. **Verify** — keep the repair only if the app's tests pass; otherwise restore
   the original and report honestly.
6. **Propose** — open a pull request with the incident report. A human merges;
   production is never changed automatically.

## Run the demo
```
python3 -m spritemedic demo
```
Treats all three crash cases in a temp folder and prints the incident
reports. This is the command to run inside a Fly Sprite.

## Run the tests
```
python3 -m unittest discover -s tests -v
```
No dependencies beyond the Python standard library.

## Status
Proven inside a real Fly Sprite on 30 Dec 2026: the demo reproduced,
repaired, and test-verified all five crashes (5/5) in the Sprite, and the
OpenRouter connector was called from inside it. Test suite: 8/8.
Connectors proven from inside the Sprite: OpenRouter (called 30 Dec 2026)
and Box — on 1 Jan 2027 SpriteMedic archived a real incident report
(`spritemedic-incident-report.txt`, the 3/3 demo output) to Box through
the Sprites Box connector gateway.
