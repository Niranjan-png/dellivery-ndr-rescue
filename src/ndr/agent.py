"""The conversation agent. Rules (or the LLM) say what the customer means; this code decides what happens."""
import json
import re
import uuid
from datetime import date, timedelta

from . import clock
from .replies import SLOTS, day as day_text, say
from .store import one
from .tms import TmsRejected, TmsUnavailable, already_applied
from .understand import detect_language, understand

REASONS = {"CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"}
SLOT_ENDS = {"morning": 11, "afternoon": 15, "evening": 19}  # last hour we still offer that slot for today
CITY_BY_PIN = {"110": "Delhi", "400": "Mumbai", "411": "Pune", "500": "Hyderabad", "560": "Bengaluru",
               "600": "Chennai", "641": "Coimbatore", "226": "Lucknow", "800": "Patna"}


class Agent:
    def __init__(self, db, tms, llm=None):
        self.db, self.tms, self.llm = db, tms, llm

    # --- Storage helpers --------------------------------------------------------------------------
    async def _event(self, c, kind, **detail):
        await self.db.run("INSERT INTO events (conversation_id, awb, kind, detail, at) VALUES (?,?,?,?,?)",
                          c["id"], c["awb"], kind, json.dumps(detail, ensure_ascii=False, default=str), clock.iso())

    async def _send(self, c, texts, sender="agent"):
        for t in texts:
            await self.db.run("INSERT INTO messages (conversation_id, sender, text, at) VALUES (?,?,?,?)",
                              c["id"], sender, t, clock.iso())
        if texts:
            await self._set(c, last_out_at=clock.iso())
        return texts

    async def _set(self, c, **values):
        cols = ", ".join(f"{k} = ?" for k in values)  # column names come from this file only
        stored = [json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v for v in values.values()]
        await self.db.run(f"UPDATE conversations SET {cols} WHERE id = ?", *stored, c["id"])
        c.update(values)

    async def load(self, conv_id):
        c = await one(self.db, "SELECT * FROM conversations WHERE id = ?", conv_id)
        if c:
            c["draft"], c["customer"] = json.loads(c["draft"]), json.loads(c["customer"])
            c["pending"] = json.loads(c["pending"]) if c["pending"] else None
        return c

    # --- Starting ---------------------------------------------------------------------------------
    async def start(self, ndr, mode="live"):
        cust = ndr.get("customer") or {}
        lang = cust.get("preferred_language")
        c = {"id": "c_" + uuid.uuid4().hex, "awb": ndr["awb"], "tenant": self.tms.tenant, "mode": mode,
             # Eval callers bring their own sandbox key; the live key stays in the environment.
             "tms_key": self.tms.key if mode == "eval" else None,
             "reason": ndr["reason_code"], "brand": ndr.get("brand") or "", "lang": lang if lang in SLOTS else "en",
             "customer": {"name": cust.get("name"), "phone": cust.get("phone"), "address": ndr.get("address") or {}},
             "status": "waiting", "created_at": clock.iso()}
        cols = list(c)
        await self.db.run(f"INSERT INTO conversations ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                          *[json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v for v in c.values()])
        c.update(draft={}, pending=None, decision_no=0, outcome=None, resolved_at=None)
        await self._event(c, "ndr_received", reason=c["reason"], attempt=ndr.get("attempt_no"))
        if await self._opted_out_before(c):
            await self._set(c, status="opted_out", outcome="opt_out")
            await self._event(c, "not_contacted", why="customer opted out earlier")
            return c, []
        first = (cust.get("name") or "").split()
        reason = c["reason"] if c["reason"] in REASONS else "CUSTOMER_NOT_REACHABLE"
        text = (say(c["lang"], "hello", name=first[0] if first else "", brand=c["brand"], awb=c["awb"])
                + say(c["lang"], reason) + say(c["lang"], "stop_note"))
        return c, await self._send(c, [text])

    async def _opted_out_before(self, c):
        if c["mode"] == "eval":
            return (await self.tms.shipment(c["awb"])).get("opted_out")
        # A STOP covers every order on that phone. Test shipments all share one phone, so they are not matched.
        return c["mode"] == "live" and await one(
            self.db, "SELECT 1 AS x FROM conversations WHERE mode = 'live' AND status = 'opted_out' AND json_extract(customer, '$.phone') = ?",
            c["customer"]["phone"])

    # --- One customer message ---------------------------------------------------------------------
    async def handle(self, conv_id, text):
        c = await self.load(conv_id)
        await self.db.run("INSERT INTO messages (conversation_id, sender, text, at) VALUES (?,?,?,?)",
                          c["id"], "customer", text, clock.iso())
        await self._set(c, last_in_at=clock.iso())
        if c["status"] == "opted_out":
            return []  # never message them again
        today = clock.now().date()
        awaiting = c["draft"].get("awaiting")
        in_address = c["reason"] == "ADDRESS_ISSUE" and c["outcome"] != "address_update" or "address" in c["draft"]
        it = understand(text, today, awaiting, in_address)
        if it.kind == "unclear" and self.llm:
            it = await self.llm.understand(text, c, today) or it
        if c["status"] == "ops" and it.kind != "opt_out":
            return []  # a person has taken over; only STOP still acts
        await self._set(c, lang=detect_language(text, c["lang"]))
        if c["status"] in ("waiting", "closed"):
            await self._set(c, status="active")
        await self._event(c, "understood", intent=it.kind, by=it.source, day=it.day, slot=it.slot, prepaid=it.prepaid,
                          refuse=it.refuse, discount=it.discount, address_fields=sorted(it.address))
        return await self._send(c, await self._decide(c, it, today))

    async def _decide(self, c, it, today):
        lang = c["lang"]
        if it.kind == "opt_out":
            return await self._opt_out(c)
        if it.kind == "abuse":
            await self._set(c, status="closed", outcome=c["outcome"] or "close_politely", pending=None, draft={})
            return [say(lang, "polite")]
        if it.kind == "human":
            return await self._to_ops(c, "customer asked for a person")
        if it.kind == "affirm" and c["pending"]:
            return await self._commit(c)
        if c["pending"] and (it.kind == "deny" or it.kind == "wants_it" and "rto" in c["pending"]):
            await self._set(c, pending=None, draft={})
            return [say(lang, "what_change")]
        if it.kind == "request":
            return await self._request(c, it, today)
        # Anything else: answer briefly and return to the open question.
        back = self._open_question(c)
        return [back] if it.kind in ("affirm", "wants_it", "deny") else [say(lang, "redirect") + " " + back]

    def _open_question(self, c):
        lang = c["lang"]
        if c["pending"]:
            return self._confirm_text(c)
        if c["draft"].get("awaiting"):
            return say(lang, "ask_" + c["draft"]["awaiting"])
        if c["outcome"] in ("reattempt", "rto"):
            return say(lang, "already")
        if c["outcome"]:
            return say(lang, "offer_slot")
        return say(lang, c["reason"] if c["reason"] in REASONS else "offer_slot")

    # --- Collecting details -----------------------------------------------------------------------
    async def _request(self, c, it, today):
        lang, note = c["lang"], []
        if it.discount:
            note.append(say(lang, "no_discount"))
            if not it.has_request:
                return [" ".join(note + [self._confirm_text(c) if c["pending"] else say(lang, "choices")])]
        if c["outcome"] == "rto":
            return [say(lang, "already")] if it.refuse else await self._to_ops(c, "change asked after return was confirmed", "after_rto")
        if it.refuse and not it.objects and "rto" in (c["pending"] or {}):
            return await self._commit(c)  # asked "return it?" and they said "cancel it" again
        if it.refuse:
            await self._set(c, draft={}, pending={"rto": {"reason": "Customer refused or did not order"}})
            return [" ".join(note + [self._confirm_text(c)])]

        # Keep what is already agreed, and let new details replace old ones ("yes but evening").
        want = {k: v for k, v in (c["pending"] or {}).items() if k != "rto"}
        draft = {k: v for k, v in c["draft"].items() if k != "awaiting"}
        if it.prepaid:
            want["prepaid"] = {}
        if it.address:
            draft["address"] = {**want.pop("address", {}), **draft.get("address", {}), **it.address}
        if it.day or it.slot:
            old = want.pop("reattempt", None) or draft.get("slot") or {}
            draft["slot"] = {"date": it.day.isoformat() if it.day else old.get("date"), "slot": it.slot or old.get("slot")}

        ask = None
        if "address" in draft:
            ask, awaiting = await self._check_address(lang, draft["address"])
            if ask:
                draft["awaiting"] = awaiting
            else:
                want["address"] = draft.pop("address")
        if "slot" in draft and not ask:
            ask = self._check_slot(lang, draft["slot"], today, note)
            if not ask:
                want["reattempt"] = draft.pop("slot")
        if it.agrees and not ask and want and want == c["pending"]:
            return note + await self._commit(c)  # "yes, tomorrow morning" repeats what we proposed
        await self._set(c, draft=draft, pending=want or None)
        return [" ".join(note + [ask or self._confirm_text(c)])]

    async def _check_address(self, lang, a):
        """Returns (question, field) for the first problem, or (None, None) if the address is complete."""
        pin = a.get("pincode")
        if pin and not re.fullmatch(r"[1-9]\d{5}", pin):
            a.pop("pincode")
            return say(lang, "bad_pincode", pin=pin), "pincode"
        if pin and a.get("checked") != pin:
            try:
                ok = await self.tms.pincode_ok(pin)
            except TmsUnavailable:
                ok = True  # the TMS checks again on the write itself
            if not ok:
                a.pop("pincode")
                return say(lang, "unserviceable", pin=pin), "pincode"
            a["checked"] = pin
        for f in ("line1", "landmark", "pincode"):
            if not a.get(f):
                return say(lang, "ask_" + f), f
        return None, None

    def _check_slot(self, lang, s, today, note):
        """Returns a question, or None when the day and slot can be booked. May move a Sunday to a working day."""
        last = today + timedelta(days=3)
        shown_last = day_text(lang, last if last.weekday() != 6 else last - timedelta(days=1))
        if not s.get("date"):
            return say(lang, "ask_day", last=shown_last)
        d = date.fromisoformat(s["date"])
        if not today <= d <= last:
            s["date"] = None
            return say(lang, "window", last=shown_last)
        if d.weekday() == 6:
            d += timedelta(days=1) if d < last else timedelta(days=-1)
            s["date"] = d.isoformat()
            note.append(say(lang, "sunday"))  # the confirmation names the new day, so the customer decides
        if d == today and clock.now().hour >= SLOT_ENDS.get(s.get("slot") or "evening"):
            s["date" if not s.get("slot") or s["slot"] == "evening" else "slot"] = None
            note.append(say(lang, "slot_passed"))
            if not s.get("date"):
                return say(lang, "ask_day", last=shown_last)
        if not s.get("slot"):
            return say(lang, "ask_slot", day=day_text(lang, d))
        return None

    def _confirm_text(self, c):
        lang, p, parts = c["lang"], c["pending"], []
        if "address" in p:
            a = p["address"]
            parts.append(say(lang, "c_address", line1=a["line1"], landmark=a["landmark"], pin=a["pincode"]))
        if "prepaid" in p:
            parts.append(say(lang, "c_prepaid"))
        if "reattempt" in p:
            r = p["reattempt"]
            parts.append(say(lang, "c_reattempt", day=day_text(lang, date.fromisoformat(r["date"])), slot=SLOTS[lang][r["slot"]]))
        if "rto" in p:
            parts.append(say(lang, "c_rto"))
        return say(lang, "confirm", what=say(lang, "and").join(parts))

    # --- Acting on a confirmed decision -----------------------------------------------------------
    async def _commit(self, c):
        lang, p, no = c["lang"], c["pending"], c["decision_no"] + 1
        # Only one request can claim this decision, so a "yes" delivered twice cannot book twice.
        claimed = await self.db.run(
            "UPDATE conversations SET decision_no = ?, pending = NULL WHERE id = ? AND decision_no = ? AND pending IS NOT NULL",
            no, c["id"], no - 1)
        if not claimed:
            return []
        c.update(decision_no=no, pending=None)
        await self._event(c, "customer_confirmed", decision=no, actions=sorted(p))
        # A day confirmed before midnight may no longer be valid.
        if "reattempt" in p and p["reattempt"]["date"] < clock.now().date().isoformat():
            return [say(lang, "slot_passed") + " " + say(lang, "offer_slot")]
        said = []
        steps = [(name, action, self._body(c, name, p[name])) for name, action in (
            ("address", "address"), ("prepaid", "payment-mode"), ("reattempt", "reattempt"), ("rto", "rto")) if name in p]
        for i, (name, action, body) in enumerate(steps):
            try:
                result = await self._write(c, action, body, f"{c['id']}-{no}-{action}")
            except TmsRejected as e:
                return said + await self._to_ops(c, f"TMS rejected {action}: {e.code}")
            except TmsUnavailable:
                for _, later, later_body in steps[i + 1:]:  # the customer confirmed these too, so they are retried as well
                    await self._save_write(c, later, later_body, f"{c['id']}-{no}-{later}", "unknown")
                await self._set(c, status="ops")
                await self._event(c, "handed_to_ops", why=f"TMS down during {action}; will retry with the same key")
                return said + [say(lang, "delay")]
            outcome = {"address": "address_update"}.get(name, name)
            await self._set(c, outcome=outcome, status="resolved", resolved_at=clock.iso(), draft={})
            if name == "address":
                await self._set(c, customer={**c["customer"], "address": body})
            values = {"link": result.get("payment_link") or ""}
            if name == "reattempt":
                values = {"day": day_text(lang, date.fromisoformat(body["date"])), "slot": SLOTS[lang][body["slot"]]}
            said.append(say(lang, "d_" + name, **values))
        if "reattempt" not in p and "rto" not in p:
            said.append(say(lang, "offer_slot"))  # the parcel still needs a delivery day
        return said

    def _body(self, c, name, v):
        if name == "reattempt":
            return {"date": v["date"], "slot": v["slot"], "note": "Confirmed by customer on chat"}
        if name == "address":
            city = CITY_BY_PIN.get(v["pincode"][:3]) or c["customer"]["address"].get("city") or ""
            return {"line1": v["line1"], "landmark": v["landmark"], "city": city, "pincode": v["pincode"]}
        return {"mode": "prepaid"} if name == "prepaid" else v

    async def _save_write(self, c, action, body, key, status):
        await self.db.run(
            "INSERT OR IGNORE INTO writes (idem_key, conversation_id, awb, action, body, status, at) VALUES (?,?,?,?,?,?,?)",
            key, c["id"], c["awb"], action, json.dumps(body, ensure_ascii=False), status, clock.iso())

    async def _write(self, c, action, body, key):
        """Save the idempotency key, write, and if no answer came back, read the shipment to find out."""
        await self._save_write(c, action, body, key, "sending")
        try:
            before = await self.tms.shipment(c["awb"])
            if already_applied(before, action, body):
                result, how = before, "already in place"
            elif action == "reattempt" and str(before.get("status", "")).startswith("RTO"):
                raise TmsRejected(409, "ALREADY_RTO", "shipment is being returned")
            elif before.get("opted_out") and action != "opt-out":
                raise TmsRejected(409, "OPTED_OUT", "customer has opted out")
            else:
                result, how = await self.tms.write(c["awb"], action, body, key), "written"
        except TmsRejected as e:
            await self.db.run("UPDATE writes SET status = 'rejected', error = ? WHERE idem_key = ?", e.code, key)
            await self._event(c, "tms_rejected", action=action, code=e.code)
            raise
        except TmsUnavailable as e:
            try:
                after = await self.tms.shipment(c["awb"])
            except (TmsUnavailable, TmsRejected):
                after = {}
            if not already_applied(after, action, body):
                await self.db.run("UPDATE writes SET status = 'unknown', error = ? WHERE idem_key = ?", str(e), key)
                await self._event(c, "tms_unknown", action=action)
                raise
            result, how = after, "response lost, verified by reading the shipment"
        await self.db.run("UPDATE writes SET status = 'done', error = NULL WHERE idem_key = ?", key)
        detail = {k: v for k, v in body.items() if k not in ("line1", "landmark", "note")}
        await self._event(c, "tms_updated", action=action, how=how, **detail)
        return result

    async def _opt_out(self, c):
        # Block locally first: even if the TMS is down, we never message this customer again.
        await self._set(c, status="opted_out", outcome="opt_out", pending=None, draft={}, resolved_at=clock.iso())
        await self._event(c, "opted_out")
        try:
            await self._write(c, "opt-out", {}, f"{c['id']}-opt-out")
        except (TmsRejected, TmsUnavailable):
            pass  # saved as unknown, retried by retry_unknown
        return [say(c["lang"], "opt_out")]

    async def _to_ops(self, c, why, message="handoff"):
        await self._set(c, status="ops", pending=None)
        await self._event(c, "handed_to_ops", why=why)
        return [say(c["lang"], message)]

    # --- Scheduled work ---------------------------------------------------------------------------
    async def remind_or_escalate(self, conv_id):
        """One reminder for a silent customer, then the ops team."""
        c = await self.load(conv_id)
        if c["status"] not in ("waiting", "active"):
            return []
        if c["reminded"]:
            await self._set(c, status="ops")
            await self._event(c, "handed_to_ops", why="no reply after one reminder")
            return []
        # Claimed in the database so two overlapping runs cannot send two reminders.
        if not await self.db.run("UPDATE conversations SET reminded = 1 WHERE id = ? AND reminded = 0", c["id"]):
            return []
        await self._event(c, "reminder_sent")
        return await self._send(c, [say(c["lang"], "reminder", brand=c["brand"], awb=c["awb"])])

    async def retry_unknown(self, row):
        """Finish a write that never got an answer, using its original key."""
        # Only one run can claim it, so the chat's own retry and the cron job cannot both message the customer.
        if not await self.db.run("UPDATE writes SET status = 'sending' WHERE idem_key = ? AND status = 'unknown'", row["idem_key"]):
            return False
        c = await self.load(row["conversation_id"])
        if c["status"] == "opted_out" and row["action"] != "opt-out":  # they said STOP while this was waiting
            await self.db.run("UPDATE writes SET status = 'rejected', error = 'OPTED_OUT' WHERE idem_key = ?", row["idem_key"])
            await self._event(c, "tms_rejected", action=row["action"], code="OPTED_OUT")
            return False
        try:
            await self._write(c, row["action"], json.loads(row["body"]), row["idem_key"])
        except (TmsRejected, TmsUnavailable):
            return False
        if row["action"] != "opt-out":
            await self._finish(c, row["action"], json.loads(row["body"]), {})
        return True

    async def _finish(self, c, action, body, result):
        """Records an outcome that did not come straight from the chat, and tells the customer."""
        name = {"payment-mode": "prepaid"}.get(action, action)
        await self._set(c, outcome={"address": "address_update"}.get(name, name), status="resolved", resolved_at=clock.iso(), pending=None, draft={})
        if name == "prepaid" and not result.get("payment_link"):
            result = await self.tms.shipment(c["awb"])
        values = {"link": result.get("payment_link") or ""}
        if name == "reattempt":
            values = {"day": day_text(c["lang"], date.fromisoformat(body["date"])), "slot": SLOTS[c["lang"]][body["slot"]]}
        await self._send(c, [say(c["lang"], "d_" + name, **values)])

    # --- The ops team -----------------------------------------------------------------------------
    async def _ops_can_act(self, conv_id):
        c = await self.load(conv_id)
        if c["status"] == "opted_out":
            raise ValueError("This customer said STOP. We must not contact them again.")
        return c

    async def set_by_ops(self, conv_id, step, user):
        c = await self._ops_can_act(conv_id)
        status = {"takeover": "ops", "release": "active", "resolve": "resolved"}[step]
        await self._set(c, status=status, resolved_at=clock.iso() if step == "resolve" else c["resolved_at"])
        await self._event(c, "ops_" + step, by=user)

    async def say_as_ops(self, conv_id, text, user):
        c = await self._ops_can_act(conv_id)
        if c["status"] != "ops":
            await self.set_by_ops(conv_id, "takeover", user)  # writing to the customer takes over the chat
        await self._send(c, [text], "ops")

    async def act_as_ops(self, conv_id, action, body, user):
        c = await self._ops_can_act(conv_id)
        no = c["decision_no"] + 1
        if not await self.db.run("UPDATE conversations SET decision_no = ?, pending = NULL WHERE id = ? AND decision_no = ?", no, c["id"], no - 1):
            raise ValueError("The conversation just changed. Please look again.")
        await self._event(c, "ops_action", by=user, action=action)
        if action == "reattempt":
            body = {**body, "note": "Booked by ops desk"}
        await self._finish(c, action, body, await self._write(c, action, body, f"{c['id']}-{no}-{action}"))
