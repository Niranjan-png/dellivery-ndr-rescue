import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from ndr import auth, clock, jobs
from ndr.api import Settings, create_app


@pytest.fixture
def site(world):
    s = Settings(db=world.db, send=world.fake.send, secret="s3", ops_password="pw", eval_enabled=True)
    c = TestClient(create_app(lambda request: s))
    token = c.post("/api/ops/login", json={"username": "ops", "password": "pw"}).json()["token"]
    c.headers["Authorization"] = "Bearer " + token
    c.world, c.settings = world, s
    c.new = lambda reason="CUSTOMER_NOT_REACHABLE", lang="en": c.post("/api/ops/test-shipment", json={"reason_code": reason, "language": lang}).json()["id"]
    c.tick = lambda: c.post("/api/internal/tick", headers={"X-Gateway-Secret": "s3"})
    return c


def test_login_is_required(site):
    for path in ("conversations", "metrics", "conversations/x", "conversations/x/shipment"):
        assert site.get("/api/ops/" + path, headers={"Authorization": "Bearer forged.token"}).status_code == 401
    assert site.post("/api/ops/login", json={"username": "ops", "password": "no"}).status_code == 401
    assert site.post("/api/ops/login", json={"username": " ops ", "password": "pw"}).json()["user"] == "ops"
    assert auth.read_token("other", auth.make_token("s3", "ops")) is None
    assert site.post("/api/internal/tick").status_code == 404


def test_chat_then_console_shows_why(site):
    i = site.new()
    site.post(f"/api/chat/{i}/messages", json={"text": "tomorrow morning"})
    chat = site.post(f"/api/chat/{i}/messages", json={"text": "yes"}).json()
    assert "booked" in chat["messages"][-1]["text"] and "phone" not in chat
    d = site.get(f"/api/ops/conversations/{i}").json()
    assert [e["kind"] for e in d["events"]] == ["ndr_received", "understood", "understood", "customer_confirmed", "tms_updated"]
    m = site.get("/api/ops/metrics").json()
    assert (m["contacted"], m["rescued"], m["rescued_pct"]) == (1, 1, 100.0)
    assert m["groups"] == {"rescued": 1, "returned": 0, "team": 0, "open": 0, "stopped": 0}
    assert site.get("/api/ops/conversations?group=rescued").json()["total"] == 1
    assert site.get("/api/ops/conversations?group=returned").json()["total"] == 0
    assert site.get(f"/api/ops/conversations/{i}/shipment").json()["status"] == "REATTEMPT_SCHEDULED"


def test_takeover_silences_the_agent_until_release(site):
    i = site.new()
    d = site.post(f"/api/ops/conversations/{i}/say/message", json={"text": "Hi, Fatima here"}).json()
    assert d["status"] == "ops" and d["messages"][-1]["sender"] == "ops"
    n = len(site.post(f"/api/chat/{i}/messages", json={"text": "tomorrow morning"}).json()["messages"])
    assert n == 3  # hello, ops, customer: no agent reply
    d = site.post(f"/api/ops/conversations/{i}/act/tms", json={"action": "reattempt", "date": "2026-12-22", "slot": "evening"}).json()
    assert d["outcome"] == "reattempt" and "evening" in d["messages"][-1]["text"]
    site.post(f"/api/ops/conversations/{i}/release")
    assert site.post(f"/api/chat/{i}/messages", json={"text": "thursday morning"}).json()["messages"][-1]["sender"] == "agent"


def test_ops_cannot_message_after_stop(site):
    i = site.new()
    site.post(f"/api/chat/{i}/messages", json={"text": "STOP"})
    assert site.post(f"/api/ops/conversations/{i}/say/message", json={"text": "hello"}).status_code == 409
    assert site.post(f"/api/ops/conversations/{i}/act/tms", json={"action": "rto"}).status_code == 409
    assert site.post(f"/api/ops/conversations/{i}/release").status_code == 409


def test_ops_sees_the_tms_refusal(site):
    r = site.post(f"/api/ops/conversations/{site.new()}/act/tms", json={"action": "reattempt", "date": "2026-12-27", "slot": "morning"})
    assert r.status_code == 422 and "SUNDAY" in r.json()["detail"]


def test_polling_contacts_everyone_once(site):
    for i in range(70):
        site.world.fake.add(f"P{i:03}")
    site.tick(), site.tick(), site.tick()
    r = site.get("/api/ops/conversations?mode=live").json()
    assert r["total"] == 70 and r["pages"] == 2
    site.world.fake.add("P999")
    site.tick()
    assert site.get("/api/ops/conversations?mode=live&q=p999").json()["total"] == 1


def test_stop_covers_later_orders_on_the_same_phone(site):
    site.world.fake.add("A1")
    site.tick()
    i = site.get("/api/ops/conversations?mode=live").json()["rows"][0]["id"]
    site.post(f"/api/chat/{i}/messages", json={"text": "STOP"})
    site.world.fake.add("A2")
    site.tick()
    d = site.get("/api/ops/conversations?q=a2").json()["rows"][0]
    assert d["status"] == "opted_out" and d["last_message"] is None


def test_reminder_then_ops_queue(site, at):
    site.new()
    site.tick()
    assert site.get("/api/ops/conversations").json()["rows"][0]["reminded"] == 0
    at("2026-12-21 11:01")
    site.tick(), site.tick()
    row = site.get("/api/ops/conversations").json()["rows"][0]
    assert row["reminded"] == 1 and row["status"] == "waiting"
    at("2026-12-21 12:02")
    site.tick()
    assert site.get("/api/ops/conversations?status=ops").json()["total"] == 1


def test_unfinished_booking_is_completed_by_the_job(site):
    i = site.new()
    site.post(f"/api/chat/{i}/messages", json={"text": "tomorrow morning"})
    site.world.fake.down = True
    asyncio.run(site.world.db.run("DELETE FROM tms_calls"))
    site.app.state  # the app keeps running while the TMS is down

    async def quick():
        a = site.world.agent
        a.tms.key, a.tms.tenant = "fake-key", "t"
        await a.handle(i, "yes")
    asyncio.run(quick())
    site.world.fake.down = False
    asyncio.run(site.world.db.run("DELETE FROM tms_calls"))
    site.tick()
    d = site.get(f"/api/ops/conversations/{i}").json()
    assert d["status"] == "resolved" and "booked" in d["messages"][-1]["text"]
    assert site.world.fake.events(d["awb"]) == ["REATTEMPT_SCHEDULED"]


def test_lost_response_demo_books_once(site):
    r = site.post("/api/ops/lost-response-demo").json()
    assert r["bookings"] == 1 and len(r["attempts"]) == 2 and len({a["key"] for a in r["attempts"]}) == 1


def test_chat_answers_at_once_when_rate_limited_and_finishes_after(site):
    i = site.new("COD_NOT_READY")
    site.post(f"/api/chat/{i}/messages", json={"text": "I will pay by UPI, come tomorrow evening"})
    site.world.fake.limit_next = 2  # the first read, and the read that checks what happened
    chat = site.post(f"/api/chat/{i}/messages", json={"text": "yes"}).json()  # a 45 s wait would hang this test
    assert "slow right now" in chat["messages"][-1]["text"]
    d = site.get(f"/api/ops/conversations/{i}").json()
    assert d["status"] == "resolved" and "booked" in d["messages"][-1]["text"]
    assert site.world.fake.events(d["awb"]) == ["PAYMENT_MODE_CHANGED", "REATTEMPT_SCHEDULED"]  # both parts of the "yes"
    n = len(d["messages"])
    site.tick()
    assert len(site.get(f"/api/ops/conversations/{i}").json()["messages"]) == n


def test_eval_waits_for_the_write(world):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    async def go():
        world.tms.sleep = sleep
        await world.talk("tomorrow morning")
        world.fake.limit_next = 1
        return await world.agent.handle(world.c["id"], "yes")
    assert "booked" in asyncio.run(go())[0] and waits[0] > 45


def test_stop_cancels_a_waiting_booking(world):
    async def go():
        await world.talk("tomorrow morning")
        world.fake.down = True
        await world.agent.handle(world.c["id"], "yes")
        await world.db.run("DELETE FROM tms_calls")
        world.fake.down = False
        await world.agent.handle(world.c["id"], "STOP")
        rows = await world.db.all("SELECT * FROM writes WHERE status = 'unknown'")
        return rows, [await world.agent.retry_unknown(r) for r in rows]
    rows, done = asyncio.run(go())
    assert len(rows) == 1 and done == [False] and world.fake.events(world.awb) == ["OPTED_OUT"]


def test_two_retries_message_the_customer_once(world):
    async def go():
        await world.talk("tomorrow morning")
        world.fake.down = True
        await world.agent.handle(world.c["id"], "yes")
        await world.db.run("DELETE FROM tms_calls")
        world.fake.down = False
        row = (await world.db.all("SELECT * FROM writes WHERE status = 'unknown'"))[0]
        return await asyncio.gather(world.agent.retry_unknown(row), world.agent.retry_unknown(row))
    assert sorted(asyncio.run(go())) == [False, True]
