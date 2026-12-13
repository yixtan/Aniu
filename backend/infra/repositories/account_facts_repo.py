"""What the account history says about where its return curve starts and moves."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.business.account import PortfolioOrderSnapshot
from backend.business.performance import AccountStart, DayFill
from backend.infra.db.models import AccountProfileCacheModel
from backend.infra.db.order_history import historical_orders

_MARKET_TIMEZONE = ZoneInfo("Asia/Shanghai")


class AccountFactsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def account_start(self) -> AccountStart | None:
        profile = (
            await self._session.scalars(select(AccountProfileCacheModel).limit(1))
        ).first()
        if (
            profile is None
            or not profile.open_date
            or profile.initial_capital is None
            or profile.initial_capital <= 0
        ):
            return None
        return AccountStart(
            open_date=date.fromisoformat(profile.open_date[:10]),
            initial_capital=float(profile.initial_capital),
        )

    async def day_fills(
        self,
        *,
        latest: list[PortfolioOrderSnapshot] | None = None,
        strict: bool = False,
    ) -> list[DayFill]:
        """Overlay cumulative fills by ID without changing the live cache."""
        history = historical_orders()
        orders = await self._session.execute(
            select(history)
            .where(history.c.filled_quantity > 0)
            .order_by(history.c.submitted_at, history.c.order_id)
        )
        fills: dict[str, DayFill] = {}
        for order in orders:
            placed = order.submitted_at or order.updated_at
            if not placed or order.filled_price is None:
                if strict:
                    raise ValueError("incomplete archived fill")
                continue
            fills[order.order_id] = DayFill(
                trade_date=datetime.fromisoformat(placed)
                .astimezone(_MARKET_TIMEZONE)
                .date(),
                symbol=order.symbol,
                stock_name=order.stock_name,
                direction=order.direction,
                quantity=int(order.filled_quantity),
                price=float(order.filled_price),
            )
        seen: set[str] = set()
        for item in latest or []:
            if item.order_id in seen:
                raise ValueError("duplicate broker order")
            seen.add(item.order_id)
            old = fills.get(item.order_id)
            if old and (
                item.symbol != old.symbol
                or item.direction != old.direction
                or item.filled_quantity < old.quantity
                or (
                    item.submitted_at is not None
                    and item.submitted_at.astimezone(_MARKET_TIMEZONE).date()
                    != old.trade_date
                )
            ):
                raise ValueError("conflicting broker order")
            if not item.filled_quantity:
                continue
            stamp = item.submitted_at or item.updated_at
            if item.filled_price is None or (not old and not stamp):
                raise ValueError("incomplete broker fill")
            if old:
                day = old.trade_date
            else:
                assert stamp is not None
                day = stamp.astimezone(_MARKET_TIMEZONE).date()
            fills[item.order_id] = DayFill(
                day,
                item.symbol,
                item.stock_name,
                item.direction,
                item.filled_quantity,
                item.filled_price,
            )
        return list(fills.values())
