# Dellivery NDR rescue agent

When a cash-on-delivery parcel cannot be delivered, this agent chats with the customer in English, Hinglish, Hindi or Tamil, agrees a fix, and writes it to Dellivery's transport system (TMS). The ops team can watch every chat and take over.

**Live:** https://dellivery-ndr-rescue.niranjanballal2006.workers.dev

**Test login:** `ops` / `rescue-demo-2026` (sandbox data only)

More: [Discovery note](docs/discovery.md) · [Architecture](ARCHITECTURE.md)

## Try it in two minutes
1. Sign in and click **Create test shipment**. Pick a failure reason and language.
2. Click **Open customer chat** and reply as the customer, for example `kal subah aa jao`, then `haan`.
3. Back in the console, see what was understood, why the agent acted, and the TMS result. **Check the TMS record** reads it from the TMS.
4. Click **Take over** to write to the customer yourself.
5. Create another test shipment, keep its customer chat open, and click **Call customer**. Answer in the chat tab, allow the microphone and speak.
6. Click **Lost response demo** to see a booking whose TMS reply is lost, booked exactly once.

## Feature status
| | Feature | Status |
|---|---|---|
| M1 | Discovery note | Done |
| M2 | TMS client: retries, backoff, rate limit, pagination, idempotent writes | Done |
| M3 | Conversation agent, five reasons, four languages, one reminder | Done |
| M4 | TMS write-back and per-shipment timeline | Done |
| M5 | Ops console: filters, chat view, takeover, metrics | Done |
| M6 | Masking, no promises, STOP | Done, with limits listed in the architecture document |
| G1 | Eval on 300 samples, cost per rescue | Done |
| G2 | Settings per brand | Not built |
| Bonus | Pincode check; Hindi and Tamil script replies | Done |
| Bonus | Voice call for customers who do not reply, in the browser | Done |

The customer channel is a web chat. It is not connected to WhatsApp, the voice call is a browser call and not a phone call, and payment links come from the sandbox. The ops team starts each call, and the customer's open chat page rings. The browser may keep the ringtone silent until the customer has tapped the page once.

## Results (26 December 2026)
| Check | Result |
|---|---|
| 300 sample conversations, fake TMS | 300/300 |
| Same, with random 500s and lost replies | 300/300 |
| 72 harder phrasings we wrote | 72/72 |
| Automated tests | 79 passed |
| Full agent against the real TMS sandbox | 8/8 |
| Voice calls on the deployed site, recorded speech in English, Hindi and Tamil | 3/3 |
| 18 messages for the LLM, asked twice each | 33/36 as expected, 0 unanswered |

The rules were improved using the 300 samples and the 72 phrasings, so those scores show nothing broke. They do not predict accuracy on new customers.

**Cost:** the rules settle all 300 samples without the LLM. In a live test, one message that needed the LLM cost about ₹0.04, and a voice call cost ₹0.66 to ₹0.84. Hosting is on free plans, and real WhatsApp fees are not included.

## Run it locally
Needs Python 3.13+, Node 22+ and a Bash shell (Git Bash on Windows).

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest   # Windows: .venv/Scripts/python.exe
npm ci
cp .env.example .env        # then edit it
```

Start the API, which uses a local SQLite file and the TMS sandbox:
```bash
set -a; . ./.env; set +a
.venv/bin/python -m uvicorn server:app --app-dir src --port 8790
```

In a second terminal, start the pages at http://localhost:8787:
```bash
npx wrangler dev --port 8787 --var BACKEND_URL:http://127.0.0.1:8790
```

After changing `web/`, rebuild the pages with `npm run build`.

### Tests
```bash
sh check.sh                 # unit tests, 300 samples with and without faults, harder phrasings
python eval/llm.py          # real Sarvam calls; put SARVAM_API_KEY in .dev.vars
```

## Eval endpoints
On when `EVAL_ENABLED=true`.
```
POST /api/eval/conversations                 {"awb", "tms_api_key"}  -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages   {"text"}                -> {"messages": [{"text"}]}
```
A reply is sent only after any TMS write is finished. If the key has used its 30 calls for that minute, this can take up to a minute.

## Deploy
1. **Cloudflare:** create a D1 database and put its id in `wrangler.jsonc`. Run `npx wrangler d1 migrations apply ndr-rescue --remote`, then `npx wrangler secret put GATEWAY_SECRET`.
2. **Render:** create a Blueprint from `render.yaml`. Set `DB_URL` to your Worker's address plus `/db`, use the same `GATEWAY_SECRET`, and add `SARVAM_API_KEY`.
3. Put the Render address in `BACKEND_URL` in `wrangler.jsonc` and run `npm run deploy`.

## AI usage log
**This project was built with heavy use of AI.** Claude Code (model Claude Opus 5.6) wrote most of the code, tests and documentation, directed by the author.

| Date | What AI did | What the author did |
|---|---|---|
| 25 Dec | Explained the brief, compared options, drafted the build plan | Chose FastAPI, React, Cloudflare and Sarvam; required zero cost; asked for something more innovative |
| 26 Dec, morning | Wrote the TMS client, agent, rules, eval endpoints, tests, Worker, console and chat page; measured CPU use, which led to Render | Set up Cloudflare, Render, Sarvam and GitHub; deployed and checked the live services |
| 26 Dec, evening | Tested against the real TMS, traced a 47-second reply to the rate limit, fixed it and three retry bugs, wrote these documents | Asked for the real TMS test, approved the work, deployed it |
| 26 Dec, night | Built and tested the voice call, found and fixed empty LLM answers, updated these documents | Chose to build it on a separate branch, merged and deployed it |

**AI inside the product:** Sarvam speech models turn the customer's voice into text and our fixed replies into audio. Sarvam 105B labels customer messages that the rules cannot settle. It sees masked text, returns JSON that our code checks, and never writes a reply.
