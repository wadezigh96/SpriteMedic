# Evidence

Raw terminal output from real runs — nothing here is mocked.

| File | What it proves | Date |
|---|---|---|
| `demo-2027-01-01.txt` | 5/5 known crash classes reproduced, repaired offline, verified by each app's own tests | 1 Jan 2027 |
| `holdout-live-2027-01-01.txt` | 3/3 unseen bugs (no hardcoded repair) fixed by the LLM loop on attempt 1, verified by app tests; OpenRouter cost printed in the log | 1 Jan 2027 |
| `watch-safety-2027-01-01.txt` | HTTP watch detects 500 / healthy 200 live vs local server; safety gate rejects `os.system` candidate; redeploy dry-run request. Fly API paths not live-verified (no token) — stated in the log | 1 Jan 2027 |

Reproduce the demo yourself:

```
python3 -m spritemedic demo
python3 -m unittest discover -s tests -v   # 73 tests
```

The holdout needs an OpenRouter connector gateway (inside a Fly Sprite) or
a local `OPENROUTER_API_KEY`; without one it reports unavailable instead of
faking a repair.
- `bouncer-2027-01-01.txt` — capability-token gate live demo: mint, ADMITTED at the right door, DENIED at the wrong door and with no pass; 42 tests OK.
- `multilang-sandbox-fly-2027-01-01.txt` — multi-file Python+JS repair verified by unittest + node --test under bubblewrap sandbox; Fly client mock-verified in tests, live check honestly not-configured in build env; 58 tests OK.
- `box-read-2027-01-01.txt` — Box read input: list/search/download/fetch-case via connector gateway, verified against a fake Box gateway in tests (filename sanitization, honest not-configured); live read needs the gateway set inside the Sprite; 64 tests OK.
- `pinecone-memory-2027-01-01.txt` — Pinecone incident memory: hashing-embedding upsert/query verified against a fake gateway in tests (placeholder headers, honest not-configured); live use needs the connector gateway + a 128-dim index inside the Sprite; 68 tests OK.
- `deepgram-voice-2027-01-01.txt` — Deepgram voice reports: STT voice-note→ticket and TTS report readback verified against a fake gateway in tests (placeholder auth, honest not-configured); live use needs the connector gateway inside the Sprite; WorkOS deliberately skipped; 73 tests OK.
