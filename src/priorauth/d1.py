"""Adapter that lets SqlCaseStore talk to a Cloudflare D1 binding.

It imports nothing from Cloudflare: it just uses the binding object it is
given (env.DB), so it can be tested with a fake binding. The result shapes
below were observed on a real local D1 in Python Workers:

  first()  -> a dict, or None when no row matches
  all()    -> {"success", "meta", "results": [row, ...]}
  run()    -> {"success", "meta": {"changes": n, ...}, "results": []}
  batch([statements]) -> a list of run()-shaped results, applied atomically
"""

from collections.abc import Sequence
from typing import Any

from priorauth.sqlstore import Params, Row


class D1Db:
    def __init__(self, binding: Any) -> None:
        self._binding = binding

    def _statement(self, sql: str, params: Params) -> Any:
        statement = self._binding.prepare(sql)
        return statement.bind(*params) if params else statement

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        row = await self._statement(sql, params).first()
        return None if row is None else dict(row)

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        result = await self._statement(sql, params).all()
        return [dict(row) for row in result["results"]]

    async def execute(self, sql: str, params: Params = ()) -> int:
        result = await self._statement(sql, params).run()
        return int(result["meta"]["changes"])

    async def batch(self, statements: Sequence[tuple[str, Params]]) -> list[int]:
        results = await self._binding.batch([self._statement(s, p) for s, p in statements])
        return [int(r["meta"]["changes"]) for r in results]