# Architecture

## Overview
```mermaid
flowchart LR
  C[Customer chat page] --> W
  O[Ops console] --> W
  E[Eval tests] --> W
  W[Cloudflare Worker<br/>pages, proxy, cron] -->|/api/*| P[FastAPI app on Render]
  W -->|every 2 min: tick| P
  P -->|SQL through /db, shared secret| W
  W --- D[(Cloudflare D1)]
  P -->|rate limited, idempotent| T[Dellivery TMS]
  P -->|masked text for unclear messages, call audio| S[Sarvam: LLM and speech]
```

| Part | File | Job |
|---|---|---|
| Agent | `src/ndr/agent.py` | Decides the next step, confirms, writes, records events |
| Understanding | `src/ndr/understand.py` | Rules for dates, slots, addresses, yes/no and STOP in four languages |
| LLM | `src/ndr/llm.py` | Labels messages the rules cannot settle. Returns JSON only |
| TMS client | `src/ndr/tms.py` | Limiter, retries, pagination, idempotency keys |
| Jobs | `src/ndr/jobs.py` | Poll the feed, remind, finish incomplete writes |
| Console and chat API | `src/ndr/ops.py`, `src/ndr/auth.py` | Lists, takeover, metrics, login |
| Voice calls | `src/ndr/calls.py`, `src/ndr/voice.py`, `web/src/Call.jsx` | Ring, speak, listen; uses the same agent |
| Eval API | `src/ndr/api.py` | The two required endpoints, behind `EVAL_ENABLED` |
| Masking | `src/ndr/masking.py` | Removes personal details before an LLM call |
| Front door | `worker/index.js` | Serves pages, passes on `/api`, gives the app access to D1 |
| Pages | `web/src/` | React console and customer chat |

## One customer message
1. Save the message. If the customer has opted out, stop there.
2. Rules read it. Only if they cannot tell, the masked text goes to the LLM, and our code checks each value it returns.
3. The agent merges new details with what is already known and asks for the first missing one.
4. When complete, it repeats the plan and asks for a yes or no. **Nothing is written before a yes.**
5. On yes, it writes to the TMS and tells the customer what was done.

Replies are fixed templates (`src/ndr/replies.py`). The LLM never writes to a customer, so it cannot promise a refund or discount.

## Voice call
1. Ops clicks **Call customer**. The customer's open chat page rings for up to 60 seconds.
2. The page plays the agent's words, then records until the customer pauses.
3. The server turns the audio into text and passes it to the same agent as chat, so the same confirmation and write rules apply.
4. A call that ends without a decision goes to the ops team.

- **Addresses:** audio cannot be masked, so a call never asks for an address or reads one out. The customer types it in the chat. If they say one anyway, that audio does reach Sarvam.
- **If speech output fails,** the page uses the browser's own voice. If speech input fails, the call ends and the customer is sent to the chat.
- **Limits:** 5 minutes a call and 25 calls a day, to protect the free credit.
- **State:** the latest call event in `events`, so no extra table is needed.

## Never booking twice
| Failure | Protection |
|---|---|
| "Yes" delivered twice, or two at once | `decision_no` is claimed in one SQL update, so only one request wins |
| The TMS saves the write but its reply is lost | The key is stored in `writes` before sending, and every retry reuses it |
| All retries fail | The shipment is read. If the change is there, it is done; if not, the write is marked `unknown` |
| An `unknown` write | A job retries it with the original key. Each retry is claimed, so the customer is told once |
| Customer says STOP while a booking is waiting | The booking is cancelled |
| The app stops in the middle of a write | The row stays `sending` and is **not** retried automatically. A known gap |

**Rate limit.** We measured 30 calls per key per clock minute across all endpoints. The app allows itself 28 in any 60 seconds, counted in the database so every request shares the count. When the limit is reached:
- **Customer chat** spends at most 15 seconds on the TMS, says the system is slow, and finishes the write afterwards.
- **Eval endpoints** wait instead, because they must answer only after the write is finished. This can take up to a minute.

## Data model (D1, which is SQLite)
| Table | Holds |
|---|---|
| `conversations` | One per chat: shipment, reason, language, status, outcome, `draft` (details so far), `pending` (awaiting a yes), `decision_no` |
| `messages` | Every message from customer, agent or ops |
| `events` | The timeline: what was understood and by what, confirmations, TMS results, handovers, LLM cost |
| `writes` | Every TMS write: idempotency key, body, and status `sending`, `done`, `rejected` or `unknown` |
| `tms_calls` | Recent call times, for the shared rate limit |
| `settings` | Feed position, sandbox key, last job run |

Conversation status: `waiting` → `active` → `resolved`, `closed`, `opted_out` or `ops`. A unique index stops the same live shipment from being contacted twice.

## Scheduled work, every 2 minutes
1. **Remind:** silent for 60 minutes gets one reminder. Silent again, it goes to the ops team.
2. **Retry:** finish `unknown` writes.
3. **Poll:** read 3 pages of 50 events. By calculation, all 2,000 take about 28 minutes, just inside the 30-minute contact goal. The demo contacts at most 200 feed shipments.

## Trade-offs
| Choice | Gained | Given up |
|---|---|---|
| Rules first, LLM second | Predictable, fast, nearly free, works if the LLM is down | New phrasings need new rules or an LLM call |
| Template replies | No false promises; the same facts in each language | Less natural tone |
| Python on Render, not on Workers | FastAPI needed 40 to 144 ms CPU per message; Workers' free plan allows 10 ms | Two hosts and an extra network hop |
| D1 through the Worker | Free storage that survives Render restarts | Each query is an HTTP call |
| Polling, no webhook | Misses nothing when the webhook drops events | Up to 28 minutes to notice a failure |
| Browser call, not a phone call | Free, and proves the conversation works | The customer must have the page open |
| Confirm every change | Misreadings are caught before the TMS | One extra message |

## Security and privacy
- Phone numbers, emails, pincodes, address phrases and the customer's own name are masked before LLM calls. A third person's name typed in free text may not be.
- Chat text and contact details are stored unmasked in D1, because the ops team needs them.
- The chat link contains a random id that acts as its key. Anyone with the link can read that chat.
- The console has one shared login with a signed token that lasts 12 hours. Production needs individual accounts.
- `/db` and the job endpoint need a shared secret and return 404 without it.
- Eval conversations store the caller's TMS key so later messages can use it.
- STOP covers all live orders on that phone. Test and eval chats are blocked one by one, because sandbox shipments share a phone number.

## At real scale
Ask for a higher TMS limit, use paid hosting, replace the web chat with the WhatsApp Business API, add individual logins and message quiet hours, and retry writes left in `sending`.
