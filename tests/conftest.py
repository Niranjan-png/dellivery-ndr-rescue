import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from fake_tms import FakeTms  # noqa: E402
from ndr import clock  # noqa: E402
from ndr.agent import Agent  # noqa: E402
from ndr.store import SqliteDB  # noqa: E402
from ndr.tms import Tms  # noqa: E402


async def no_sleep(_):
    pass


class World:
    """Drives one agent against the fake TMS."""
    def __init__(self, **faults):
        self.fake, self.db = FakeTms(**faults), SqliteDB(migrations=ROOT / "migrations")
        self.tms = Tms("test-key", self.db, send=self.fake.send, sleep=no_sleep)
        self.agent, self.n = Agent(self.db, self.tms), 0

    async def talk(self, *turns, reason="CUSTOMER_NOT_REACHABLE", lang="en"):
        await self.db.run("DELETE FROM tms_calls")  # each talk stands for its own minute
        self.n += 1
        self.awb = f"DLV{self.n}"
        self.c, self.replies = await self.agent.start(self.fake.add(self.awb, reason, lang), "eval")
        for t in turns:
            self.replies = await self.agent.handle(self.c["id"], t)
        return self.fake.shipments[self.awb]


@pytest.fixture
def at(monkeypatch):
    def set_time(text):
        monkeypatch.setattr(clock, "now", lambda: datetime.fromisoformat(text).replace(tzinfo=clock.IST))
    set_time("2026-12-21 10:00")  # a Monday
    return set_time


@pytest.fixture
def world(at):
    return World()
