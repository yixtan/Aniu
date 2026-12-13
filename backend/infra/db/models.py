"""SQLAlchemy ORM models for local persistence (SQLite by default)."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.infra.db.base import Base as Base
from backend.infra.db.base import utc_now_iso as utc_now_iso
from backend.infra.db.cancellation_model import (
    ValuationCancellationModel as ValuationCancellationModel,
)


class AuditLogModel(Base):
    """Append-only security and administrative action record."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_created", "created_at"),
        Index("idx_audit_logs_actor", "actor_name", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_ip: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class SecretStoreModel(Base):
    """Unified encrypted secret value store."""

    __tablename__ = "secret_store"
    __table_args__ = (
        UniqueConstraint(
            "namespace",
            "owner_id",
            "secret_name",
            name="uq_secret_store_ref",
        ),
        Index("idx_secret_store_owner", "namespace", "owner_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    namespace: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_name: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_value: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="local-v1", server_default="local-v1"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class AppSettingsModel(Base):
    """Single-row application settings."""

    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prompt_profile_json: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default="{}",
    )
    # One JSON object keyed by stable pipeline stage name. Model endpoints and
    # secrets stay in their normalized channel / secret tables.
    stage_settings_json: Mapped[dict[str, object]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default="{}",
    )
    dream_schedule_time: Mapped[str] = mapped_column(
        String(5), nullable=False, default="00:30", server_default="00:30"
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )

    __mapper_args__ = {"version_id_col": revision}


class ModelProfileModel(Base):
    """Saved model connection profile."""

    __tablename__ = "model_profiles"
    __table_args__ = (Index("idx_model_profiles_sort_order", "sort_order"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    protocol: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="openai_chat_completions",
    )
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_config_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )

    __mapper_args__ = {"version_id_col": revision}


class SelectedModelModel(Base):
    """Persisted selected model from one channel."""

    __tablename__ = "channel_selected_models"
    __table_args__ = (
        Index("idx_channel_selected_models_channel", "channel_profile_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_profile_id: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    provider_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_window_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_price_per_million: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_price_per_million: Mapped[float | None] = mapped_column(Float, nullable=True)
    cache_read_price_per_million: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    cache_write_price_per_million: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    thinking_efforts_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default="[]",
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class AccountCacheStateModel(Base):
    """Single-row persisted account cache state and latest overview."""

    __tablename__ = "account_cache_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    total_asset: Mapped[float | None] = mapped_column(Float, nullable=True)
    available_cash: Mapped[float | None] = mapped_column(Float, nullable=True)
    frozen_cash: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    daily_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    captured_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_refresh_attempt_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_refresh_succeeded_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_refresh_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AccountProfileCacheModel(Base):
    """Single-row persisted account profile metrics from MX."""

    __tablename__ = "account_profile_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operation_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    open_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    initial_capital: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    position_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)


class AccountPositionCacheModel(Base):
    """Current cached positions snapshot."""

    __tablename__ = "account_positions_cache"
    __table_args__ = (
        UniqueConstraint("symbol", name="uq_account_positions_cache_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    stock_name: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_cost: Mapped[float] = mapped_column(Float, nullable=False)
    current_price: Mapped[float] = mapped_column(Float, nullable=False)
    market_value: Mapped[float] = mapped_column(Float, nullable=False)
    profit_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    day_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    available_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    captured_at: Mapped[str] = mapped_column(Text, nullable=False)


class _OrderFields:
    """Fields shared by a live order and its last durable observation."""

    symbol: Mapped[str] = mapped_column(String(6), nullable=False)
    stock_name: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    filled_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    filled_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    submitted_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class AccountOrderCacheModel(_OrderFields, Base):
    """Current cached entrust/order snapshot."""

    __tablename__ = "account_orders_cache"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_account_orders_cache_order_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False)


class AccountOrderHistoryModel(_OrderFields, Base):
    """One cumulative order per broker ID, never a source of open orders."""

    __tablename__ = "account_order_history"

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)


class AccountDailyEquityModel(Base):
    """Account equity at the close or the latest intraday observation."""

    __tablename__ = "account_daily_equity"
    __table_args__ = (
        CheckConstraint(
            "source IN ('recorded', 'reconstructed')",
            name="ck_account_daily_equity_source",
        ),
    )

    trade_date: Mapped[str] = mapped_column(Text, primary_key=True)
    total_asset: Mapped[float] = mapped_column(Float, nullable=False)
    available_cash: Mapped[float] = mapped_column(Float, nullable=False)
    frozen_cash: Mapped[float] = mapped_column(Float, nullable=False)
    market_value: Mapped[float] = mapped_column(Float, nullable=False)
    captured_at: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)


class EquityRecordingStatusModel(Base):
    """Latest result of the automatic daily-equity write, separate from cache."""

    __tablename__ = "equity_recording_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_date: Mapped[str] = mapped_column(Text, nullable=False)
    attempted_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_success_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class BenchmarkDailyCloseModel(Base):
    """An index's settled daily close, kept so the curve asks upstream once."""

    __tablename__ = "benchmark_daily_closes"

    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    trade_date: Mapped[str] = mapped_column(Text, primary_key=True)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class StrategyRunModel(Base):
    """Strategy run header row."""

    __tablename__ = "strategy_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger_source: Mapped[str] = mapped_column(String(32), nullable=False)
    schedule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="RUNNING")
    current_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="Run",
    )
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    trace_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_render_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="markdown", server_default="markdown"
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Denormalized list projection — kept in sync on every run save so list
    # endpoints never parse the full trace_json payload.
    tool_calls_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    thinking_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # How much of `total_tokens` the provider served from its prompt cache,
    # which it bills at a fraction of fresh input. Zero on runs recorded
    # before this column, where the split was never kept.
    cached_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    trade_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    started_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class WatchlistItemModel(Base):
    """One company the operator follows."""

    __tablename__ = "watchlist_items"
    __table_args__ = (
        UniqueConstraint("symbol", name="uq_watchlist_items_symbol"),
        Index("idx_watchlist_items_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class MemoryItemModel(Base):
    """Current projection of one task-sourced memory."""

    __tablename__ = "memory_items"
    __table_args__ = (Index("idx_memory_items_updated", "updated_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_task_id: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_task_id: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Ids this memory was consolidated from, as a JSON array. The nightly
    # curator deletes several memories and writes one in their place; without
    # this the link between them exists only in the dream's prose.
    replaces_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )
    deleted_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class MemoryActivityModel(Base):
    """One read or write event for the memory workbench."""

    __tablename__ = "memory_activities"
    __table_args__ = (Index("idx_memory_activities_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    memory_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    task_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class MemoryDreamModel(Base):
    """One idempotent nightly memory-maintenance task."""

    __tablename__ = "memory_dreams"
    __table_args__ = (
        UniqueConstraint("target_date", name="uq_memory_dreams_target_date"),
        Index("idx_memory_dreams_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    target_date: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # Billed by the provider for this dream. A dream reads every report of the
    # day and the whole memory library, so it is one of the larger single
    # spends of the day, and it was invisible until this column existed.
    total_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # The cached part of that total. A dream re-sends the whole library every
    # turn, so most of its spend is the same prefix over and over: on
    # 2026-09-16 the provider served 1.81M of its 2.10M from cache.
    cached_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Which channel was asked. Nullable because every dream from before this
    # column answered "unknown", and unknown is a real answer here — nothing
    # else stored about a dream says where it ran.
    channel_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class StrategyScheduleModel(Base):
    """Persisted schedule row."""

    __tablename__ = "strategy_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Every row that predates this column is a market-analysis schedule, which
    # is what the domain used to hardcode; the default keeps them reading back
    # as themselves.
    task_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="market_analysis",
        server_default="market_analysis",
    )
    interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=15, server_default="15"
    )
    custom_schedule_times_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    runtime_synced_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class TaskLeaseModel(Base):
    """Short-lived ownership lease shared by schedulers and workers."""

    __tablename__ = "task_leases"

    lease_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    lease_expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class RunJobModel(Base):
    """Durable execution job for one strategy run (SQLite lease worker)."""

    __tablename__ = "run_jobs"
    __table_args__ = (
        UniqueConstraint("active_guard", name="uq_run_jobs_active_guard"),
        Index("idx_run_jobs_status_available", "status", "available_at"),
        Index("idx_run_jobs_lease", "status", "lease_expires_at"),
    )

    run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("strategy_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    available_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 1 while job is active (PENDING/LEASED/CANCEL_REQUESTED); NULL when terminal.
    active_guard: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class ExposureCapModel(Base):
    """What one run said it may hold today, before it traded.

    Its own table, and one row per run rather than one standing value: the
    point of the record is the series. A single mutable number answers "what
    is the cap" and nothing else; a row per run answers whether it ever moves,
    against what, and at what cost.
    """

    __tablename__ = "exposure_caps"
    __table_args__ = (Index("idx_exposure_caps_declared", "declared_at", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("strategy_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    cap_pct: Mapped[float] = mapped_column(Float, nullable=False)
    basis: Mapped[str] = mapped_column(Text, nullable=False)
    changed_from: Mapped[str] = mapped_column(Text, nullable=False)
    # What the cap cost today. Recorded once in six days as prose in a memory;
    # a column is the difference between an anecdote and a series.
    forgone: Mapped[str] = mapped_column(Text, nullable=False)
    declared_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class OpenFindingModel(Base):
    """An objection a run must answer until a person closes it."""

    __tablename__ = "open_findings"
    __table_args__ = (Index("idx_open_findings_status", "status", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("run_evaluations.id", ondelete="SET NULL"),
        nullable=True,
    )
    finding: Mapped[str] = mapped_column(Text, nullable=False)
    # What would settle it. Required, because an objection nobody can settle
    # is paid for in every future run and never leaves the list.
    resolution_test: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")
    dispositions_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    closed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How and why it closed. Nullable because rows closed before these existed
    # have no answer, and inventing one for them would be worse than the gap.
    closing_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    closing_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class RunEvaluationModel(Base):
    """One independent review of a finished run.

    Its own table rather than a row in `strategy_runs`: an evaluation is not a
    scheduled event, and the runs page draws a day's timetable from that table.
    Nor does it hold the trading account, so it never becomes a run job and
    never takes `active_guard`.
    """

    __tablename__ = "run_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("strategy_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    questions: Mapped[str | None] = mapped_column(Text, nullable=True)
    answers: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the operator wanted asked, if anything. Written at request time and
    # never after, so a review that asked something unusual can be read back
    # with the reason it did.
    operator_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the review comes to, in ordinary words. Its own column rather than
    # the opening lines of `answers`, because a cap is the only thing that has
    # ever kept a model's prose short.
    digest: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Drafts, not findings: a row here binds no run to anything until someone
    # raises it, which is why they live with the review and not in
    # `open_findings`.
    candidates_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    cached_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class ToolInvocationModel(Base):
    """At-most-once execution record for external write tools."""

    __tablename__ = "tool_invocations"

    run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("strategy_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tool_call_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class StockApiCallLogModel(Base):
    """One persisted user-visible data-interface tool invocation."""

    __tablename__ = "stock_api_call_logs"
    __table_args__ = (
        Index("idx_stock_api_call_logs_created", "created_at"),
        Index(
            "idx_stock_api_call_logs_provider_operation",
            "provider",
            "operation_id",
            "created_at",
        ),
        Index("idx_stock_api_call_logs_status", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    response_characters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class LocalIdentityModel(Base):
    """Singleton local identity (always primary key 1)."""

    __tablename__ = "local_identity"
    __table_args__ = (CheckConstraint("id = 1", name="ck_local_identity_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class AuthSessionModel(Base):
    """Server-side session row for the singleton local account."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        Index("idx_auth_sessions_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    csrf_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    credential_fingerprint: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="",
        server_default="",
    )
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class NotificationChannelModel(Base):
    """One configured push target; the endpoint lives in ``secret_store``."""

    __tablename__ = "notification_channels"
    __table_args__ = (
        UniqueConstraint("name", name="uq_notification_channels_name"),
        Index("idx_notification_channels_enabled", "enabled"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    subscribed_events: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    body_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_hint: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class NotificationFillWatermarkModel(Base):
    """Filled quantity already announced for one upstream order.

    The account order cache is deleted and rebuilt on every refresh, so the
    watermark cannot live there or every refresh would re-notify the same fill.
    """

    __tablename__ = "notification_fill_watermarks"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_notification_fill_watermarks_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    announced_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class NotificationDeliveryModel(Base):
    """One recorded push attempt.

    Channel name and kind are snapshotted instead of joined so the history
    survives deletion of the channel it went through; ``channel_id`` is kept
    only as a weak reference and carries no foreign key.
    """

    __tablename__ = "notification_deliveries"
    __table_args__ = (Index("idx_notification_deliveries_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel_name: Mapped[str] = mapped_column(String(64), nullable=False)
    channel_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    event_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class EmailDeliverySettingsModel(Base):
    """Singleton run-report email configuration (always primary key 1)."""

    __tablename__ = "email_delivery_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_email_delivery_settings_singleton"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sender: Mapped[str] = mapped_column(String(254), nullable=False)
    recipient: Mapped[str] = mapped_column(String(254), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    api_key_last_four: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class AwayModeModel(Base):
    """Singleton away-mode switch (always primary key 1).

    ``active_date`` holds the market day the switch was turned on for, as
    ``YYYY-MM-DD``.  Storing the day instead of a flag is what makes away mode
    expire at midnight without a job having to run.
    """

    __tablename__ = "away_mode"
    __table_args__ = (CheckConstraint("id = 1", name="ck_away_mode_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    updated_at: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso,
    )


class OrderDirectiveHistoryModel(Base):
    """A directive that used to be in force, kept for the run that comes next.

    Deliberately not unique on `order_id`: the same order is spoken about by
    every run that sees it resting, and the sequence of those statements is the
    whole point. Rows are appended when a run replaces the standing plan and
    are never updated afterwards.
    """

    __tablename__ = "order_directive_history"
    __table_args__ = (
        Index("idx_order_directive_history_run", "issued_by_run_id"),
        Index("idx_order_directive_history_superseded", "superseded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False, default="")
    stock_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    issued_by_run_id: Mapped[int] = mapped_column(Integer, nullable=False)
    cancel_if_price_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancel_if_price_below: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancel_if_unfilled_after: Mapped[str | None] = mapped_column(
        String(5), nullable=True
    )
    reprice_new_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    reprice_max_times: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reprice_when_price_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    reprice_when_price_below: Mapped[float | None] = mapped_column(Float, nullable=True)
    repriced_times: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rejected_reason: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    issued_at: Mapped[str] = mapped_column(Text, nullable=False, default="")
    superseded_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )
    superseded_by_run_id: Mapped[int] = mapped_column(Integer, nullable=False)


class OrderDirectiveModel(Base):
    """What the most recent run decided about one resting order.

    Replaced wholesale by each run rather than appended to: the table holds the
    directives in force right now, and nothing else. Superseded rows move to
    `order_directive_history`, which is never read as authority — the two
    cannot disagree about which is current because only one of them ever
    answers that question.

    They used to be discarded on the grounds that each run's trace already
    holds the history. The trace does, but nothing that needs the history can
    read a trace: on 2026-09-15 a run cancelled an order because the standing
    plan said 190 invalidated the thesis, and twenty minutes later the next
    analysis re-placed the same order larger, having no way to learn that the
    condition had fired.
    """

    __tablename__ = "order_directives"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_order_directives_order_id"),
        Index("idx_order_directives_run", "issued_by_run_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(6), nullable=False, default="")
    stock_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    issued_by_run_id: Mapped[int] = mapped_column(Integer, nullable=False)
    cancel_if_price_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancel_if_price_below: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Stored as HH:MM rather than a timestamp: the condition is a time of the
    # trading day, and an order does not outlive the day it was placed in.
    cancel_if_unfilled_after: Mapped[str | None] = mapped_column(
        String(5), nullable=True
    )
    reprice_new_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    reprice_max_times: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reprice_when_price_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    reprice_when_price_below: Mapped[float | None] = mapped_column(Float, nullable=True)
    repriced_times: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rejected_reason: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    issued_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
