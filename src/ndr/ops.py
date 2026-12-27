"""API for the ops console, the customer chat page and the scheduled jobs."""
import asyncio
import json
from datetime import date as Date
from statistics import median
from typing import Literal

from fastapi import BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import auth, calls, clock, http, jobs
from .agent import REASONS, Agent
from .store import one
from .tms import Tms, TmsRejected, TmsUnavailable

RESCUED = ("reattempt", "address_update", "prepaid")
# Every conversation is in exactly one group, so the parts of the results strip add up.
GROUP = ("CASE WHEN status = 'opted_out' THEN 'stopped' WHEN status = 'ops' THEN 'team' "
         "WHEN outcome IN ('reattempt', 'address_update', 'prepaid') THEN 'rescued' WHEN outcome = 'rto' THEN 'returned' ELSE 'open' END")
Mode = Literal["live", "test", "eval"]


class LoginIn(BaseModel):
    username: str = Field(max_length=50)
    password: str = Field(max_length=200)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ActionIn(BaseModel):
    action: Literal["reattempt", "rto"]
    date: Date | None = None
    slot: Literal["morning", "afternoon", "evening"] | None = None


class TestIn(BaseModel):
    reason_code: Literal["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"]
    language: Literal["en", "hinglish", "hi", "ta"]
    customer_name: str = Field(default="Asha Rao", min_length=1, max_length=60)


def add_routes(app, settings, agent_for):
    running = asyncio.Lock()

    def ops_user(authorization: str = Header(default=""), s=Depends(settings)):
        user = auth.read_token(s.secret, authorization.removeprefix("Bearer "))
        if not user:
            raise HTTPException(401, "Please log in")
        return user

    async def find(s, conv_id, modes=("live", "test", "eval")):
        c = await Agent(s.db, None).load(conv_id)
        if not c or c["mode"] not in modes:
            raise HTTPException(404, "No such conversation")
        return c

    async def agent_of(s, c):
        return agent_for(s, c["tms_key"] or await own_key(s))

    async def own_key(s):
        try:
            return await jobs.live_key(s)
        except (TmsUnavailable, http.NetworkError):
            raise HTTPException(503, "The TMS sandbox is not giving out keys right now")

    # --- Scheduled jobs ---
    @app.post("/api/internal/tick")
    async def tick(tasks: BackgroundTasks, x_gateway_secret: str = Header(default=""), s=Depends(settings)):
        if not auth.same(x_gateway_secret, s.secret):
            raise HTTPException(404)

        async def work():
            if not running.locked():  # a slow run must not overlap the next one
                async with running:
                    await calls.expire(s, lambda key: agent_for(s, key))
                    await jobs.run_all(s, lambda key: agent_for(s, key))
        tasks.add_task(work)
        return {"started": not running.locked()}

    # --- Customer chat page. The random conversation id in the link is the customer's key. ---
    async def chat_view(s, c):
        rows = await s.db.all("SELECT id, sender, text, at FROM messages WHERE conversation_id = ? ORDER BY id", c["id"])
        return {"brand": c["brand"], "awb": c["awb"], "lang": c["lang"], "opted_out": c["status"] == "opted_out", "messages": rows,
                "call": await calls.call_state(s.db, c["id"])}

    @app.get("/api/chat/{conv_id}")
    async def chat(conv_id: str, s=Depends(settings)):
        return await chat_view(s, await find(s, conv_id, ("live", "test")))

    @app.post("/api/chat/{conv_id}/messages")
    async def chat_send(conv_id: str, body: TextIn, tasks: BackgroundTasks, s=Depends(settings)):
        c = await find(s, conv_id, ("live", "test"))
        key = c["tms_key"] or await own_key(s)
        await agent_for(s, key, s.chat_seconds).handle(conv_id, body.text)
        # If the TMS was too slow, finish the change after this reply has been sent.
        tasks.add_task(jobs.retry_writes, s, lambda k: agent_for(s, k), key, conv_id)
        return await chat_view(s, await find(s, conv_id))

    # --- Ops console ---
    @app.post("/api/ops/login")
    async def login(body: LoginIn, s=Depends(settings)):
        username = body.username.strip()  # phone keyboards add a space after a suggested word
        if not (auth.same(username, s.ops_user) and auth.same(body.password, s.ops_password)):
            await asyncio.sleep(0.5)  # slows down guessing
            raise HTTPException(401, "Wrong user name or password")
        return {"token": auth.make_token(s.secret, username), "user": username}

    @app.get("/api/ops/conversations")
    async def conversations(s=Depends(settings), user=Depends(ops_user), mode: Mode | None = None, status: str = "", reason: str = "",
                            lang: str = "", group: str = "", q: str = "", page: int = 1):
        where, args = ["1 = 1"], []
        for col, value in (("mode", mode), ("status", status), ("reason", reason), ("lang", lang)):
            if value:
                where.append(f"c.{col} = ?")
                args.append(value)
        if group:
            where.append(f"{GROUP} = ? AND c.last_out_at IS NOT NULL")
            args.append(group)
        if mode is None:
            where.append("c.mode IN ('live', 'test')")
        if q.strip():
            where.append("(instr(lower(c.awb), ?) OR instr(lower(json_extract(c.customer, '$.name')), ?) OR instr(lower(c.brand), ?))")
            args += [q.strip().lower()] * 3
        cond, size = " AND ".join(where), 50
        total = (await one(s.db, f"SELECT COUNT(*) AS n FROM conversations c WHERE {cond}", *args))["n"]
        # People waiting for the team come first, then the most recent activity.
        rows = await s.db.all(
            "SELECT c.id, c.awb, c.mode, c.brand, c.reason, c.lang, c.status, c.outcome, c.reminded, c.created_at, "
            "json_extract(c.customer, '$.name') AS name, COALESCE(c.last_in_at, c.last_out_at, c.created_at) AS active_at, "
            "(SELECT sender || ': ' || text FROM messages m WHERE m.conversation_id = c.id ORDER BY m.id DESC LIMIT 1) AS last_message "
            f"FROM conversations c WHERE {cond} ORDER BY c.status = 'ops' DESC, active_at DESC, c.id LIMIT ? OFFSET ?",
            *args, size, (max(page, 1) - 1) * size)
        return {"rows": rows, "total": total, "page": page, "pages": max(1, -(-total // size))}

    async def detail(s, conv_id):
        c = await find(s, conv_id)
        messages = await s.db.all("SELECT id, sender, text, at FROM messages WHERE conversation_id = ? ORDER BY id", conv_id)
        events = await s.db.all("SELECT id, kind, detail, at FROM events WHERE conversation_id = ? ORDER BY id", conv_id)
        for e in events:
            e["detail"] = json.loads(e["detail"])
        keep = ("id", "awb", "mode", "brand", "reason", "lang", "status", "outcome", "reminded", "created_at", "resolved_at", "pending")
        phone = c["customer"].get("phone") or ""
        return {**{k: c[k] for k in keep}, "name": c["customer"].get("name"), "phone": "••••••" + phone[-4:] if phone else "",
                "address": c["customer"].get("address"), "messages": messages, "events": events,
                "call": await calls.call_state(s.db, conv_id)}

    @app.get("/api/ops/conversations/{conv_id}")
    async def conversation(conv_id: str, s=Depends(settings), user=Depends(ops_user)):
        return await detail(s, conv_id)

    @app.get("/api/ops/conversations/{conv_id}/shipment")
    async def shipment(conv_id: str, s=Depends(settings), user=Depends(ops_user)):
        c = await find(s, conv_id)
        try:
            return await (await agent_of(s, c)).tms.shipment(c["awb"])
        except (TmsUnavailable, TmsRejected) as e:
            raise HTTPException(502, f"The TMS did not answer: {e}")

    @app.post("/api/ops/conversations/{conv_id}/{step}")
    async def step(conv_id: str, step: Literal["takeover", "release", "resolve"], s=Depends(settings), user=Depends(ops_user)):
        await find(s, conv_id)
        try:
            await Agent(s.db, None).set_by_ops(conv_id, step, user)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return await detail(s, conv_id)

    @app.post("/api/ops/conversations/{conv_id}/say/message")
    async def ops_say(conv_id: str, body: TextIn, s=Depends(settings), user=Depends(ops_user)):
        await find(s, conv_id)
        try:
            await Agent(s.db, None).say_as_ops(conv_id, body.text, user)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return await detail(s, conv_id)

    @app.post("/api/ops/conversations/{conv_id}/act/tms")
    async def ops_act(conv_id: str, body: ActionIn, s=Depends(settings), user=Depends(ops_user)):
        c = await find(s, conv_id)
        if body.action == "reattempt" and not (body.date and body.slot):
            raise HTTPException(422, "Choose a day and a time")
        want = {"date": body.date.isoformat(), "slot": body.slot} if body.action == "reattempt" else {"reason": "Confirmed by ops desk"}
        try:
            await (await agent_of(s, c)).act_as_ops(conv_id, body.action, want, user)
        except ValueError as e:
            raise HTTPException(409, str(e))
        except TmsRejected as e:
            raise HTTPException(422, f"The TMS refused this: {e.code}")
        except TmsUnavailable:
            raise HTTPException(502, "The TMS did not answer. We will retry this automatically with the same key.")
        return await detail(s, conv_id)

    @app.get("/api/ops/metrics")
    async def metrics(s=Depends(settings), user=Depends(ops_user), mode: Mode | None = None):
        cond, args = ("mode = ?", [mode]) if mode else ("mode IN ('live', 'test')", [])
        rows = await s.db.all(f"SELECT reason, status, outcome, {GROUP} AS grp, last_in_at IS NOT NULL AS replied, "
                              "(julianday(resolved_at) - julianday(created_at)) * 1440 AS minutes, COUNT(*) AS n "
                              f"FROM conversations WHERE {cond} AND last_out_at IS NOT NULL GROUP BY 1, 2, 3, 4, 5, 6", *args)
        cost = (await one(s.db, "SELECT COALESCE(SUM(json_extract(e.detail, '$.rupees')), 0) AS r FROM events e "
                                f"JOIN conversations c ON c.id = e.conversation_id WHERE e.kind IN ('llm_used', 'voice_used') AND c.{cond}", *args))["r"]

        def count(test):
            return sum(r["n"] for r in rows if test(r))
        contacted, rescued = count(lambda r: True), count(lambda r: r["outcome"] in RESCUED)
        times = [r["minutes"] for r in rows if r["minutes"] is not None and r["outcome"] in (*RESCUED, "rto") for _ in range(r["n"])]
        last = await jobs.get_setting(s.db, "last_run")
        return {
            "contacted": contacted, "replied": count(lambda r: r["replied"]), "rescued": rescued,
            "resolved": count(lambda r: r["outcome"] in (*RESCUED, "rto")), "returned": count(lambda r: r["outcome"] == "rto"),
            "groups": {g: count(lambda r: r["grp"] == g) for g in ("rescued", "returned", "team", "open", "stopped")},
            "rescued_pct": round(100 * rescued / contacted, 1) if contacted else None,
            "median_minutes": round(median(times), 1) if times else None,
            "llm_rupees": round(cost, 4), "rupees_per_rescue": round(cost / rescued, 4) if rescued else None,
            "by_reason": [{"reason": x, "contacted": count(lambda r: r["reason"] == x),
                           "rescued": count(lambda r: r["reason"] == x and r["outcome"] in RESCUED)} for x in sorted(REASONS)],
            "last_run": json.loads(last) if last else None}

    calls.add_call_routes(app, settings, find, agent_of, agent_for, ops_user, detail)

    # --- Trying it out ---
    async def new_test(s, key, body):
        agent = agent_for(s, key)
        try:
            ndr = await agent.tms.call("POST", "/v1/sandbox/ndr", body.model_dump())
            return agent, (await agent.start(ndr, "test"))[0]
        except (TmsUnavailable, TmsRejected) as e:
            raise HTTPException(502, f"The TMS could not create a test shipment: {e}")

    @app.post("/api/ops/test-shipment")
    async def test_shipment(body: TestIn, s=Depends(settings), user=Depends(ops_user)):
        return {"id": (await new_test(s, await own_key(s), body))[1]["id"]}

    @app.post("/api/ops/lost-response-demo")
    async def lost_response(s=Depends(settings), user=Depends(ops_user)):
        """Books a slot while hiding the TMS's first answer, then shows that only one booking exists."""
        key = await own_key(s)
        agent, c = await new_test(s, key, TestIn(reason_code="CUSTOMER_NOT_REACHABLE", language="en", customer_name="Failure Demo"))
        log, real = [], s.send

        async def send(method, url, headers=None, body=None, timeout=10):
            res = await real(method, url, headers, body, timeout)
            if url.endswith("/reattempt"):
                hide = res[0] < 400 and not any(x["hidden"] for x in log)
                log.append({"key": headers["Idempotency-Key"], "status": res[0], "hidden": hide})
                if hide:
                    raise http.NetworkError("answer hidden for the demo")
            return res
        agent.tms = Tms(key, s.db, s.tms_url, send)
        await agent.handle(c["id"], "tomorrow morning")
        await agent.handle(c["id"], "yes")
        try:
            timeline = (await agent.tms.shipment(c["awb"]))["timeline"]
        except (TmsUnavailable, TmsRejected) as e:
            raise HTTPException(502, f"The TMS did not answer: {e}")
        return {"id": c["id"], "awb": c["awb"], "attempts": log, "bookings": sum(e["event"] == "REATTEMPT_SCHEDULED" for e in timeline)}
