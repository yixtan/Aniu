"""One best-effort pass over settled gaps, independent of trading and notifications."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from math import isfinite

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.business.account import PortfolioOrderSnapshot
from backend.business.account.ports import PortfolioQueryPort
from backend.business.performance import (
    BENCHMARK_SYMBOL,
    AccountStart,
    DayFill,
    EquitySource,
)
from backend.business.performance.reconstruction import (
    fee_scale,
    holdings_after,
    reconstruct,
)
from backend.business.performance.service import SESSION_CLOSES, is_close
from backend.business.shared.stock_api_source import (
    STOCK_API_SOURCE_OVERVIEW_REFRESH,
    stock_api_source,
)
from backend.infra.calendar import (
    MARKET_TIMEZONE,
    is_trading_day,
    last_trading_day_on_or_before,
)
from backend.infra.integrations.benchmark_history import PublicBenchmarkHistory
from backend.infra.integrations.equity_history import (
    last_settled_day,
    price_windows,
    stock_closes,
    trading_days,
)
from backend.infra.repositories import (
    AccountCacheRepository,
    AccountFactsRepository,
    BenchmarkCloseRepository,
    DailyEquityRepository,
)
from backend.stock_api.public import StockMarketDataService

logger = logging.getLogger(__name__)


class UnsafeReplay(Exception):
    """Only static, non-sensitive reasons are logged."""


class EquityBackfill:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        quotes: StockMarketDataService,
        portfolio: PortfolioQueryPort,
    ) -> None:
        self.sessions = sessions
        self.quotes = quotes
        self.portfolio = portfolio

    async def run(self, now: datetime | None = None) -> None:
        try:
            async with asyncio.timeout(300):
                await self._check(now or datetime.now(UTC))
        except UnsafeReplay as exc:
            logger.warning("startup equity backfill deferred: %s", exc)
        except Exception as exc:
            logger.warning("startup equity backfill failed: %s", type(exc).__name__)

    async def _check(self, now: datetime) -> None:
        async with self.sessions() as session:
            start = await AccountFactsRepository(session).account_start()
            if start is None:
                logger.info("startup equity backfill skipped: no account profile")
                return
            days = trading_days(start.open_date, last_settled_day(now))
            if not days:
                return
            existing = await DailyEquityRepository(session).list_days()
            index = await BenchmarkCloseRepository(session).closes(BENCHMARK_SYMBOL)
        gaps = set(days).difference(d.trade_date for d in existing)
        logger.info(
            "startup equity backfill checked=%d through=%s missing=%d",
            len(days),
            days[-1],
            len(gaps),
        )
        if gaps:
            await self._fill(start, days, gaps, now)
        # The index has its own base day and may have holes behind its newest row.
        wanted = set(days)
        try:
            wanted.add(
                last_trading_day_on_or_before(start.open_date - timedelta(days=1))
            )
        except ValueError:
            pass  # The base may predate the first supported calendar.
        missing = wanted.difference(index)
        if missing:
            await self._index(missing)

    async def _index(self, missing: set[date]) -> None:
        prices: dict[date, float] = {}
        history = PublicBenchmarkHistory(self.quotes)
        for first, last in price_windows(min(missing), max(missing)):
            prices.update(
                await history.daily_closes(BENCHMARK_SYMBOL, start=first, end=last)
            )
        async with self.sessions.begin() as session:
            saved = await BenchmarkCloseRepository(session).insert_missing(
                BENCHMARK_SYMBOL, {d: prices[d] for d in missing if d in prices}
            )
        logger.info(
            "startup benchmark backfill missing=%d saved=%d", len(missing), saved
        )

    async def _account(
        self, start: AccountStart, last: date, now: datetime
    ) -> tuple[list[DayFill], float, list[PortfolioOrderSnapshot] | None]:
        async with self.sessions() as session:
            cache = AccountCacheRepository(session)
            state = await cache.get_state()
            snapshot = (
                state.to_snapshot() if state and not state.last_refresh_error else None
            )
            positions = await cache.list_positions()
        latest = None
        # After downtime the old holdings may reconcile perfectly but omit fills
        # from the missing days. Never project that snapshot into the future.
        if snapshot is None or snapshot.captured_at < datetime.combine(
            last, SESSION_CLOSES, MARKET_TIMEZONE
        ):
            with stock_api_source(STOCK_API_SOURCE_OVERVIEW_REFRESH):
                self.portfolio.clear_read_cache()
                snapshot = await self.portfolio.get_account_snapshot()
                positions = await self.portfolio.get_positions()
                latest = await self.portfolio.get_orders()
        if (
            snapshot.open_date != start.open_date
            or snapshot.initial_capital != start.initial_capital
        ):
            raise UnsafeReplay("account profile mismatch")
        async with self.sessions() as session:
            fills = await AccountFactsRepository(session).day_fills(
                latest=latest, strict=True
            )
        today = now.astimezone(MARKET_TIMEZONE).date()
        if any(
            f.direction not in ("BUY", "SELL")
            or not isfinite(f.price)
            or f.price <= 0
            or not start.open_date <= f.trade_date <= today
            or not is_trading_day(f.trade_date)
            for f in fills
        ):
            raise UnsafeReplay("invalid fills")
        held = {p.symbol: p.quantity for p in positions if p.quantity}
        if holdings_after(fills) != held or (not held and snapshot.market_value != 0):
            raise UnsafeReplay("holdings mismatch")
        cash = snapshot.available_cash + snapshot.frozen_cash
        scale = fee_scale(
            fills, initial_capital=start.initial_capital, actual_cash=cash
        )
        if (
            not 0.8 <= scale <= 1.5
            or (not fills and cash != start.initial_capital)
            or not isfinite(snapshot.total_asset)
            or abs(snapshot.total_asset - snapshot.market_value - cash) > 0.02
        ):
            raise UnsafeReplay("cash or fee mismatch")
        return [f for f in fills if f.trade_date <= last], scale, latest

    async def _fill(
        self, start: AccountStart, days: list[date], gaps: set[date], now: datetime
    ) -> None:
        fills, scale, latest = await self._account(start, days[-1], now)
        prices = await stock_closes(
            self.quotes, sorted({f.symbol for f in fills}), first=days[0], last=days[-1]
        )
        values, unavailable = reconstruct(
            days,
            fills,
            prices,
            initial_capital=start.initial_capital,
            scale=scale,
            captured_at=now,
            reject_short=True,
        )
        # Manual previews can show carried prices. Never persist those automatically.
        incomplete = {gap.trade_date for gap in unavailable}
        estimates = {v.trade_date: v for v in values if v.trade_date not in incomplete}
        saved = 0
        async with self.sessions.begin() as session:
            facts = AccountFactsRepository(session)
            if await facts.account_start() != start:
                raise UnsafeReplay("account changed")
            # Public prices can take a while. An intervening account refresh
            # must not leave us writing against a different fill history.
            current = await facts.day_fills(latest=latest, strict=True)
            if [f for f in current if f.trade_date <= days[-1]] != fills:
                raise UnsafeReplay("fill history changed")
            equity = DailyEquityRepository(session)
            for row in await equity.list_days():
                if (
                    row.trade_date not in days
                    or row.source != EquitySource.RECORDED
                    or not is_close(row)
                ):
                    continue
                estimate = estimates.get(row.trade_date)
                if estimate is None:
                    raise UnsafeReplay("missing validation prices")
                if (
                    not isfinite(row.total_asset)
                    or row.total_asset <= 0
                    or abs(estimate.total_asset - row.total_asset)
                    > row.total_asset * 0.001
                ):
                    raise UnsafeReplay("recorded close mismatch")
            for day in sorted(gaps.intersection(estimates)):
                if await equity.save_reconstruction(estimates[day], missing_only=True):
                    saved += 1
        logger.info(
            "startup equity backfill saved=%d missing_prices=%d",
            saved,
            len(gaps & incomplete),
        )
