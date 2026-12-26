"""An in-memory TMS that copies the sandbox's behaviour, including its faults."""
import json
import random
from datetime import date, timedelta

from ndr import clock, http


class FakeTms:
    def __init__(self, fail=0.0, lose=0.0, seed=1):
        self.fail, self.lose, self.rnd = fail, lose, random.Random(seed)
        self.shipments, self.ndrs, self.seen, self.calls = {}, {}, {}, []
        self.lose_next = 0   # lose this many write responses after applying them
        self.down = False
        self.limit_next = 0  # answer this many calls with 429, as the TMS does until the next clock minute

    def add(self, awb, reason="CUSTOMER_NOT_REACHABLE", lang="en", city="Mumbai"):
        addr = {"line1": "108, Civil Lines", "city": city, "pincode": "400013"}
        self.shipments[awb] = {"awb": awb, "brand": "Plum", "status": "NDR", "payment_mode": "COD", "address": addr,
                               "next_attempt": None, "opted_out": False, "timeline": []}
        self.ndrs[awb] = {"ndr_id": "N" + awb, "awb": awb, "brand": "Plum", "reason_code": reason, "attempt_no": 1,
                          "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": lang}, "address": addr}
        return self.ndrs[awb]

    def events(self, awb):
        return [e["event"] for e in self.shipments[awb]["timeline"]]

    async def send(self, method, url, headers=None, body=None, timeout=10):
        path = url.split(".net", 1)[1]
        self.calls.append((method, path, body, (headers or {}).get("Idempotency-Key")))
        if self.limit_next:
            self.limit_next -= 1
            return 429, {"retry-after": "45"}, '{"error":{"code":"RATE_LIMITED","message":"Too many requests"}}'
        if self.down or self.rnd.random() < self.fail:
            return 500, {}, '{"error":{"code":"INTERNAL","message":"Unexpected error"}}'
        status, out = self._route(method, path, body, (headers or {}).get("Idempotency-Key"))
        if method == "POST" and (self.lose_next or self.rnd.random() < self.lose):
            self.lose_next = max(0, self.lose_next - 1)
            raise http.NetworkError("timeout")
        return status, {}, json.dumps(out)

    def _err(self, code):
        return 422, {"error": {"code": code, "message": code}}

    def _route(self, method, path, body, key):
        if path == "/v1/sandbox/tenants":
            return 201, {"tenant_id": "t", "api_key": "fake-key", "ndr_events": len(self.ndrs)}
        if path == "/v1/sandbox/ndr":
            ndr = self.add(f"DLVS{len(self.ndrs):05}", body["reason_code"], body["language"])
            ndr["customer"]["name"] = body["customer_name"]
            return 201, ndr
        if path.startswith("/v1/ndr?awb="):
            n = self.ndrs.get(path.split("=")[1])
            return 200, {"data": [n] if n else [], "next_page": None}
        if path.startswith("/v1/ndr?"):
            q = dict(p.split("=") for p in path.split("?")[1].split("&"))
            page, size, rows = int(q["page"]), int(q["per_page"]), list(self.ndrs.values())
            return 200, {"data": rows[(page - 1) * size:page * size], "next_page": page + 1 if page * size < len(rows) else None}
        if path.startswith("/v1/pincodes/"):
            p = path.rsplit("/", 1)[1]
            valid = len(p) == 6 and p[0] != "0"
            return 200, {"pincode": p, "valid": valid, "serviceable": valid and not p.startswith("9")}
        _, _, _, awb, *rest = path.split("/")
        s = self.shipments.get(awb)
        if not s:
            return 404, {"error": {"code": "NOT_FOUND", "message": ""}}
        if not rest:
            return 200, s
        if key and key in self.seen:
            return self.seen[key]
        res = self._apply(s, rest[0], body)
        if key and res[0] == 200:
            self.seen[key] = res
        return res

    def _apply(self, s, action, b):
        today = clock.now().date()
        if action == "reattempt":
            d = date.fromisoformat(b["date"])
            if d.weekday() == 6:
                return self._err("SUNDAY")
            if not today <= d <= today + timedelta(days=3):
                return self._err("BAD_DATE")
            if b["slot"] not in ("morning", "afternoon", "evening"):
                return self._err("BAD_SLOT")
            s.update(status="REATTEMPT_SCHEDULED", next_attempt={"date": b["date"], "slot": b["slot"]})
            ev = "REATTEMPT_SCHEDULED"
        elif action == "address":
            if len(b["pincode"]) != 6 or b["pincode"].startswith("9"):
                return self._err("NOT_SERVICEABLE")
            s["address"], ev = dict(b), "ADDRESS_UPDATED"
        elif action == "payment-mode":
            s.update(payment_mode="PREPAID_PENDING", payment_link="https://pay.dellivery.example/" + s["awb"])
            ev = "PAYMENT_MODE_CHANGED"
        elif action == "rto":
            s["status"], ev = "RTO_CONFIRMED", "RTO_CONFIRMED"
        else:
            s["opted_out"], ev = True, "OPTED_OUT"
        s["timeline"].append({"event": ev, "detail": json.dumps(b)})
        return 200, json.loads(json.dumps(s))
