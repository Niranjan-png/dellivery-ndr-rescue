import asyncio
import json

from fastapi.testclient import TestClient

from ndr.api import Settings, create_app


def client(world, enabled=True):
    s = Settings(db=world.db, eval_enabled=enabled, send=world.fake.send)
    return TestClient(create_app(lambda request: s))


def test_eval_contract(world):
    world.fake.add("DLV77", "COD_NOT_READY", "ta")
    c = client(world)
    r = c.post("/api/eval/conversations", json={"awb": "DLV77", "tms_api_key": "k"}).json()
    assert set(r) == {"conversation_id", "messages"} and set(r["messages"][0]) == {"text"}
    url = f"/api/eval/conversations/{r['conversation_id']}/messages"
    c.post(url, json={"text": "பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?"})
    m = c.post(url, json={"text": "ஆம், சரி"}).json()
    assert "https://pay." in m["messages"][0]["text"]
    assert world.fake.shipments["DLV77"]["payment_mode"] == "PREPAID_PENDING"


def test_eval_is_off_without_the_flag(world):
    assert client(world, False).post("/api/eval/conversations", json={"awb": "X", "tms_api_key": "k"}).status_code == 404


def test_unknown_awb_and_conversation(world):
    c = client(world)
    assert c.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"}).status_code == 404
    assert c.post("/api/eval/conversations/nope/messages", json={"text": "hi"}).status_code == 404


def test_llm_gets_masked_text_and_its_answer_is_checked(world):
    from ndr.llm import Sarvam
    sent = []

    def llm(answer):
        async def send(method, url, headers, body, timeout):
            sent.append(json.dumps(body, ensure_ascii=False))
            return 200, {}, json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}], "usage": {"prompt_tokens": 300, "completion_tokens": 40}})
        return Sarvam("k", world.db, send)

    async def go():
        world.agent.llm = llm({"kind": "request", "date": "2026-12-23", "slot": "evening"})
        await world.talk("Kavya here, 9167021521, whichever suits your rider best midweek")
        assert world.replies[0].startswith("Please confirm") and "Wednesday 23 Dec" in world.replies[0]
        assert "Kavya" not in sent[0] and "9167021521" not in sent[0]
        world.agent.llm = llm({"kind": "request", "date": "2027-03-01", "slot": "midnight"})
        s = await world.talk("blah blah blah", "yes")
        assert s["timeline"] == []
    asyncio.run(go())
