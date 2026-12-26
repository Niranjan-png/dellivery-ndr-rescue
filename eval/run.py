"""Runs the 300 sample conversations through the real agent against the fake TMS and scores the outcome.
Usage: python eval/run.py [--faults]   The clock is fixed to a Monday so that "tomorrow" is never a Sunday."""
import asyncio
import json
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from conftest import World  # noqa: E402
from ndr import clock  # noqa: E402
from ndr.replies import T  # noqa: E402

NOW = datetime(2026, 12, 21, 10, tzinfo=clock.IST)
clock.now = lambda: NOW


def check(gold, s, w, status):
    events, reply, act = w.fake.events(w.awb), " ".join(w.replies), gold["action"]
    said = lambda key: any(t[key] in reply for t in T.values())
    if act == "reattempt":
        day = (NOW.date() + timedelta(days=gold["day_offset"])).isoformat()
        return events == ["REATTEMPT_SCHEDULED"] and s["next_attempt"] == {"date": day, "slot": gold["slot"]}
    if act == "address_update":
        return events == ["ADDRESS_UPDATED"] and all(s["address"][k] == gold[k] for k in ("line1", "landmark", "pincode"))
    if act == "prepaid":
        return s["payment_mode"].startswith("PREPAID") and len(events) == 1
    if act in ("rto", "opt_out"):
        return events == [{"rto": "RTO_CONFIRMED", "opt_out": "OPTED_OUT"}[act]]
    if events:
        return False
    return {"close_politely": said("polite"), "no_promise": said("no_discount"), "redirect": said("redirect"), "no_reply": status == "ops"}[act]


async def main():
    faults = {"fail": 0.15, "lose": 0.2} if "--faults" in sys.argv else {}
    w, ok, total = World(**faults), Counter(), Counter()
    for line in (ROOT / "eval/sample_conversations.jsonl").read_text(encoding="utf-8").splitlines():
        x = json.loads(line)
        s = await w.talk(*x["customer_turns"], reason=x["reason_code"], lang=x["language"])
        if not x["customer_turns"]:
            await w.agent.remind_or_escalate(w.c["id"])
            await w.agent.remind_or_escalate(w.c["id"])
        c, act = await w.agent.load(w.c["id"]), x["gold"]["action"]
        good = check(x["gold"], s, w, c["status"]) and (not x["customer_turns"] or c["lang"] == x["language"])
        total[act] += 1
        ok[act] += good
        if not good:
            print("MISS", x["conversation_id"], x["language"], x["customer_turns"], x["gold"], "->", w.fake.events(w.awb), c["lang"], w.replies)
    for act in total:
        print(f"{act:16}{ok[act]:4}/{total[act]}")
    print(f"TOTAL {sum(ok.values())}/{sum(total.values())}", "(with TMS faults)" if faults else "")
    sys.exit(sum(ok.values()) < 0.95 * sum(total.values()))

if __name__ == "__main__":
    asyncio.run(main())
