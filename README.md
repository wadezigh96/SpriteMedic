<p align="center"><img src="assets/logo.svg" width="120" alt="SpriteMedic logo"></p>

<h1 align="center">SpriteMedic</h1>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img alt="74 tests passing" src="https://img.shields.io/badge/tests-74%20passing-brightgreen">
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
    W[Watch: HTTP health + Fly machines] --> A[Failing tests / unhealthy app]
    A --> B[Fly Sprite: reproduce + checkpoint]
    B --> C{Known crash class?}
    C -- yes --> D[Offline deterministic repair]
    C -- no --> E[OpenRouter connector<br/>key never enters Sprite]
    E --> F[Candidate patch]
    F --> S{Safety gate + sandbox}
    S -- rejected, never runs --> H
    S -- pass --> G{App tests pass?}
    G -- no, attempts left --> H[Rollback + retry with new error]
    H --> E
    G -- yes --> I[patch.diff + PR_BODY.md]
    D --> I
    I --> J{Bouncer pass?<br/>scoped, expiring, single-use}
    J -- no token, no entry --> X[DENIED, fail-closed]
    J -- ADMITTED --> Y[Human-approved action]
    I --> K[ER chart archived to Box]
    BOX[Box connector: read case] --> A
    P[Pinecone connector: recall similar incidents] --> E
    I --> P
    V[Deepgram connector: voice note] --> A
    I --> V2[Deepgram TTS discharge summary]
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
5. **Safety gate + sandbox before/during anything runs** — every LLM
   candidate is inspected first (`spritemedic/safety.py`): Python via
   AST (no subprocess/socket/ctypes, no `eval`/`exec`/`os.system`, no
   file writes, public names preserved), JavaScript via a denylist gate
   (no `child_process`/`fs`/`net` requires, no `eval`/`Function`,
   no `process.env`, public exports preserved). A rejected candidate is
   never written or executed. Test runs then execute **sandboxed**
   (`spritemedic/sandbox.py`) against a throwaway copy of the case:
   bubblewrap namespaces when available (read-only `/usr`, no `/home`
   bound at all, no network, only the copy writable), else a
   user+net namespace, else copy + scrubbed minimal env + rlimits +
   process-group timeout — the mode actually used is recorded in the
   incident note, never upgraded. Test files are hash-checked
   before/after to prove they were untouched.
6. **Propose, never merge** — output is `patch.diff` + `PR_BODY.md` for a
   human to review and open as a PR. Production is never changed
   automatically, and SpriteMedic does not claim to open PRs itself.
7. **Watch a live app** — `watch` polls an HTTP health URL and/or the
   Fly Machines API (machine states) on an interval; an unhealthy check
   triggers the repair loop on the case folder. `fly-status` makes the
   real read-only Machines API call when a token/gateway is configured
   and reports not-configured plainly when none is. Redeploy (restarting
   the app's machines) is dry-run by default and triple-gated (flag +
   env + bouncer pass), only after a test-verified repair.
8. **Box, both ways** — read input from Box and archive results back,
   through the Sprites Box connector (placeholder bearer; the gateway
   injects the token, key never enters the Sprite):
   `box-list` / `box-search` list and search the owner's Box files,
   `treat --from-box FOLDER_ID` downloads a case (app + tests) from a Box
   folder, repairs it, and archives the incident bundle back to Box
   (`spritemedic/box_input.py` + `spritemedic/box_archive.py`). This is
   the Box partner flow from the Hackmas Box session: agent reads files
   from Box, does the work, uploads recommendations back. Downloads are
   filename-sanitized and size/count-capped; without a gateway the read
   path reports not-configured honestly.
9. **Pinecone incident memory** — `treat` recalls similar past incidents
   from Pinecone before repairing and upserts the new incident after
   (`spritemedic/pinecone_memory.py`, `pinecone-recall TEXT`): the
   cross-Sprite version of the on-disk memory, through the Sprites
   Pinecone connector (placeholder headers; key never enters the
   Sprite). Embeddings are a deterministic local hashing embedding —
   lexical similarity, not a semantic model, stated wherever shown.
   Index dimension must match 128; without a gateway it reports
   not-configured honestly.
10. **Deepgram voice reports** — the owner leaves a voice note,
   `voice-report NOTE.wav` transcribes it (Deepgram STT through the
   Sprites connector, placeholder auth; key never enters the Sprite)
   into a repair ticket with transcript, confidence, and error hints;
   `voice-speak TEXT` / `treat --voice report.mp3` reads the incident
   summary back aloud (TTS). That is the natural on-call loop: report
   by voice, get the discharge summary by voice
   (`spritemedic/deepgram_voice.py`). WorkOS was deliberately skipped:
   auth is already the bouncer gate's job.

11. **Bouncer approval gate** — consequential actions sit behind a
   capability token (`spritemedic/bouncer.py`): the owner mints a
   short-lived (default 5 min, hard cap 1 h), single-use pass scoped to
   one action on one resource (`approve-patch` on `case:<name>`,
   `approve-redeploy` on `fly:<app>`), HMAC-SHA256-signed with an
   owner-held secret. Verification is fail-closed — no secret, bad
   signature, expired, wrong scope/door, or a replayed pass all DENY —
   and spent passes are remembered on the Sprite disk. Redeploy
   execution now needs all three keys: `--execute-redeploy`,
   `SPRITEMEDIC_ALLOW_REDEPLOY=1`, and an admitted bouncer pass
   (dry-runs peek without consuming it). `treat --require-approval`
   puts the same door in front of a repair run. No token, no entry.

Terminal output is an ER chart (vitals / symptom / diagnosis / treatment /
discharge) — memorable, and every line is real incident data.

## Run it
```
python3 -m spritemedic demo     # 5 known crashes, offline repairs
python3 -m spritemedic holdout  # 3 unseen bugs via the LLM loop
python3 -m spritemedic treat <case-dir>   # your own case folder
python3 -m spritemedic treat <dir> --file billing.py --test-cmd "python3 -m pytest -q"
python3 -m spritemedic treat <dir> --files pricing.py,tax.js  # multi-file Py+JS
python3 -m spritemedic treat cases_js/pagination --file app.js  # JS, node --test
python3 -m spritemedic fly-status --fly-app myapp  # live Fly check if configured
python3 -m spritemedic watch --url https://myapp.fly.dev/health --case-dir <dir> --checks 12 --interval 300
python3 -m spritemedic watch --fly-app myapp --case-dir <dir> --redeploy   # dry-run redeploy
python3 -m spritemedic bouncer mint --scope approve-redeploy --resource fly:myapp
python3 -m spritemedic watch --fly-app myapp --case-dir <dir> --redeploy --execute-redeploy --approval-token <pass>
python3 -m spritemedic box-list         # list owner's Box files via connector
python3 -m spritemedic treat --from-box FOLDER_ID  # read case from Box, archive back
python3 -m spritemedic pinecone-recall "KeyError on checkout"  # similar past incidents
python3 -m spritemedic voice-report note.wav   # Deepgram STT -> repair ticket
python3 -m spritemedic voice-speak "port fixed, tests green"   # Deepgram TTS
python3 -m spritemedic history          # incidents remembered on this Sprite
python3 -m spritemedic demo --sweater   # Ugliest Sweater mode
python3 -m spritemedic serve            # public demo web UI on $PORT (8080)
python3 -m unittest discover -s tests -v  # 74 tests, stdlib only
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
  1 Jan 2027 through the Sprites Box connector gateway. On 1 Jan 2027
  all four connectors (OpenRouter, Box, Pinecone, Deepgram) were
  authorized for the `spritemedic` Sprite, gateway envs set on the
  service, and each connector's dashboard test passed from that Sprite;
  the public demo's `/api/status` reports all four gateways configured.
  Functional live calls claimed: OpenRouter repair loop and Box
  archive. Pinecone/Deepgram functional paths are verified against
  fake gateways in tests (`evidence/pinecone-memory-2027-01-01.txt`,
  `evidence/deepgram-voice-2027-01-01.txt`) — no live upsert/transcript
  is claimed yet.
- **Persistent memory + Box wiring (1 Jan 2027):** demo records incidents
  to the Sprite disk, a second run recalls them, `history` lists them;
  every run archives the incident bundle to Box when the connector
  gateway is configured and says so honestly when it is not (42 tests).
- **Watch + safety (1 Jan 2027):** HTTP watch verified live against a
  local server (500 detected, 200 healthy), safety gate rejects an
  `os.system` candidate before it runs, redeploy dry-run prints the exact
  Fly API request (`evidence/watch-safety-2027-01-01.txt`).
- **Hermes planner consult (1 Jan 2027):** optional second opinion via
  Hermes Agent's one-shot CLI (`treat --hermes` / `holdout --hermes`):
  Hermes returns a structured diagnosis + strategy that is injected into
  the patch prompt; it never writes code and never bypasses the safety
  gate or test verification. Missing/timing-out/unparseable Hermes is
  reported honestly and the loop proceeds without it
  (`python3 -m spritemedic hermes-status` checks installation). The
  integration is covered by tests using a fake binary implementing the
  real CLI contract; no live Hermes run is claimed in this repo.
- **Multi-file + JavaScript + sandbox + Fly client (1 Jan 2027):**
  one incident spanning `pricing.py` + `tax.js` repaired and verified
  by both unittest and `node --test`, sandboxed under bubblewrap
  (mode recorded: `bwrap`); JS-only case repaired via `node --test`;
  sandbox probes prove candidate code cannot write the original folder,
  read secret env, reach the network, or see `/home` under bwrap;
  Fly Machines client verified against a local mock API server
  (list/health/restart POST/auth header/404) — no live Fly token in
  the build environment, so no live Fly call is claimed
  (`evidence/multilang-sandbox-fly-2027-01-01.txt`).
- **Bouncer gate (1 Jan 2027):** capability-token approval implemented
  and live-demonstrated (`evidence/bouncer-2027-01-01.txt`): mint →
  ADMITTED at the right door, DENIED at the wrong door / with no pass /
  on replay; redeploy execution denied without a pass and admitted
  with one (mocked Fly API in tests, stated honestly).
- Test suite: 74/74. No dependencies beyond the Python standard library.

## For judges: criteria map
Fly publishes no weighted rubric — the Hack-mas page asks for a personal
agent on a Sprite + at least one connector + a shared demo. SpriteMedic:
personal on-call agent with **persistent incident memory on the Sprite
disk** (survives sleeps; `history` shows it, recall feeds later repairs),
**four connectors with keys off-Sprite** (OpenRouter repair loop, Box
read/archive, Pinecone incident memory, Deepgram voice reports — wired
into runs, honest skip when no gateway; WorkOS skipped on purpose),
built solo during 26 Dec–1 Jan, a bouncer capability-token approval gate (scoped, expiring, single-use, fail-closed) in front of consequential actions, optional Hermes Agent planner consult as a second opinion, ER-chart interface (`--sweater` for the
Ugliest Sweater lane). Full submission pack: `SUBMISSION.md`.

## Public demo URL (what judges open)
`python3 -m spritemedic serve` serves an ER-chart dashboard (run-demo
button, sweater mode, JSON status) with stdlib only — register it as the
Sprite's `http` service on port 8080, make the Sprite URL public, and
that URL is the demo link. `scripts/deploy-sprite.sh <org>` automates
clone + test inside the Sprite. The web UI runs only the bundled demo
cases: no arbitrary code, no user paths, no secrets.

## Honest limits
- Scope: reproducible, test-covered **Python and JavaScript** bugs,
  single- or multi-file (`--files a.py,b.js`; only declared targets are
  ever written, undeclared/traversal paths in an LLM reply reject the
  whole candidate). Tests auto-discover `test_*.py` (unittest) and/or
  `*.test.js`/`test_*.js` (`node --test`), or any `--test-cmd`. Other
  languages, and bugs with no failing test to reproduce, are out of
  scope. Passing tests is evidence, not proof of correctness — a human
  reviews every patch; nothing merges or redeploys automatically.
- Fly Machines API: the client is verified against a local mock
  Machines API server in the test suite, and `fly-status` performs the
  real read-only call when the owner configures a token or Sprites
  gateway. No live Fly call is claimed from the build environment
  (no token there). Redeploy restarts machines (dry-run unless all
  three gates open); it does not build or ship a new image.
- Isolation is layered, not magic: static safety gate, then sandboxed
  test execution (bubblewrap namespaces when the kernel allows —
  read-only `/usr`, no `/home`, no network, throwaway copy writable —
  else net-namespace, else copy+env-scrub+rlimits; the mode used is
  recorded per incident). The JS gate is regex-based, not a JS parser.
  Determined malicious code is why the Sprite itself, the sandbox,
  and human review all exist. LLM patches can still be wrong — that
  is why rollback, retry limits, and human review exist.
