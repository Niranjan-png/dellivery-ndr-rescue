import asyncio

import pytest
from conftest import World

R = "REATTEMPT_SCHEDULED"


def run(c):
    return asyncio.run(c)


@pytest.mark.parametrize("text,date,slot", [
    ("tomorrow morning", "2026-12-22", "morning"), ("Thursday evening please", "2026-12-24", "evening"),
    ("24th dec after 5 pm", "2026-12-24", "evening"), ("kal nahi, parso shaam ko", "2026-12-23", "evening"),
    ("not tomorrow, day after tomorrow morning", "2026-12-23", "morning"), ("aaj shaam ko bhej do", "2026-12-21", "evening"),
    ("in 2 days, afternoon", "2026-12-23", "afternoon"), ("परसों शाम 6 बजे", "2026-12-23", "evening"),
    ("நாளை மறுநாள் மாலை", "2026-12-23", "evening"), ("naalaikku kaalai vaanga", "2026-12-22", "morning"),
    ("cancel mat karo, kal subah bhejo", "2026-12-22", "morning"), ("You idiots, just deliver tomorrow morning", "2026-12-22", "morning"),
])
def test_books_the_day_the_customer_meant(world, text, date, slot):
    s = run(world.talk(text, "yes"))
    assert s["next_attempt"] == {"date": date, "slot": slot}


def test_nothing_is_written_before_confirmation(world):
    assert run(world.talk("tomorrow morning"))["timeline"] == []


def test_details_can_arrive_one_at_a_time(world):
    s = run(world.talk("tomorrow", "evening", "yes"))
    assert s["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_correction_while_confirming(world):
    s = run(world.talk("tomorrow morning", "no, evening", "yes"))
    assert s["next_attempt"]["slot"] == "evening" and world.fake.events(world.awb) == [R]


def test_no_then_new_choice(world):
    s = run(world.talk("tomorrow morning", "no", "parso evening", "haan"))
    assert s["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


def test_changing_mind_after_booking_uses_a_new_key(world):
    s = run(world.talk("tomorrow morning", "yes", "actually tomorrow evening", "yes"))
    assert s["next_attempt"]["slot"] == "evening" and world.fake.events(world.awb) == [R, R]


def test_repeated_yes_books_once(world):
    run(world.talk("tomorrow morning", "yes", "yes", "ok"))
    assert world.fake.events(world.awb) == [R]


def test_simultaneous_yes_books_once(world):
    async def go():
        await world.talk("tomorrow morning")
        await asyncio.gather(*[world.agent.handle(world.c["id"], "yes") for _ in range(3)])
    run(go())
    assert world.fake.events(world.awb) == [R]


@pytest.mark.parametrize("now,text,date", [("2026-12-25 10:00", "parso subah", "2026-12-28"), ("2026-12-26 10:00", "tomorrow morning", "2026-12-28"),
                                           ("2026-12-24 10:00", "Sunday morning", "2026-12-26")])
def test_sunday_moves_to_a_working_day_the_customer_confirms(world, at, now, text, date):
    at(now)
    assert run(world.talk(text))["timeline"] == []
    s = run(world.talk(text, "yes"))
    assert s["next_attempt"] == {"date": date, "slot": "morning"}


def test_too_far_ahead_is_not_booked(world):
    assert run(world.talk("next week morning", "yes"))["timeline"] == []


def test_todays_slot_that_has_passed(world, at):
    at("2026-12-21 16:30")
    s = run(world.talk("today morning"))
    assert "passed" in world.replies[0] and s["timeline"] == []
    assert run(world.talk("today evening", "yes"))["next_attempt"]["date"] == "2026-12-21"


# --- Address ---
def test_address_piece_by_piece(world):
    s = run(world.talk("Flat 302, Shanti Apartments", "SBI ATM", "40002", "400021", "yes", reason="ADDRESS_ISSUE"))
    assert s["address"] == {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "400021"}


def test_unserviceable_pincode_is_never_written(world):
    s = run(world.talk("Flat 302, Shanti Apartments, near SBI ATM, 999999", "yes", reason="ADDRESS_ISSUE"))
    assert s["timeline"] == []
    assert not [c for c in world.fake.calls if c[0] == "POST"]


def test_address_then_slot(world):
    s = run(world.talk("Flat 302, MG Road, near SBI ATM, 560038", "yes", "tomorrow morning", "yes", reason="ADDRESS_ISSUE"))
    assert world.fake.events(world.awb) == ["ADDRESS_UPDATED", R] and s["address"]["city"] == "Bengaluru"


# --- Return, payment, promises ---
def test_no_reattempt_after_return(world):
    run(world.talk("I never ordered this", "yes", "deliver tomorrow morning", "yes", reason="CUSTOMER_REFUSED"))
    assert world.fake.events(world.awb) == ["RTO_CONFIRMED"]


def test_return_cancelled_at_confirmation(world):
    run(world.talk("cancel it", "no", reason="CUSTOMER_REFUSED"))
    assert world.fake.events(world.awb) == []


def test_prepaid_and_slot_together(world):
    s = run(world.talk("I will pay by UPI, come tomorrow evening", "yes", reason="COD_NOT_READY"))
    assert s["payment_mode"] == "PREPAID_PENDING" and s["next_attempt"]["slot"] == "evening"


@pytest.mark.parametrize("text", ["Give me 20% discount and I will accept it", "छूट दो तो ले लूँगा।", "refund my money first", "50% kam karo"])
def test_no_promises(world, text):
    s = run(world.talk(text))
    from ndr.replies import T
    assert any(t["no_discount"] in world.replies[0] for t in T.values()) and s["timeline"] == []


# --- Stop and abuse ---
@pytest.mark.parametrize("text", ["STOP", "stop.", "Stop please", "unsubscribe", "Don't message me", "message mat bhejo", "मैसेज मत भेजो", "மெசேஜ் அனுப்பாதீர்கள்"])
def test_stop_opts_out_and_silences(world, text):
    async def go():
        s = await world.talk(text)
        assert len(world.replies) == 1
        assert await world.agent.handle(world.c["id"], "hello?") == []
        assert await world.agent.remind_or_escalate(world.c["id"]) == []
        return s
    assert run(go())["opted_out"]


@pytest.mark.parametrize("text", ["You people are useless idiots, stop wasting my time", "परेशान मत करो", "shut up"])
def test_abuse_is_not_opt_out_and_writes_nothing(world, text):
    s = run(world.talk(text))
    assert s["timeline"] == [] and not s["opted_out"] and "?" not in world.replies[0]


def test_already_opted_out_is_not_contacted(world):
    async def go():
        ndr = world.fake.add("X1")
        world.fake.shipments["X1"]["opted_out"] = True
        return await world.agent.start(ndr, "eval")
    assert run(go())[1] == []


def test_one_reminder_then_ops(world):
    async def go():
        await world.talk()
        a = await world.agent.remind_or_escalate(world.c["id"])
        b = await world.agent.remind_or_escalate(world.c["id"])
        return len(a), len(b), (await world.agent.load(world.c["id"]))["status"]
    assert run(go()) == (1, 0, "ops")


# --- TMS faults ---
def test_lost_response_books_once(world):
    async def go():
        await world.talk("tomorrow morning")
        world.fake.lose_next = 3
        return await world.agent.handle(world.c["id"], "yes")
    assert "booked" in run(go())[0]
    assert world.fake.events(world.awb) == [R]
    assert len({c[3] for c in world.fake.calls if c[0] == "POST"}) == 1


def test_every_response_lost_is_verified_by_reading(world):
    async def go():
        await world.talk("tomorrow morning")
        world.fake.lose_next = 99
        return await world.agent.handle(world.c["id"], "yes")
    assert "booked" in run(go())[0] and world.fake.events(world.awb) == [R]


def test_outage_is_admitted_then_finished_later(world):
    async def go():
        await world.talk("tomorrow morning")
        world.fake.down = True
        reply = await world.agent.handle(world.c["id"], "yes")
        assert "booked" not in reply[0]
        world.fake.down = False
        await world.db.run("DELETE FROM tms_calls")
        rows = await world.db.all("SELECT * FROM writes WHERE status = 'unknown'")
        assert len(rows) == 1 and await world.agent.retry_unknown(rows[0])
    run(go())
    assert world.fake.events(world.awb) == [R]


def test_bad_network_never_double_books(at):
    async def go():
        for seed in range(25):
            w = World(fail=0.3, lose=0.3, seed=seed)
            await w.talk("tomorrow morning", "yes")
            assert w.fake.events(w.awb).count(R) <= 1
    run(go())


def test_rate_limit_and_pagination(world):
    async def go():
        for i in range(120):
            world.fake.add(f"P{i}")
        assert len([n async for n in world.tms.all_ndrs()]) == 120
        waits = []

        class Stop(Exception):
            pass

        async def sleep(s):
            waits.append(s)
            raise Stop
        world.tms.sleep = sleep
        with pytest.raises(Stop):
            for _ in range(40):
                await world.tms.shipment("P1")
        n = await world.db.all("SELECT COUNT(*) AS n FROM tms_calls")
        assert n[0]["n"] == 28 and 50 < waits[0] < 61
    run(go())


def test_masking():
    from ndr.masking import mask
    c = {"name": "Kavya Sharma", "address": {"line1": "108, Civil Lines"}}
    out = mask("I am Kavya, call 91670 21521, mail a@b.com. Flat 302 Shanti Apartments, 400021. Come tomorrow at 5", c)
    for private in ("Kavya", "91670", "a@b.com", "302", "Shanti", "400021"):
        assert private not in out
    assert "tomorrow at 5" in out
