# Discovery note: NDR rescue pilot

Sources: client brief, kick-off transcript, the 2,000 NDR events in the pilot pack, and tests against the TMS sandbox.

## The problem
About 18% of cash-on-delivery (COD) orders fail on the first attempt. The 40-person NDR desk calls customers from a spreadsheet, reaches about 35% of them, and usually only after the courier has marked the parcel for return. Each return (RTO) costs the brand ₹150 to ₹200, and brands are leaving over it.

## Users
| User | Needs |
|---|---|
| Customer | A quick answer in their own language, and a way to stop messages |
| NDR desk (Fatima's team) | See every conversation, know why the agent acted, take over at any point |
| Ops head (Ritu) | How many parcels were rescued, how fast, and at what cost |
| TMS team (Karan) | No overload, and never a double booking |
| Brands | Fewer returns, and no promises made on their behalf |

## Today's process, and what changes
1. Courier marks a failed attempt in the TMS. *Same.*
2. Desk exports to a spreadsheet and phones customers. *The agent reads the feed and opens a chat.*
3. Desk notes the answer and updates the TMS. *The agent confirms the answer with the customer, then writes it to the TMS.*
4. No contact, so the parcel is returned. *One reminder, then the case goes to the desk.*

## What the data says
| Failure reason | Events | Share | What the agent tries |
|---|---|---|---|
| Customer not reachable | 757 | 38% | Agree a new day and slot |
| Address issue | 462 | 23% | House and street, landmark, checked pincode |
| Future delivery requested | 270 | 14% | Agree a day within 3 days |
| Customer refused | 266 | 13% | Ask once, then confirm the return |
| COD not ready | 245 | 12% | Switch to prepaid, or pick another day |

- All 2,000 events are COD, with an average order value of about ₹926.
- 613 events (31%) have no preferred language. The agent opens in English and switches to the language of the reply.
- Half (1,015) are already on their second attempt, so speed matters.

## Success metrics
| Metric | Today | Pilot target | How it is measured |
|---|---|---|---|
| RTO rate, pilot brands | 31% | below 24% | TMS final status, by brand and week |
| Re-attempt success | not given | above 70% | Delivered ÷ re-attempts booked by the agent |
| Median time to resolve | not given | under 2 hours | First message to confirmed outcome |
| Time to first contact | after RTO marking | under 30 minutes | Failed attempt to first message |
| Cost per rescue | not measured | under ₹10 | LLM and channel cost ÷ rescued parcels |
| Double bookings, messages after STOP | not measured | 0 | Audit of TMS timelines and message log |

**A caution on "rescued":** the console counts a parcel as rescued when the customer confirms a fix and the TMS accepts it. That is an early signal. Only a delivered parcel is a real rescue, and the sandbox does not simulate deliveries.

**Week 1 of a real rollout:** reply rate by language and reason, delivered share of booked re-attempts, wrong-outcome rate from a daily hand check of 50 chats, and takeover reasons. Hold back a small group on the old process, otherwise a drop in RTO cannot be credited to the agent.

## Scope
**In:** all five failure reasons; English, Hinglish, Hindi and Tamil; new slot, address correction, prepaid switch and return; one reminder; a browser voice call that ops can start; opt-out; ops console with takeover; scoring on the 300 sample conversations.

**Out, and why:**
- **Real WhatsApp:** needs business verification and approved templates. A web chat proves the flow first.
- **TMS webhook:** Karan said it drops events, so polling is needed anyway.
- **Real phone calls and per-brand settings:** valuable, but after the core is reliable.
- **Discounts and refunds:** ruled out by Ritu. The agent has no way to offer them.

## Decisions taken where the brief was open
- After an address fix, the agent saves it, then asks for a slot. It never books a day the customer did not choose.
- "I never ordered this" gets one confirmation, then RTO. We do not argue.
- A requested Sunday moves to a working day, and the customer must confirm the new day.
- An insult is not an opt-out: the agent closes politely. Only a request to stop messages opts out.

## Risks
| Risk | Response |
|---|---|
| TMS loses the reply to a write that worked | Same idempotency key on each retry, then read the shipment to check |
| TMS limit: 30 calls a minute per key | Shared limiter. About 4 calls per booking means roughly 7 bookings a minute, which is too low for full scale. **Ask Karan for a higher limit before rollout** |
| Agent misreads a customer | Nothing is written until the customer confirms it in plain words |
| Personal data reaches an AI provider | Masked before every LLM call. Other people's names in free text can slip through. Call audio cannot be masked, so calls never ask for addresses. **Legal should approve calls first** |
| Customers think the chat is a scam | Open with brand and order number; ask for no payment details |
| Free hosting sleeps or fails | Kept awake every 2 minutes; move to paid hosting for production |

## Questions still open for Dellivery
1. Does the TMS record final delivery against our re-attempt, so that success can be measured?
2. Should STOP cover every brand on that phone number? We assumed yes.
3. What quiet hours apply to messages? None are enforced yet.
4. How long may chat text be kept?
