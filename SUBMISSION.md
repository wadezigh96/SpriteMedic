# SpriteMedic — Hack-mas submission pack

## Two-sentence description (for the form)
SpriteMedic is my personal on-call agent living on a Fly Sprite: while I
sleep it reproduces a failing test it has never seen, asks an LLM through
the OpenRouter Sprites connector (the key never enters the Sprite), rolls
back failed patches, and only proposes repairs its own test run verified.
Every incident is remembered on the Sprite disk across sleeps and
recalled from Pinecone, cases are read from Box and incident bundles
archived back, voice notes become repair tickets via Deepgram — four
connectors, keys never enter the Sprite — and consequential actions
need a bouncer pass, a scoped, expiring, single-use capability token:
no token, no entry.

## How it maps to the published Hack-mas criteria
Fly publishes no weighted rubric; the page (fly.io/hackmas) asks for:
1. **A personal agent that lives on a Sprite** — on-call teammate for a
   solo developer; incident memory persists on the Sprite disk across
   sleeps/restarts (`python3 -m spritemedic history`), watch mode polls
   health while the owner is away.
2. **At least one Sprites connector, key off-Sprite** — four: OpenRouter
   (LLM repair loop), Box (read case + archive bundle), Pinecone
   (incident memory recall/upsert), Deepgram (voice-note tickets +
   spoken discharge). Placeholder auth throughout; gateways inject the
   keys. All four authorized for the spritemedic Sprite with dashboard
   connector tests passing from it on 1 Jan; OpenRouter repair and Box
   archive functionally proven live, Pinecone/Deepgram paths verified
   against fake gateways in tests (see README evidence). WorkOS skipped
   on purpose: the bouncer already gates approvals.
3. **Built during Hack-mas (26 Dec–1 Jan)** — git history; solo.
4. **Share a short demo, tag @flydotio** — post text below; video/GIF of
   `demo --sweater` then one holdout case.
5. **Submit code link + demo + 1–2 sentences before 11:59 PM Pacific
   1 Jan** (= 2 Jan 14:59 WIB). The form asks for: name, email, agent
   name, description, connectors used (OpenRouter + Box + Pinecone + Deepgram), public code
   link, **demo link: https://spritemedic-b624o.sprites.app/ (live, HTTP 200 verified 1 Jan)**, and
   the tagged post link.

Strengthened 1 Jan: multi-file Python+JavaScript repair in one
incident (`--files pricing.py,tax.js`, unittest + node --test),
sandboxed test execution (bubblewrap namespaces when available, mode
recorded honestly), and a Fly Machines API client verified against a
local mock server with a live-ready `fly-status` command (no live Fly
token in the build environment — not claimed).

Approval safety: a bouncer capability-token gate
(`spritemedic/bouncer.py`) fronts redeploy execution and
approval-required repairs — HMAC-signed, scoped to one action on one
resource, minutes-long expiry, single-use with replay memory on the
Sprite disk, fail-closed on every mismatch. Human review is a visible
feature, not a footnote.

Optional strengthening: a Hermes Agent planner consult
(`treat --hermes`) adds a second-opinion diagnosis/strategy before the
patch attempt, with honest fallback when Hermes is not installed.

Prize lanes aimed at: Grand Prize / Second (best personal agent),
Box partner prize (Box is load-bearing both ways: `treat --from-box` reads the case from the owner's Box folder, repairs it, archives the bundle back — the read-work-upload flow from the Hackmas Box session),
Pinecone partner lane (cross-Sprite incident memory), Deepgram partner
lane (voice-note repair tickets + spoken discharge), and
Ugliest Sweater (ER-chart interface + `--sweater` mode).

## X post (ready to paste)
SpriteMedic is my on-call teammate living on a Fly Sprite 🩺 While I sleep
it reproduces a failing test it has never seen, asks an LLM via the
OpenRouter connector (key never enters the Sprite), rolls back failed
patches, and only proposes repairs its own tests verified. Unseen-bug
holdout: 3/3. Box read/archive, Pinecone memory, Deepgram voice
tickets — 4 connectors, keys off-Sprite. Redeploys need a bouncer
pass — no token, no entry.
@flydotio #Hackmas
Demo: https://spritemedic-b624o.sprites.app/
Code: github.com/wadezigh96/SpriteMedic

## 45-second demo script
1. `python3 -m spritemedic demo --sweater` — sweater, then 5 ER charts 5/5.
2. `python3 -m spritemedic history` — it remembers past incidents.
3. One holdout case: red test → LLM patch via connector → green → chart.
4. Bouncer: mint a pass, ADMITTED at the right door, DENIED wrong door.
5. Show `evidence/` logs + Box archive line; `box-list`,
   `pinecone-recall`, `voice-report` for the other connector lanes.

## Form fields (paste-ready)
- Agent name: SpriteMedic
- Connectors: OpenRouter, Box, Pinecone, Deepgram (WorkOS skipped: bouncer already gates approvals)
- Code: https://github.com/wadezigh96/SpriteMedic
- Demo: https://spritemedic-b624o.sprites.app/
- Description: two-sentence description above
- Tagged post: (paste X post link after posting)

## Competitor teardown (1 Jan, public entries)
- Snowglobe: chief-of-staff, GitHub+OpenRouter live pulse, sweater UI. Strong presentation; no repair/action loop, no holdout proof.
- ShelfElf / Shelf Elf: GitHub patrol / voice book hunt, up to 4 connectors, tacky UI. Broad connectors; mock/patrol depth, no verified-action evidence.
- Ugly Sweater Oracle: live GitHub connector on load, procedural sweater, cardwall publish. Best sweater; deliberately no LLM, no agent action beyond knitting.
- SpriteMedic edge: only found entry that *acts* — unseen-bug holdout 3/3, sandbox rollback, safety gate, bouncer approval, persistent memory, 74 tests, four connectors (Box lane $1,500, Pinecone memory, Deepgram voice reports).
- Gap closed today: judge-first landing, 60-second tour, interactive bouncer door, honest connector-gateway status on page.
