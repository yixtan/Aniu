"""Shared trading dates and unadjusted daily prices for historical equity."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date, datetime, timedelta

from backend.business.performance.service import BENCHMARK_SETTLED
from backend.business.shared.stock_api_source import (
    STOCK_API_SOURCE_OVERVIEW_REFRESH,
    stock_api_source,
)
from backend.infra.calendar import (
    MARKET_TIMEZONE,
    SUPPORTED_CALENDAR_YEARS,
    is_trading_day,
    last_trading_day_on_or_before,
)
from backend.infra.integrations.benchmark_history import parse_closes
from backend.stock_api.public import KlineRequest, StockMarketDataService

_MAX_BARS = 300
_PAUSE_SECONDS = 1.5


def trading_days(first: date, last: date) -> list[date]:
    if not set(range(first.year, last.year + 1)) <= SUPPORTED_CALENDAR_YEARS:
        raise ValueError("missing trading calendar")
    days = []
    while first <= last:
        if is_trading_day(first):
            days.append(first)
        first += timedelta(days=1)
    return days


def last_settled_day(now: datetime) -> date:
    local = now.astimezone(MARKET_TIMEZONE)
    day = local.date()
    if local.time() < BENCHMARK_SETTLED:
        day -= timedelta(days=1)
    return last_trading_day_on_or_before(day)


def price_windows(first: date, last: date) -> Iterator[tuple[date, date]]:
    # Bound by calendar days so a provider's bar cap never truncates a window.
    while first <= last:
        end = min(first + timedelta(days=_MAX_BARS - 1), last)
        yield first, end
        first = end + timedelta(days=1)


async def stock_closes(
    service: StockMarketDataService, symbols: list[str], *, first: date, last: date
) -> dict[str, dict[date, float]]:
    closes: dict[str, dict[date, float]] = {}
    pause = False
    for symbol in symbols:
        prices: dict[date, float] = {}
        for start, end in price_windows(first, last):
            if pause:
                await asyncio.sleep(_PAUSE_SECONDS)
            pause = True
            request = KlineRequest(
                symbol=symbol,
                period="day",
                adjust="none",
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                limit=_MAX_BARS,
            )
            with stock_api_source(STOCK_API_SOURCE_OVERVIEW_REFRESH):
                result = await service.execute(request)
            prices.update(
                {d: v for d, v in parse_closes(result).items() if start <= d <= end}
            )
        closes[symbol] = prices
    return closes
