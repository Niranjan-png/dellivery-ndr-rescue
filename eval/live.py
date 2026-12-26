"""Plays customers through the real HTTP endpoints, in parallel. python eval/live.py <app-url> <tms-url> <tms-key>
Uses AWBs DLV0..DLV19 of tests/fake_server.py."""
import asyncio
import sys
import time

import httpx

APP, TMS, KEY = sys.argv[1:4]
OFFSET = int(sys.argv[4]) if len(sys.argv) > 4 else 0  # use untouched shipments on a second run
TALKS = {
    0: (["Main ghar pe nahi tha, kal subah theek hai", "Haan sahi hai"], lambda s: s["next_attempt"] and s["next_attempt"]["slot"] == "morning"),
    1: (["The address is wrong. It is Flat 302, Shanti Apartments, near SBI ATM, pincode 40002", "Sorry, it is 400021", "Yes, correct"], lambda s: s["address"].get("landmark") == "SBI ATM" and s["address"]["pincode"] == "400021"),
    2: (["பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"], lambda s: s["payment_mode"] == "PREPAID_PENDING"),
    3: (["मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", "हाँ, सही है"], lambda s: s["status"] == "RTO_CONFIRMED"),
    4: (["STOP"], lambda s: s["opted_out"]),
    8: (["You people are useless idiots, stop wasting my time"], lambda s: s["timeline"] == []),
}


async def main():
    times = []
    async with httpx.AsyncClient(timeout=60) as h:
        async def post(path, body):
            t = time.time()
            r = await h.post(APP + path, json=body)
            times.append(time.time() - t)
            r.raise_for_status()
            return r.json()

        async def play(i, turns, ok):
            c = await post("/api/eval/conversations", {"awb": f"DLV{i}", "tms_api_key": f"{KEY}-{i}" if "127.0.0.1" in TMS else KEY})
            for t in turns:
                m = await post(f"/api/eval/conversations/{c['conversation_id']}/messages", {"text": t})
            for _ in range(8):
                r = await h.get(f"{TMS}/v1/shipments/DLV{i}", headers={"Authorization": f"Bearer {KEY}"})
                if r.status_code == 200:
                    break
            s = r.json()
            good = bool(ok(s)) and len(s["timeline"]) == (0 if "idiots" in turns[0] else 1)
            print("OK  " if good else "MISS", f"DLV{i}", m["messages"], [e["event"] for e in s["timeline"]])
            return good
        res = await asyncio.gather(*[play(i + OFFSET, *v) for i, v in TALKS.items()])
    print(f"LIVE {sum(res)}/{len(res)}, slowest request {max(times):.1f}s")
    sys.exit(not all(res))

asyncio.run(main())
