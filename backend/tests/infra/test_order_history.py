"""The live book can shrink without erasing historical orders or fills."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import delete, func, select

from backend.business.account import AccountSnapshot, PortfolioOrderSnapshot
from backend.infra.db.models import AccountOrderCacheModel, AccountOrderHistoryModel
from backend.infra.db.session import init_db
from backend.infra.repositories import AccountCacheRepository, AccountFactsRepository
from backend.infra.repositories.fill_record_repo import FillRecordRepository

NOW = datetime(2026, 10, 21, 6, tzinfo=UTC)
SNAPSHOT = AccountSnapshot(10000, 10000, 0, 0, 0, 0, captured_at=NOW)
ORDER = PortfolioOrderSnapshot(
    "test-1",
    "600000",
    "合成样本",
    "BUY",
    200,
    "PARTIAL",
    100,
    10,
    order_price=10,
    submitted_at=NOW,
    updated_at=NOW,
)


async def refresh(session, *orders):
    await AccountCacheRepository(session).replace_cache(
        SNAPSHOT, [], list(orders), attempted_at=NOW
    )


@pytest.mark.asyncio
async def test_history_survives_window_and_rollback_without_reopening_orders(session):
    await refresh(session, ORDER)
    await session.commit()
    filled = replace(ORDER, status="FILLED", filled_quantity=200, filled_price=9.8)
    await refresh(session, filled)
    await session.rollback()
    facts = AccountFactsRepository(session)
    assert [f.quantity for f in await facts.day_fills()] == [100]
    await refresh(session, filled)
    await refresh(session, filled)
    await refresh(session, ORDER)  # stale partial response
    await refresh(session)
    await session.commit()
    assert await AccountCacheRepository(session).list_orders(limit=20) == []
    assert (
        await AccountCacheRepository(session).count_filled_orders_on_date(NOW.date())
        == 0
    )
    (fill,) = await facts.day_fills()
    assert (fill.trade_date, fill.quantity, fill.price) == (
        date(2026, 10, 21),
        200,
        9.8,
    )
    (item,) = await FillRecordRepository(session).attributed_orders()
    assert item.status == "FILLED"


@pytest.mark.asyncio
async def test_unknown_after_disappearance_and_later_terminal_update(session):
    await refresh(session, ORDER)
    await refresh(session)
    record = FillRecordRepository(session)
    assert [o.status for o in await record.attributed_orders()] == ["UNKNOWN"]
    await refresh(
        session,
        replace(
            ORDER, status="PARTIAL_CANCELLED", submitted_at=None, filled_price=None
        ),
    )
    await refresh(session, ORDER)
    await refresh(session)
    (item,) = await record.attributed_orders()
    assert item.status == "PARTIAL_CANCELLED"
    assert item.submitted_at == NOW
    (fill,) = await AccountFactsRepository(session).day_fills()
    assert (fill.price, fill.quantity) == (10, 100)


@pytest.mark.asyncio
async def test_same_id_with_different_identity_cannot_replace_history(session):
    await refresh(session, ORDER)
    await refresh(
        session, replace(ORDER, symbol="600001", status="FILLED", filled_quantity=200)
    )
    (fill,) = await AccountFactsRepository(session).day_fills()
    assert (fill.symbol, fill.quantity) == (ORDER.symbol, 100)


@pytest.mark.asyncio
async def test_upgrade_seeds_legacy_cache_once_even_before_the_first_refresh(
    engine, session
):
    await refresh(session, replace(ORDER, status="FILLED", filled_quantity=200))
    await session.execute(delete(AccountOrderHistoryModel))
    await session.commit()
    await init_db(engine)
    await init_db(engine)
    assert (
        await session.scalar(select(func.count()).select_from(AccountOrderHistoryModel))
        == 1
    )
    await session.execute(delete(AccountOrderCacheModel))
    await session.commit()
    assert len(await AccountFactsRepository(session).day_fills()) == 1


@pytest.mark.asyncio
async def test_first_refresh_keeps_uncopied_legacy_orders(session):
    await refresh(session, ORDER)
    await session.execute(delete(AccountOrderHistoryModel))
    await session.commit()
    await refresh(
        session,
        replace(
            ORDER,
            order_id="test-2",
            filled_quantity=0,
            filled_price=None,
            status="REJECTED",
        ),
    )
    await session.commit()
    assert [
        o.order_id for o in await AccountCacheRepository(session).list_orders(limit=20)
    ] == ["test-2"]
    assert [f.quantity for f in await AccountFactsRepository(session).day_fills()] == [
        100
    ]
    assert len(await FillRecordRepository(session).attributed_orders()) == 2
