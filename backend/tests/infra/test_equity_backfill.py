"""Startup repairs settled gaps only, with no trading or cache writes."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from backend.bootstrap.app_factory import create_app
from backend.bootstrap.runtime_config import RuntimeConfig
from backend.business.account import (
    AccountSnapshot,
    PortfolioOrderSnapshot,
    PositionSnapshot,
)
from backend.business.performance import BENCHMARK_SYMBOL, DailyEquity, EquitySource
from backend.infra.db.models import BenchmarkDailyCloseModel
from backend.infra.integrations.equity_history import (
    last_settled_day,
    price_windows,
    trading_days,
)
from backend.infra.repositories import (
    AccountCacheRepository,
    BenchmarkCloseRepository,
    DailyEquityRepository,
)
from backend.infra.workers.equity_backfill import EquityBackfill
from backend.stock_api.public import KlineRequest

BASE = date(2026, 9, 30)
FIRST = date(2026, 10, 8)
FRIDAY = date(2026, 10, 9)
MONDAY = date(2026, 10, 12)
NOW = datetime(2026, 10, 12, 7, 30, tzinfo=UTC)
OPEN = datetime(2026, 10, 8, 2, tzinfo=UTC)
BALANCE = AccountSnapshot(
    10_000, 10_000, 0, 0, 0, 0, open_date=FIRST, initial_capital=10_000, captured_at=NOW
)
BUY = PortfolioOrderSnapshot(
    "one", "600000", "样本", "BUY", 100, "FILLED", 100, 10, submitted_at=OPEN
)
STOCK = PositionSnapshot("600000", "样本", 100, 10, 11, 1100, 0.1)
INVESTED = replace(
    BALANCE, available_cash=8994.98, market_value=1100, total_asset=10094.98
)


def quotes(days):
    return {"data": {"bars": [{"time": str(d), "close": v} for d, v in days.items()]}}


@pytest.fixture
def worker(session_factory):
    return EquityBackfill(session_factory, AsyncMock(), Mock())


async def seed(session, snapshot=BALANCE, positions=(), orders=()):
    await AccountCacheRepository(session).replace_cache(
        snapshot, list(positions), list(orders), attempted_at=snapshot.captured_at
    )
    await BenchmarkCloseRepository(session).save_closes(
        BENCHMARK_SYMBOL, {d: 4000 for d in (BASE, FIRST, FRIDAY, MONDAY)}
    )
    await session.commit()


def test_shanghai_settlement_holiday_weekend_and_bar_limit():
    assert last_settled_day(NOW.replace(minute=29)) == FRIDAY
    assert last_settled_day(NOW) == MONDAY
    assert last_settled_day(NOW.replace(day=11)) == FRIDAY
    assert trading_days(BASE, MONDAY) == [BASE, FIRST, FRIDAY, MONDAY]
    with pytest.raises(ValueError):
        trading_days(date(1900, 1, 1), MONDAY)
    windows = list(price_windows(FIRST, date(2027, 12, 31)))
    assert len(windows) == 2
    assert (windows[1][0] - windows[0][1]).days == 1


@pytest.mark.asyncio
async def test_preserves_intraday_and_estimates_and_restarts_without_io(
    worker, session
):
    await worker.run(NOW)
    await seed(session)
    repo = DailyEquityRepository(session)
    intraday = DailyEquity(FIRST, 9500, 9500, 0, 0, OPEN)
    previous = replace(intraday, trade_date=FRIDAY, source=EquitySource.RECONSTRUCTED)
    await repo.record_day(intraday)
    await repo.save_reconstruction(previous, missing_only=True)
    await session.commit()
    await worker.run(NOW.replace(minute=29))
    assert await repo.list_days() == [intraday, previous]
    await worker.run(NOW)
    await worker.run(NOW.replace(hour=8))
    assert await repo.list_days() == [
        intraday,
        previous,
        DailyEquity(MONDAY, 10000, 10000, 0, 0, NOW, EquitySource.RECONSTRUCTED),
    ]
    worker.quotes.execute.assert_not_called()
    assert not worker.portfolio.mock_calls


@pytest.mark.asyncio
async def test_partial_prices_never_carry_forward_and_retry(worker, session):
    await seed(session, INVESTED, [STOCK], [BUY])
    worker.quotes.execute.return_value = quotes({FIRST: 10, FRIDAY: False, MONDAY: 11})
    await worker.run(NOW)
    repo = DailyEquityRepository(session)
    assert [(d.trade_date, d.total_asset) for d in await repo.list_days()] == [
        (FIRST, 9994.98),
        (MONDAY, 10094.98),
    ]
    request = worker.quotes.execute.call_args.args[0]
    assert isinstance(request, KlineRequest) and request.adjust == "none"
    worker.quotes.execute.return_value = quotes({FRIDAY: 12})
    await worker.run(NOW)
    assert [d.total_asset for d in await repo.list_days()] == [
        9994.98,
        10194.98,
        10094.98,
    ]


@pytest.mark.asyncio
async def test_stale_cache_uses_read_only_cumulative_fills_once(worker, session):
    partial = replace(BUY, filled_quantity=50, status="PARTIAL")
    stale = replace(BALANCE, captured_at=OPEN)
    await seed(session, stale, [], [partial])
    worker.portfolio.get_account_snapshot = AsyncMock(return_value=INVESTED)
    worker.portfolio.get_positions = AsyncMock(return_value=[STOCK])
    worker.portfolio.get_orders = AsyncMock(return_value=[BUY])
    worker.quotes.execute.return_value = quotes({FIRST: 10, FRIDAY: 11, MONDAY: 12})
    await worker.run(NOW)
    assert [
        d.total_asset for d in await DailyEquityRepository(session).list_days()
    ] == [9994.98, 10094.98, 10194.98]
    cache = AccountCacheRepository(session)
    assert await cache.get_account_snapshot() == stale
    assert await cache.list_orders(limit=10) == [partial]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    ["position", "fee", "price", "close", "provider", "cash", "invalid", "stale"],
)
async def test_uncertain_replay_leaves_no_estimates(failure, worker, session, caplog):
    snapshot = INVESTED
    if failure == "fee":
        snapshot = replace(INVESTED, available_cash=8500)
    if failure == "stale":
        snapshot = replace(INVESTED, captured_at=OPEN)
        worker.portfolio.get_account_snapshot = AsyncMock(
            side_effect=RuntimeError("private")
        )
    if failure == "cash":
        await seed(session, replace(BALANCE, available_cash=9900))
    else:
        await seed(
            session,
            snapshot,
            [] if failure == "position" else [STOCK],
            [replace(BUY, filled_price=None) if failure == "invalid" else BUY],
        )
    repo = DailyEquityRepository(session)
    await repo.record_day(
        DailyEquity(
            FIRST,
            9000 if failure == "close" else 9994.98,
            8994.98,
            0,
            1000,
            OPEN.replace(hour=8),
        )
    )
    await session.commit()
    if failure == "provider":
        worker.quotes.execute.side_effect = RuntimeError("private")
    else:
        worker.quotes.execute.return_value = quotes(
            {FIRST: 0 if failure == "price" else 10, FRIDAY: 11, MONDAY: 11}
        )
    await worker.run(NOW)
    assert [d.trade_date for d in await repo.list_days()] == [FIRST]
    assert "private" not in caplog.text and "startup equity backfill" in caplog.text


@pytest.mark.asyncio
async def test_index_gap_behind_latest_only_fills_missing(worker, session):
    await seed(session)
    await worker.run(NOW)
    row = await session.get(
        BenchmarkDailyCloseModel, (BENCHMARK_SYMBOL, FRIDAY.isoformat())
    )
    await session.delete(row)
    await session.commit()
    worker.quotes.execute.return_value = quotes(
        {FIRST: 1000, FRIDAY: 4321, MONDAY: 1000}
    )
    await worker.run(NOW)
    assert await BenchmarkCloseRepository(session).closes(BENCHMARK_SYMBOL) == {
        BASE: 4000,
        FIRST: 4000,
        FRIDAY: 4321,
        MONDAY: 4000,
    }
    worker.quotes.execute.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_startup_is_nonblocking_and_shutdown_cancels(
    tmp_path, monkeypatch, enabled
):
    monkeypatch.setenv("ANIU_DATA_DIR", str(tmp_path))
    started = asyncio.Event()

    async def wait(self):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(EquityBackfill, "run", wait)
    app = create_app(
        RuntimeConfig(
            database_url=f"sqlite+aiosqlite:///{tmp_path}/app.db",
            scheduler_enabled=enabled,
        )
    )
    async with asyncio.timeout(10):
        async with app.router.lifespan_context(app):
            task = app.state.runtime.equity_backfill_task
            if enabled:
                await started.wait()
                assert not task.done()
            else:
                assert task is None
    if enabled:
        assert task.cancelled()


@pytest.mark.asyncio
async def test_real_observation_during_fetch_wins(worker, session):
    await seed(session, INVESTED, [STOCK], [BUY])
    actual = DailyEquity(MONDAY, 10095, 8995, 0, 1100, NOW)
    repo = DailyEquityRepository(session)

    async def delayed(request):
        await repo.record_day(actual)
        await session.commit()
        return quotes({FIRST: 10, FRIDAY: 11, MONDAY: 11})

    worker.quotes.execute.side_effect = delayed
    await worker.run(NOW)
    rows = await repo.list_days()
    assert len(rows) == 3 and rows[-1] == actual


@pytest.mark.asyncio
async def test_changed_fills_during_fetch_block_write(worker, session):
    await seed(session, INVESTED, [STOCK], [BUY])

    async def delayed(request):
        await seed(session, INVESTED, [STOCK], [BUY, replace(BUY, order_id="two")])
        return quotes({FIRST: 10, FRIDAY: 11, MONDAY: 11})

    worker.quotes.execute.side_effect = delayed
    await worker.run(NOW)
    assert not await DailyEquityRepository(session).list_days()
