# Evidence

Raw terminal output from real runs — nothing here is mocked. Where a
path is verified against a fake gateway in tests instead of live, the
log and this index say so plainly.

| File | What it proves | Date |
|---|---|---|
| `demo-2027-01-01.txt` | 5/5 known crash classes reproduced, repaired offline, verified by each app's own tests | 1 Jan 2027 |
| `holdout-live-2027-01-01.txt` | 3/3 unseen bugs (no hardcoded repair) fixed by the LLM loop on attempt 1, verified by app tests; OpenRouter cost printed in the log | 1 Jan 2027 |
| `watch-safety-2027-01-01.txt` | HTTP watch detects 500 / healthy 200 live vs local server; safety gate rejects `os.system` candidate; redeploy dry-run request. Fly API paths not live-verified (no token) — stated in the log | 1 Jan 2027 |
| `bouncer-2027-01-01.txt` | Capability-token gate live demo: mint, ADMITTED at the right door, DENIED at the wrong door / with no pass / on replay | 1 Jan 2027 |
| `multilang-sandbox-fly-2027-01-01.txt` | Multi-file Python+JS repair verified by unittest + node --test under bubblewrap sandbox; Fly client mock-verified in tests, live check honestly not-configured in build env | 1 Jan 2027 |
| `box-read-2027-01-01.txt` | Box read input: list/search/fetch-case via connector gateway, verified against a fake Box gateway in tests (filename sanitization, honest not-configured). Box archive to a real Box folder was proven live 1 Jan; gateway since set on the Sprite | 1 Jan 2027 |
| `pinecone-memory-2027-01-01.txt` | Pinecone incident memory: hashing-embedding upsert/query verified against a fake gateway in tests (placeholder headers, honest not-configured); connector authorized + dashboard test passed from the Sprite 1 Jan, live upsert not yet claimed | 1 Jan 2027 |
| `deepgram-voice-2027-01-01.txt` | Deepgram voice reports: STT voice-note→ticket and TTS readback verified against a fake gateway in tests (placeholder auth, honest not-configured); connector authorized + dashboard test passed from the Sprite 1 Jan, live transcript not yet claimed; WorkOS deliberately skipped | 1 Jan 2027 |

Live demo: https://spritemedic-b624o.sprites.app/ — `/api/status`
reports tests and which connector gateways are configured on the
Sprite (all four: OpenRouter, Box, Pinecone, Deepgram, as of 1 Jan).

Reproduce the demo yourself:

```
python3 -m spritemedic demo
python3 -m unittest discover -s tests -v   # 74 tests
```

The holdout needs an OpenRouter connector gateway (inside a Fly Sprite) or
a local `OPENROUTER_API_KEY`; without one it reports unavailable instead of
faking a repair.
