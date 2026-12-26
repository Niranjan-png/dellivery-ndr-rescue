"""One small SQL interface with two backends: Cloudflare D1 in production, SQLite for tests and local runs."""
import sqlite3
from pathlib import Path


class SqliteDB:
    def __init__(self, path=":memory:", migrations="migrations"):
        self.con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        for f in sorted(Path(migrations).glob("*.sql")):
            self.con.executescript(f.read_text(encoding="utf-8"))

    async def all(self, sql, *args):
        return [dict(r) for r in self.con.execute(sql, args).fetchall()]

    async def run(self, sql, *args):
        """Run a write; returns how many rows changed."""
        return self.con.execute(sql, args).rowcount


class DatabaseError(Exception):
    def __init__(self, status, text):
        super().__init__(f"database error {status}: {text}")
        self.status = status


class GatewayDB:
    """Cloudflare D1, reached through our own Worker (worker/index.js)."""
    def __init__(self, url, secret):
        import httpx
        # One client is reused, so only the first query pays for the TLS handshake.
        self.url = url
        self.client = httpx.AsyncClient(timeout=15, headers={"X-Gateway-Secret": secret})

    async def _query(self, sql, args):
        # Not retried here: after a lost response we cannot know whether an INSERT already ran.
        r = await self.client.post(self.url, json={"sql": sql, "args": args})
        if r.status_code != 200:
            raise DatabaseError(r.status_code, r.text[:200])
        return r.json()

    async def all(self, sql, *args):
        return (await self._query(sql, args))["rows"]

    async def run(self, sql, *args):
        return (await self._query(sql, args))["changes"]


async def one(db, sql, *args):
    rows = await db.all(sql, *args)
    return rows[0] if rows else None
