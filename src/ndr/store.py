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


class D1DB:
    def __init__(self, binding):
        self.db = binding

    def _stmt(self, sql, args):
        from js import JSON  # only exists inside Workers
        stmt = self.db.prepare(sql)
        # Python None must become JS null, not undefined, or D1 rejects it.
        return stmt.bind(*[JSON.parse("null") if a is None else a for a in args]) if args else stmt

    async def all(self, sql, *args):
        res = await self._stmt(sql, args).all()
        rows = res.results
        return rows.to_py() if hasattr(rows, "to_py") else [dict(r) for r in rows]

    async def run(self, sql, *args):
        res = await self._stmt(sql, args).run()
        return int(res.meta.changes)


async def one(db, sql, *args):
    rows = await db.all(sql, *args)
    return rows[0] if rows else None
