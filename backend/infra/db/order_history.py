"""Persist cumulative fills separately from the broker's sliding order window."""

from __future__ import annotations

from sqlalchemy import case, func, or_, select, true, union_all
from sqlalchemy.dialects.sqlite import Insert, insert
from sqlalchemy.sql import Subquery

from backend.infra.db.models import AccountOrderCacheModel as Cache
from backend.infra.db.models import AccountOrderHistoryModel as History

_TERMINAL = ("FILLED", "CANCELLED", "PARTIAL_CANCELLED", "REJECTED")
_FIELDS = tuple(History.__table__.columns.keys())


def archive_cached_orders(*, seed_only: bool = False) -> Insert:
    """Seed on upgrade and merge one complete refresh with a single statement."""
    # SQLite needs a WHERE in INSERT ... SELECT to disambiguate ON CONFLICT.
    source = select(*(getattr(Cache, key) for key in _FIELDS)).where(true())
    stmt = insert(History).from_select(_FIELDS, source)
    if seed_only:
        return stmt.on_conflict_do_nothing(index_elements=[History.order_id])
    new = stmt.excluded
    old = History
    more = new.filled_quantity > old.filled_quantity
    final = new.status.in_(_TERMINAL)
    was_final = old.status.in_(_TERMINAL)
    newer = (old.updated_at.is_(None)) | (
        func.julianday(new.updated_at) >= func.julianday(old.updated_at)
    )
    # An old response can omit fields or show an earlier partial fill.
    # A previous average price cannot be applied to a larger fill.
    price = case(
        (more, new.filled_price),
        else_=func.coalesce(new.filled_price, old.filled_price),
    )
    same_order = (
        (new.symbol == old.symbol)
        & (new.direction == old.direction)
        & (new.quantity == old.quantity)
        & or_(
            old.submitted_at.is_(None),
            new.submitted_at.is_(None),
            func.julianday(old.submitted_at) == func.julianday(new.submitted_at),
        )
        & or_(
            old.order_price.is_(None),
            new.order_price.is_(None),
            old.order_price == new.order_price,
        )
    )
    return stmt.on_conflict_do_update(
        index_elements=[old.order_id],
        set_={
            "status": new.status,
            "filled_quantity": new.filled_quantity,
            "filled_price": price,
            "order_price": func.coalesce(old.order_price, new.order_price),
            "submitted_at": func.coalesce(old.submitted_at, new.submitted_at),
            "updated_at": func.coalesce(new.updated_at, old.updated_at),
        },
        where=(
            same_order
            & (new.filled_quantity >= old.filled_quantity)
            & (~was_final | (old.status == new.status) | (more & final))
            & (
                more
                | (final & ~was_final)
                | (
                    newer
                    & (
                        (new.status != old.status)
                        | (
                            new.filled_price.is_not(None)
                            & new.filled_price.is_distinct_from(old.filled_price)
                        )
                        | (old.submitted_at.is_(None) & new.submitted_at.is_not(None))
                        | (old.order_price.is_(None) & new.order_price.is_not(None))
                    )
                )
            )
        ),
    )


def historical_orders() -> Subquery:
    """Include unarchived cache rows once. Never claim a vanished order is open."""
    live = select(Cache.order_id).where(Cache.order_id == History.order_id).exists()
    status = case(
        (History.status.in_(_TERMINAL) | live, History.status),
        else_="UNKNOWN",
    ).label("status")
    kept = select(
        *(status if key == "status" else getattr(History, key) for key in _FIELDS)
    )
    archived = select(History.order_id).where(History.order_id == Cache.order_id)
    fresh = select(*(getattr(Cache, key) for key in _FIELDS)).where(~archived.exists())
    return union_all(kept, fresh).subquery()
