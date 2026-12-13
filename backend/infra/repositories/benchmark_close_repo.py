"""Persistence for an index's settled daily closes."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.infra.db.models import BenchmarkDailyCloseModel, utc_now_iso


class BenchmarkCloseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def closes(self, symbol: str) -> dict[date, float]:
        models = (
            await self._session.scalars(
                select(BenchmarkDailyCloseModel).where(
                    BenchmarkDailyCloseModel.symbol == symbol
                )
            )
        ).all()
        return {date.fromisoformat(model.trade_date): model.close for model in models}

    async def save_closes(self, symbol: str, closes: Mapping[date, float]) -> None:
        await self._write(symbol, closes, missing_only=False)

    async def insert_missing(self, symbol: str, closes: Mapping[date, float]) -> int:
        return await self._write(symbol, closes, missing_only=True)

    async def _write(
        self, symbol: str, closes: Mapping[date, float], *, missing_only: bool
    ) -> int:
        fetched_at = utc_now_iso()
        model = BenchmarkDailyCloseModel
        count = 0
        for day, close in closes.items():
            values = {"close": float(close), "fetched_at": fetched_at}
            stmt = insert(model).values(
                symbol=symbol, trade_date=day.isoformat(), **values
            )
            if missing_only:
                stmt = stmt.on_conflict_do_nothing()
            else:
                stmt = stmt.on_conflict_do_update(
                    index_elements=[model.symbol, model.trade_date], set_=values
                )
            if await self._session.scalar(stmt.returning(model.trade_date)) is not None:
                count += 1
        return count
