import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_ops import site  # noqa: F401  (fixture)

from ndr import calls, clock, voice


@pytest.fixture
def line(site):  # noqa: F811
    """A site whose Sarvam speech is faked: the 'audio' sent is simply the words."""
    voice._cache.clear()
    site.spoken, site.langs, tms = [], [], site.world.fake.send

    async def send(method, url, headers=None, body=None, timeout=10):
        if "text-to-speech" not in url:
            return await tms(method, url, headers, body, timeout)
        site.spoken.append(body["text"])
        return 200, {}, json.dumps({"audios": ["QUJD"]})

    async def upload(url, headers, fields, content, content_type, timeout=20):
        assert content_type == "audio/webm"  # Sarvam refuses "audio/webm;codecs=opus"
        site.langs.append(fields["language_code"])
        return 200, json.dumps({"transcript": content.decode(), "language_code": "hi-IN"})
    site.settings.send, site.settings.upload, site.settings.sarvam_key = send, upload, "k"
    site.call = lambda i: site.post(f"/api/ops/conversations/{i}/call/start")
    site.answer = lambda i: site.post(f"/api/call/{i}/answer").json()
    site.speak = lambda i, words: site.post(f"/api/call/{i}/turn?seconds=2", content=words.encode(), headers={"Content-Type": "audio/webm;codecs=opus"})
    site.see = lambda i: site.get(f"/api/ops/conversations/{i}").json()
    return site


def test_call_books_a_delivery(line):
    i = line.new()
    assert line.call(i).json()["call"] == "ringing" and line.get(f"/api/chat/{i}").json()["call"] == "ringing"
    assert line.answer(i)["audio"] == "QUJD"
    r = line.speak(i, "tomorrow morning").json()
    assert "confirm" in r["texts"][0] and "Yes/No" not in line.spoken[-1] and not r["ended"]
    r = line.speak(i, "yes").json()
    d = line.see(i)
    assert r["ended"] and d["status"] == "resolved" and d["call"] is None
    assert line.world.fake.events(d["awb"]) == ["REATTEMPT_SCHEDULED"]
    assert line.speak(i, "hello").status_code == 409
    assert line.get("/api/ops/metrics").json()["llm_rupees"] > 0


def test_addresses_are_never_asked_for_or_spoken(line):
    i = line.new("ADDRESS_ISSUE")
    line.call(i)
    r = line.answer(i)
    assert r["ended"] and "type it in this chat" in r["texts"][0] and line.see(i)["status"] == "active"
    i = line.new()
    line.call(i)
    line.answer(i)
    r = line.speak(i, "The address is wrong. It is Flat 302, Shanti Apartments, near SBI ATM, pincode 400021").json()
    assert r["ended"] and not any(x in " ".join(line.spoken) for x in ("302", "Shanti", "400021"))
    line.post(f"/api/chat/{i}/messages", json={"text": "yes"})  # carries on in the chat
    assert line.world.fake.events(line.see(i)["awb"]) == ["ADDRESS_UPDATED"]


def test_name_and_link_are_not_spoken(line):
    i = line.new("COD_NOT_READY")
    line.call(i)
    line.answer(i)
    line.speak(i, "I will pay online")
    r = line.speak(i, "yes").json()
    said = " ".join(line.spoken)
    assert "https" not in said and "Asha" not in said and "link is in your chat" in line.spoken[-1]
    assert not r["ended"] and "https://pay." in r["texts"][0]  # still needs a delivery day


def test_stop_on_a_call(line):
    i = line.new()
    line.call(i)
    line.answer(i)
    assert line.speak(i, "Stop.").json()["ended"]
    assert line.see(i)["status"] == "opted_out" and line.call(i).status_code == 409


def test_hang_up_goes_to_the_team_and_silence_is_asked_again(line):
    i = line.new()
    line.call(i)
    line.answer(i)
    assert "did not hear" in line.speak(i, "").json()["texts"][0]
    line.post(f"/api/call/{i}/end")
    assert line.see(i)["status"] == "ops"


def test_unanswered_and_cut_off_calls_are_closed(line, monkeypatch):
    a, b = line.new(), line.new()
    line.call(a), line.call(b)
    line.answer(b)
    later = clock.now() + timedelta(minutes=6)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert line.post(f"/api/call/{a}/answer").status_code == 409
    line.tick()
    assert line.see(a)["events"][-1]["detail"] == {"why": "no answer"} and line.see(a)["status"] == "waiting"
    assert line.see(b)["status"] == "ops"


def test_speech_failure_and_limits(line, monkeypatch):
    async def broken(*a, **k):
        return 402, "{}"
    i = line.new()
    assert TestClient(line.app).post(f"/api/ops/conversations/{i}/call/start").status_code == 401
    line.call(i)
    assert line.call(i).status_code == 409  # already ringing
    line.answer(i)
    line.settings.upload = broken
    assert line.speak(i, "hello").status_code == 503
    assert line.post(f"/api/call/{i}/turn", content=b"x" * (calls.MAX_AUDIO + 1)).status_code == 413
    monkeypatch.setattr(calls, "CALLS_PER_DAY", 1)
    assert line.call(line.new()).status_code == 429


def test_tamil_is_not_guessed(line):
    i = line.new(lang="ta")
    line.call(i)
    line.answer(i)
    r = line.speak(i, "நாளை மாலை வாங்க").json()
    assert line.langs == ["ta-IN"] and r["lang"] == "ta" and "உறுதி" in r["texts"][0]
