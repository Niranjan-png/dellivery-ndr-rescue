"""Voice calls in the browser, started by the ops team for customers who do not reply.
A call is a spoken front end to the same conversation: agent.py still decides, confirms and writes.
Its state is the latest call event, so it needs no table of its own.

Audio cannot be masked. So a call never asks for an address or reads one out; the customer types it in the chat."""
from datetime import timedelta

from fastapi import BackgroundTasks, Depends, HTTPException, Request

from . import clock, jobs
from .replies import say
from .store import one
from .voice import Voice

RING_SECONDS, CALL_SECONDS = 60, 300
CALLS_PER_DAY = 25           # protects the free speech credit
MAX_AUDIO = 1_000_000        # bytes; one spoken turn is about 60 kB
KINDS = "('call_started', 'call_answered', 'call_ended')"


async def call_state(db, conv_id):
    """ringing, active or None."""
    e = await one(db, f"SELECT kind, at FROM events WHERE conversation_id = ? AND kind IN {KINDS} ORDER BY id DESC LIMIT 1", conv_id)
    fresh = lambda seconds: e["at"] > clock.iso(clock.now() - timedelta(seconds=seconds))
    if e and e["kind"] == "call_started" and fresh(RING_SECONDS):
        return "ringing"
    return "active" if e and e["kind"] == "call_answered" and fresh(CALL_SECONDS) else None


def about_address(c):
    return ("address" in c["draft"] or "address" in (c["pending"] or {}) or c["draft"].get("awaiting") in ("line1", "landmark", "pincode")
            or c["reason"] == "ADDRESS_ISSUE" and not c["outcome"] and not c["pending"] and not c["draft"])


async def finish(agent, c, why):
    await agent._event(c, "call_ended", why=why)
    if c["status"] == "active" and not about_address(c):
        await agent._to_ops(c, "the call ended without a decision")


async def expire(s, make_agent):
    """Closes calls nobody answered, or that were cut off. Run by the cron job."""
    rows = await s.db.all(f"SELECT conversation_id AS id, kind, at FROM events WHERE id IN "
                          f"(SELECT MAX(id) FROM events WHERE kind IN {KINDS} GROUP BY conversation_id) AND kind != 'call_ended'")
    for r in rows:
        if await call_state(s.db, r["id"]) is None:
            agent = make_agent("")
            c = await agent.load(r["id"])
            if r["kind"] == "call_started":
                await agent._event(c, "call_ended", why="no answer")
            else:
                await finish(agent, c, "cut off")
    return len(rows)


def add_call_routes(app, settings, find, agent_of, agent_for, ops_user, detail):
    def voice(s):
        return Voice(s.sarvam_key, s.db, s.send, s.upload)

    async def in_state(s, conv_id, state):
        c = await find(s, conv_id, ("live", "test"))
        if await call_state(s.db, conv_id) != state:
            raise HTTPException(409, "This call has ended.")
        return c

    @app.post("/api/ops/conversations/{conv_id}/call/start")
    async def start(conv_id: str, s=Depends(settings), user=Depends(ops_user)):
        c = await find(s, conv_id, ("live", "test"))
        if c["status"] == "opted_out":
            raise HTTPException(409, "This customer said STOP. We must not contact them again.")
        if c["outcome"]:
            raise HTTPException(409, "This customer has already decided, so there is no need to call.")
        if not s.sarvam_key:
            raise HTTPException(503, "Voice calls are not set up on this server.")
        if await call_state(s.db, conv_id):
            raise HTTPException(409, "A call is already going on.")
        today = await one(s.db, "SELECT COUNT(*) AS n FROM events WHERE kind = 'call_started' AND at > ?", clock.iso(clock.now() - timedelta(days=1)))
        if today["n"] >= CALLS_PER_DAY:
            raise HTTPException(429, f"The limit of {CALLS_PER_DAY} calls a day is reached.")
        await (await agent_of(s, c))._event(c, "call_started", by=user)
        return await detail(s, conv_id)

    @app.post("/api/call/{conv_id}/answer")
    async def answer(conv_id: str, s=Depends(settings)):
        c = await in_state(s, conv_id, "ringing")
        agent = await agent_of(s, c)
        await agent._event(c, "call_answered")
        address = about_address(c)
        await agent._set(c, status="active", last_in_at=clock.iso())
        text = say(c["lang"], "call_hello", brand=c["brand"]) + " " + (say(c["lang"], "call_address") if address else
                                                                       agent._open_question(c) + " " + say(c["lang"], "call_stop"))
        await agent._send(c, [text])
        if address:
            await finish(agent, c, "asked to type the address in the chat")
        return {"heard": "", "texts": [text], "audio": await voice(s).speak(c, text), "lang": c["lang"], "ended": address}

    @app.post("/api/call/{conv_id}/turn")
    async def turn(conv_id: str, request: Request, tasks: BackgroundTasks, seconds: float = 0, s=Depends(settings)):
        """One spoken message: audio in, the agent's spoken answer out."""
        c = await in_state(s, conv_id, "active")
        if int(request.headers.get("content-length") or 0) > MAX_AUDIO:
            raise HTTPException(413, "That recording is too long.")
        audio = await request.body()
        if len(audio) > MAX_AUDIO:
            raise HTTPException(413, "That recording is too long.")
        v = voice(s)
        heard = await v.hear(c, audio, request.headers.get("content-type") or "audio/webm", min(max(seconds, 0), 30)) if audio else ""
        if heard is None:
            raise HTTPException(503, "We cannot hear you right now. Please use the chat.")
        if not heard:
            text = say(c["lang"], "call_again")
            return {"heard": "", "texts": [text], "audio": await v.speak(c, text), "lang": c["lang"], "ended": False}

        key = c["tms_key"] or (await agent_of(s, c)).tms.key
        agent = agent_for(s, key, s.chat_seconds)
        texts = await agent.handle(conv_id, heard[:2000])
        tasks.add_task(jobs.retry_writes, s, lambda k: agent_for(s, k), key, conv_id)
        c = await agent.load(conv_id)
        address = about_address(c)
        ended = address or c["status"] in ("opted_out", "ops", "closed") or c["outcome"] in ("reattempt", "rto") and not c["pending"]
        spoken = " ".join(texts)
        if address:
            spoken = say(c["lang"], "call_address")
            texts = texts + await agent._send(c, [spoken])
        elif "https://" in spoken:
            spoken = " ".join([*texts[:1], say(c["lang"], "call_link"), *texts[1:]])
        if ended:
            await finish(agent, c, "asked to type the address in the chat" if address else "finished")
        return {"heard": heard, "texts": texts, "audio": await v.speak(c, spoken) if spoken else None, "lang": c["lang"], "ended": bool(ended)}

    @app.post("/api/call/{conv_id}/end")
    async def end(conv_id: str, declined: bool = False, s=Depends(settings)):
        c = await find(s, conv_id, ("live", "test"))
        state = await call_state(s.db, conv_id)
        agent = await agent_of(s, c)
        if state == "ringing":
            await agent._event(c, "call_ended", why="declined" if declined else "no answer")
        elif state == "active":
            await finish(agent, c, "customer hung up")
        return {"ok": True}
