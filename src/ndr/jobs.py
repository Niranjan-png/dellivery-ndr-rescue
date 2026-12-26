"""Background work, started every 2 minutes by the Worker's cron: poll NDRs, remind, retry unfinished writes."""
import json
from datetime import timedelta

from . import clock
from .agent import Agent
from .store import one
from .tms import Tms, TmsRejected, TmsUnavailable

PAGES_PER_RUN = 3  # keeps most of the 30 calls a minute free for customers who are chatting


async def get_setting(db, name):
    row = await one(db, "SELECT value FROM settings WHERE name = ?", name)
    return row["value"] if row else None


async def set_setting(db, name, value):
    await db.run("INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value", name, str(value))


async def live_key(s):
    """The TMS key for our own shipments: from the environment, or a sandbox key created once and kept."""
    key = s.tms_key or await get_setting(s.db, "tms_key")
    if not key:
        status, _, text = await s.send("POST", s.tms_url + "/v1/sandbox/tenants", {}, {"name": "ndr-rescue"})
        if status >= 400:
            raise TmsUnavailable(f"sandbox key creation returned {status}")
        # If two runs race, both end up using the first key saved.
        await s.db.run("INSERT OR IGNORE INTO settings (name, value) VALUES ('tms_key', ?)", json.loads(text)["api_key"])
        key = await get_setting(s.db, "tms_key")
    return key


async def poll(s, agent):
    """Reads the next few pages of open NDRs and contacts customers we have not contacted yet."""
    page, started = int(await get_setting(s.db, "next_page") or 1), 0
    room = s.contact_limit - (await one(s.db, "SELECT COUNT(*) AS n FROM conversations WHERE mode = 'live'"))["n"]
    for _ in range(PAGES_PER_RUN):
        if room <= 0:
            break
        res = await agent.tms.ndr_page(page)
        awbs = [n["awb"] for n in res["data"]]
        known = {r["awb"] for r in await s.db.all(
            f"SELECT awb FROM conversations WHERE tenant = ? AND awb IN ({','.join('?' * len(awbs))})", agent.tms.tenant, *awbs)} if awbs else set()
        for ndr in res["data"]:
            if ndr["awb"] not in known and room > 0:
                await agent.start(ndr, "live")
                started, room = started + 1, room - 1
        page = res["next_page"] or 1  # after the last page, start again to find new failures
        await set_setting(s.db, "next_page", page)
        if page == 1:
            break
    return started


async def remind(s, agent):
    """Silent customers get one reminder, then go to the ops team."""
    before = clock.iso(clock.now() - timedelta(minutes=s.remind_minutes))
    rows = await s.db.all(
        "SELECT id FROM conversations WHERE mode IN ('live', 'test') AND status IN ('waiting', 'active') AND last_out_at < ? "
        "AND (last_in_at IS NULL OR last_in_at <= last_out_at) ORDER BY last_out_at LIMIT 40", before)
    for r in rows:
        await agent.remind_or_escalate(r["id"])
    return len(rows)


async def retry_writes(s, make_agent, own_key, conv_id=None):
    """Finishes writes that got no answer: all of them (cron), or one conversation's (right after its reply)."""
    rows = await s.db.all("SELECT w.*, c.tms_key FROM writes w JOIN conversations c ON c.id = w.conversation_id "
                          "WHERE w.status = 'unknown' AND w.conversation_id = COALESCE(?, w.conversation_id) ORDER BY w.at, w.rowid LIMIT 5", conv_id)
    done = 0
    for r in rows:
        done += await make_agent(r["tms_key"] or own_key).retry_unknown(r)
    return done


async def run_all(s, make_agent):
    """Each job runs even if another fails, for example while the TMS is down."""
    out = {}
    try:
        key = await live_key(s)
    except Exception as e:
        key, out["tms_key"] = "", f"{type(e).__name__}: {e}"
    agent = make_agent(key)
    for name, job in (("reminded", lambda: remind(s, agent)), ("retried", lambda: retry_writes(s, make_agent, key)),
                      ("started", lambda: poll(s, agent))):
        if name == "started" and not key:
            continue
        try:
            out[name] = await job()
        except (TmsUnavailable, TmsRejected) as e:
            out[name] = f"{type(e).__name__}: {e}"
    await set_setting(s.db, "last_run", json.dumps({"at": clock.iso(), **out}))
    return out
