"""Shared test helpers: a stand-in for D1 and a controllable clock."""

import sqlite3
from collections.abc import Sequence
from pathlib import Path

from priorauth.sqlstore import Params, Row

MIGRATIONS = sorted((Path(__file__).parent.parent / "migrations").glob("*.sql"))


class MigratedDb:
    """An in-memory SQLite database with every migration applied (a stand-in for D1)."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = lambda cur, row: {
            col[0]: value for col, value in zip(cur.description, row, strict=True)
        }
        for path in MIGRATIONS:
            self.conn.executescript(path.read_text())

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        return self.conn.execute(sql, tuple(params)).fetchone()

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        return self.conn.execute(sql, tuple(params)).fetchall()

    async def execute(self, sql: str, params: Params = ()) -> int:
        with self.conn:
            return self.conn.execute(sql, tuple(params)).rowcount

    async def batch(self, statements: Sequence[tuple[str, Params]]) -> list[int]:
        with self.conn:
            return [self.conn.execute(sql, tuple(p)).rowcount for sql, p in statements]


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t
