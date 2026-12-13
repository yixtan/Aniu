"""Single process runtime and composition root."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from backend.bootstrap.runtime_config import RuntimeConfig
from backend.business.account.runtime import AccountRefreshGate
from backend.business.account.service import AccountAppService
from backend.business.auth.service import AuthAppService, AuthLoginThrottle
from backend.business.away import AwayModeService
from backend.business.dreams.service import DreamService
from backend.business.evaluations import EvaluationService
from backend.business.fill_record import FillRecordService
from backend.business.market import MarketOverviewQueryPort
from backend.business.memories.service import MemoryService
from backend.business.notifications.service import NotificationService
from backend.business.open_findings import OpenFindingService
from backend.business.performance import PerformanceService
from backend.business.reports.service import ReportMailService
from backend.business.runs.abort_registry import ActiveRunAbortRegistry
from backend.business.runs.executor import RunExecutor
from backend.business.runs.reconciliation import ExecutionCheckQueryPort
from backend.business.runs.service import RunService
from backend.business.schedules.service import ScheduleAppService
from backend.business.settings.channels import ModelChannelService
from backend.business.settings.resolver import ModelSelectionResolver
from backend.business.settings.service import SettingsService
from backend.business.stock_api_logs.models import StockApiToolCall
from backend.business.stock_api_logs.service import StockApiLogService
from backend.business.system_status import SystemStatusService
from backend.business.watchlist import WatchlistService
from backend.infra.calendar import (
    TradingCalendar2026,
    cancellations_accepted,
    is_market_session_open,
)
from backend.infra.integrations.agent_runner import AgentRunnerFactoryAdapter
from backend.infra.integrations.agent_runtime import AgentRuntimeFactory
from backend.infra.integrations.benchmark_history import PublicBenchmarkHistory
from backend.infra.integrations.daily_equity_recorder import DailyEquityRecorder
from backend.infra.integrations.dream_agent import DreamAgentRunner
from backend.infra.integrations.email import ResendReportMailer
from backend.infra.integrations.email.run_report_query import RunReportQuery
from backend.infra.integrations.evaluation_agent import (
    EvaluationAgent,
    EvaluationContextReader,
)
from backend.infra.integrations.execution_check import ExecutionCheckQuery
from backend.infra.integrations.notifications import (
    RoutingNotificationSender,
    TradeNotificationDispatcher,
)
from backend.infra.integrations.run_exposure_cap import RecentExposureCapsQuery
from backend.infra.integrations.run_open_findings import RunOpenFindingsQuery
from backend.infra.integrations.run_order_plan import RunOrderPlanQuery
from backend.infra.integrations.run_watchlist import RunWatchlistQuery
from backend.infra.integrations.watchlist_stock_names import QuoteStockNameLookup
from backend.infra.repositories import (
    AccountCacheRepository,
    AccountFactsRepository,
    BenchmarkCloseRepository,
    DailyEquityRepository,
    MemoryDreamRepository,
    MemoryRepository,
    ModelProfileRepository,
    NotificationChannelRepository,
    NotificationDeliveryRepository,
    RunJobRepository,
    RunRepository,
    ScheduleRepository,
    SelectedModelRepository,
    SettingsRepository,
    StockApiCallLogRepository,
    SystemStatusRepository,
    WatchlistRepository,
)
from backend.infra.repositories.auth_repo import (
    AuthSessionRepository,
    LocalIdentityRepository,
)
from backend.infra.repositories.away_mode_repo import AwayModeRepository
from backend.infra.repositories.email_settings_repo import EmailSettingsRepository
from backend.infra.repositories.exposure_cap_repo import ExposureCapRepository
from backend.infra.repositories.fill_record_repo import FillRecordRepository
from backend.infra.repositories.open_finding_repo import OpenFindingRepository
from backend.infra.repositories.run_evaluation_repo import RunEvaluationRepository
from backend.infra.security import SecretCodec
from backend.infra.security.password_hasher import hash_password, verify_password
from backend.stock_api import MxClients
from backend.stock_api.public import PublicMarketOverviewQuery, StockMarketDataService

if TYPE_CHECKING:
    from backend.api.sse import StreamHub
    from backend.infra.integrations.models_dev_catalog import ModelsDevCatalog
    from backend.infra.scheduler import JobRunner
    from backend.infra.workers.evaluation_worker import EvaluationWorker
    from backend.infra.workers.memory_dream_worker import MemoryDreamWorker
    from backend.infra.workers.run_worker import RunWorker
    from backend.infra.workers.summary_worker import SummaryWorker
    from backend.llm import LLMClient, ModelConnectivityTester


logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AppRuntime:
    """All process-scoped state plus request-scope service factories."""

    config: RuntimeConfig
    abort_registry: ActiveRunAbortRegistry = field(
        default_factory=ActiveRunAbortRegistry
    )
    account_refresh_gate: AccountRefreshGate = field(default_factory=AccountRefreshGate)
    auth_login_throttle: AuthLoginThrottle = field(default_factory=AuthLoginThrottle)
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None
    equity_backfill_task: asyncio.Task[None] | None = None
    stream_hub: StreamHub | None = None
    llm_client: LLMClient | None = None
    model_connectivity_tester: ModelConnectivityTester | None = None
    run_worker: RunWorker | None = None
    dream_worker: MemoryDreamWorker | None = None
    summary_worker: SummaryWorker | None = None
    evaluation_worker: EvaluationWorker | None = None
    job_runner: JobRunner | None = None
    mx_http_client: httpx.AsyncClient | None = None
    mx_clients: MxClients | None = None
    public_stock_http_client: httpx.AsyncClient | None = None
    public_stock_data: StockMarketDataService | None = None
    notification_http_client: httpx.AsyncClient | None = None
    email_http_client: httpx.AsyncClient | None = None
    notification_dispatcher: TradeNotificationDispatcher | None = None
    stock_api_log_write_lock: asyncio.Lock = field(
        default_factory=asyncio.Lock,
        repr=False,
    )
    models_dev_catalog: ModelsDevCatalog | None = None
    secret_codec: SecretCodec = field(default_factory=SecretCodec)
    _mx_api_key: str | None = field(default=None, init=False, repr=False)
    _mx_api_key_loaded: bool = field(default=False, init=False, repr=False)
    daily_equity_recorder: DailyEquityRecorder | None = None

    def require_daily_equity_recorder(self) -> DailyEquityRecorder:
        if self.daily_equity_recorder is None:
            self.daily_equity_recorder = DailyEquityRecorder(
                self.require_session_factory()
            )
        return self.daily_equity_recorder

    def require_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self.session_factory is None:
            raise RuntimeError("database session factory is not initialized")
        return self.session_factory

    def require_stream_hub(self) -> StreamHub:
        if self.stream_hub is None:
            raise RuntimeError("stream hub is not initialized")
        return self.stream_hub

    def require_llm_client(self) -> LLMClient:
        if self.llm_client is None:
            raise RuntimeError("LLM client is not initialized")
        return self.llm_client

    def require_model_connectivity_tester(self) -> ModelConnectivityTester:
        if self.model_connectivity_tester is None:
            raise RuntimeError("model connectivity tester is not initialized")
        return self.model_connectivity_tester

    def require_job_runner(self) -> JobRunner:
        if self.job_runner is None:
            raise RuntimeError("job runner is not initialized")
        return self.job_runner

    def require_mx_http_client(self) -> httpx.AsyncClient:
        if self.mx_http_client is None:
            raise RuntimeError("MX HTTP client is not initialized")
        return self.mx_http_client

    async def _resolve_mx_api_key(self) -> str | None:
        if self._mx_api_key_loaded:
            return self._mx_api_key
        async with self.require_session_factory()() as session:
            settings = await SettingsRepository(
                session, secret_codec=self.secret_codec
            ).get()
        self._mx_api_key = settings.mx_api_key if settings is not None else None
        self._mx_api_key_loaded = True
        return self._mx_api_key

    def invalidate_mx_api_key(self) -> None:
        self._mx_api_key_loaded = False

    async def _record_stock_api_tool_call(self, call: StockApiToolCall) -> None:
        try:
            # SQLite has one writer. Agent tool calls can run in parallel, so
            # their log commits share one process-local writer gate.
            async with self.stock_api_log_write_lock:
                async with self.require_session_factory()() as session:
                    await StockApiCallLogRepository(session).append(call)
                    await session.commit()
        except Exception:
            logger.exception(
                "failed to persist data-interface tool invocation log",
                extra={"tool_source": call.tool_source, "tool_id": call.tool_id},
            )

    def require_mx_clients(self) -> MxClients:
        if self.mx_clients is None:
            self.mx_clients = MxClients.create(
                api_key_resolver=self._resolve_mx_api_key,
                http_client=self.require_mx_http_client(),
            )
        return self.mx_clients

    def require_public_stock_data(self) -> StockMarketDataService:
        if self.public_stock_data is None:
            if self.public_stock_http_client is None:
                raise RuntimeError("public stock HTTP client is not initialized")
            self.public_stock_data = StockMarketDataService.create(
                http_client=self.public_stock_http_client,
            )
        return self.public_stock_data

    def require_notification_sender(self) -> RoutingNotificationSender:
        if self.notification_http_client is None:
            raise RuntimeError("notification HTTP client is not initialized")
        return RoutingNotificationSender.create(self.notification_http_client)

    def require_notification_dispatcher(self) -> TradeNotificationDispatcher:
        if self.notification_dispatcher is None:
            self.notification_dispatcher = TradeNotificationDispatcher(
                session_factory=self.require_session_factory(),
                sender=self.require_notification_sender(),
                names=self._optional_stock_names(),
            )
        return self.notification_dispatcher

    def _optional_stock_names(self) -> QuoteStockNameLookup | None:
        """Name lookup for pushes, or nothing if quotes are not wired.

        A runtime assembled without the public stock client still pushes; the
        message just carries the code alone, which is what it did before.
        """

        try:
            return QuoteStockNameLookup(self.require_public_stock_data())
        except RuntimeError:
            return None

    def optional_notification_dispatcher(self) -> TradeNotificationDispatcher | None:
        """Dispatcher for callers that must still work without push wiring.

        Account reads and run execution are useful on their own, so a runtime
        assembled without the notification transport degrades to no pushes
        instead of failing.
        """

        if self.session_factory is None or self.notification_http_client is None:
            return None
        return self.require_notification_dispatcher()

    def notification_service(self, session: AsyncSession) -> NotificationService:
        return NotificationService(
            channel_repo=NotificationChannelRepository(session),
            sender=self.require_notification_sender(),
            delivery_repo=NotificationDeliveryRepository(session),
            committer=session,
        )

    def report_mail_service(self, session: AsyncSession) -> ReportMailService:
        if self.email_http_client is None:
            raise RuntimeError("email HTTP client is not initialized")
        return ReportMailService(
            settings_repo=EmailSettingsRepository(session),
            run_report_query=RunReportQuery(RunRepository(session)),
            mailer=ResendReportMailer(self.email_http_client),
            committer=session,
        )

    def optional_away_mode_service(
        self, session: AsyncSession
    ) -> AwayModeService | None:
        """Away mode for callers that must still work without mail wiring.

        A run executes perfectly well with no mail transport configured, so a
        runtime assembled without one loses the automatic report and nothing
        else.
        """

        if self.email_http_client is None:
            return None
        return self.away_mode_service(session)

    def away_mode_service(self, session: AsyncSession) -> AwayModeService:
        return AwayModeService(
            repo=AwayModeRepository(session),
            mailer=self.report_mail_service(session),
            committer=session,
        )

    def watchlist_service(self, session: AsyncSession) -> WatchlistService:
        """The operator's followed companies.

        Naming a symbol needs live quotes, so this requires the public stock
        data service the same way the market pages do.
        """

        return WatchlistService(
            WatchlistRepository(session),
            names=QuoteStockNameLookup(self.require_public_stock_data()),
            committer=session,
        )

    def system_status_service(self, session: AsyncSession) -> SystemStatusService:
        return SystemStatusService(SystemStatusRepository(session))

    def market_overview_query(self) -> MarketOverviewQueryPort:
        return PublicMarketOverviewQuery(self.require_public_stock_data())

    def stock_api_log_service(self, session: AsyncSession) -> StockApiLogService:
        return StockApiLogService(StockApiCallLogRepository(session))

    def memory_service(self, session: AsyncSession) -> MemoryService:
        return MemoryService(MemoryRepository(session), committer=session)

    def auth_service(self, session: AsyncSession) -> AuthAppService:
        return AuthAppService(
            identity_repo=LocalIdentityRepository(session),
            session_repo=AuthSessionRepository(session),
            password_hasher=hash_password,
            password_verifier=verify_password,
            login_throttle=self.auth_login_throttle,
            configured_token=self.config.auth_token,
            committer=session,
        )

    def settings_service(self, session: AsyncSession) -> SettingsService:
        return SettingsService(
            settings_repo=SettingsRepository(session, secret_codec=self.secret_codec),
            model_profile_repo=ModelProfileRepository(
                session, secret_codec=self.secret_codec
            ),
            selected_model_repo=SelectedModelRepository(session),
            committer=session,
        )

    def model_channel_service(self, session: AsyncSession) -> ModelChannelService:
        profiles = ModelProfileRepository(session, secret_codec=self.secret_codec)
        selected = SelectedModelRepository(session)
        return ModelChannelService(
            settings_repo=SettingsRepository(session, secret_codec=self.secret_codec),
            model_profile_repo=profiles,
            selected_model_repo=selected,
            model_resolver=ModelSelectionResolver(
                model_profile_repo=profiles,
                selected_model_repo=selected,
            ),
            model_connectivity_tester=self.require_model_connectivity_tester(),
            models_dev_catalog=self.models_dev_catalog,
            committer=session,
        )

    def schedule_service(self, session: AsyncSession) -> ScheduleAppService:
        return ScheduleAppService(
            schedule_repo=ScheduleRepository(session),
            committer=session,
            schedule_runner=self.require_job_runner(),
        )

    async def account_service(self, session: AsyncSession) -> AccountAppService:
        return AccountAppService(
            portfolio_client=self.require_mx_clients().portfolio,
            account_cache_repo=AccountCacheRepository(session),
            committer=session,
            trading_calendar=TradingCalendar2026(),
            refresh_gate=self.account_refresh_gate,
            fill_notifier=self.optional_notification_dispatcher(),
            equity_recorder=self.require_daily_equity_recorder(),
        )

    def performance_service(self, session: AsyncSession) -> PerformanceService:
        return PerformanceService(
            equity_repo=DailyEquityRepository(session),
            recording_status=self.require_daily_equity_recorder(),
            benchmark_repo=BenchmarkCloseRepository(session),
            benchmark_history=PublicBenchmarkHistory(self.require_public_stock_data()),
            account_facts=AccountFactsRepository(session),
            trading_calendar=TradingCalendar2026(),
            committer=session,
        )

    def execution_check_query(self, session: AsyncSession) -> ExecutionCheckQueryPort:
        return ExecutionCheckQuery(session)

    def run_service(self, session: AsyncSession) -> RunService:
        stream_hub = self.require_stream_hub()
        return RunService(
            run_repo=RunRepository(session),
            settings_repo=SettingsRepository(session, secret_codec=self.secret_codec),
            model_profile_repo=ModelProfileRepository(
                session, secret_codec=self.secret_codec
            ),
            selected_model_repo=SelectedModelRepository(session),
            run_job_repo=RunJobRepository(session),
            abort_registry=self.abort_registry,
            committer=session,
            snapshot_publisher=stream_hub.publish_snapshot,
            has_subscribers=stream_hub.has_subscribers,
        )

    def dream_query_service(self, session: AsyncSession) -> DreamService:
        # The manual button picks its day the same way the schedule does —
        # newest run day still without a dream, else the newest run day.
        # Without run history it would silently fall back to "yesterday".
        return DreamService(
            repository=MemoryDreamRepository(session),
            committer=session,
            run_days=RunRepository(session),
        )

    def dream_service(self, session: AsyncSession) -> DreamService:
        profiles = ModelProfileRepository(session, secret_codec=self.secret_codec)
        selected = SelectedModelRepository(session)
        return DreamService(
            repository=MemoryDreamRepository(session),
            agent=DreamAgentRunner(
                llm_client=self.require_llm_client(),
                runtime_factory=AgentRuntimeFactory(
                    model_profile_repo=profiles,
                    selected_model_repo=selected,
                    session_factory=self.require_session_factory(),
                ),
                settings_repo=SettingsRepository(
                    session, secret_codec=self.secret_codec
                ),
                session_factory=self.require_session_factory(),
            ),
            committer=session,
            run_days=RunRepository(session),
        )

    def open_finding_service(self, session: AsyncSession) -> OpenFindingService:
        return OpenFindingService(
            OpenFindingRepository(session),
            committer=session,
        )

    def evaluation_query_service(self, session: AsyncSession) -> EvaluationService:
        """What the HTTP layer needs: request one, read the last one.

        No evaluator, so no LLM client — the request side only writes a
        pending row and hands its id to the worker, which builds its own
        service on its own session when it actually runs the review.
        """

        return EvaluationService(
            RunEvaluationRepository(session),
            committer=session,
        )

    def evaluation_service(self, session: AsyncSession) -> EvaluationService:
        """The evaluation lane's session-scoped half.

        No mx clients and no tool registry reach the reviewer: it reads a
        finished run's own report and the account's order record, both out of
        this database, and writes only its own row.
        """

        run_repo = RunRepository(session)
        fill_records = FillRecordService(FillRecordRepository(session))
        return EvaluationService(
            RunEvaluationRepository(session),
            EvaluationAgent(
                llm_client=self.require_llm_client(),
                runtime_factory=AgentRuntimeFactory(
                    model_profile_repo=ModelProfileRepository(session),
                    selected_model_repo=SelectedModelRepository(session),
                    session_factory=self.require_session_factory(),
                ),
                settings_repo=SettingsRepository(session),
                context_reader=EvaluationContextReader(
                    report_for_run=run_repo.report_for_run,
                    fill_record_for_run=fill_records.for_run,
                ),
                open_findings=RunOpenFindingsQuery(self.require_session_factory()),
                exposure_caps=ExposureCapRepository(session),
            ),
            committer=session,
        )

    def run_executor(self, session: AsyncSession) -> RunExecutor:
        profiles = ModelProfileRepository(session, secret_codec=self.secret_codec)
        selected = SelectedModelRepository(session)
        stream_hub = self.require_stream_hub()
        clients = self.require_mx_clients()
        agent_factory = AgentRunnerFactoryAdapter(
            self.require_llm_client(),
            AgentRuntimeFactory(
                model_profile_repo=profiles,
                selected_model_repo=selected,
                mx_research_client=clients.research,
                mx_portfolio_client=clients.portfolio,
                mx_trading_client=clients.trading,
                public_stock_data=self.require_public_stock_data(),
                session_factory=self.require_session_factory(),
            ),
            invocation_session_factory=self.require_session_factory(),
            stock_api_tool_call_logger=self._record_stock_api_tool_call,
        )
        return RunExecutor(
            run_repo=RunRepository(session),
            committer=session,
            snapshot_publisher=stream_hub.publish_snapshot,
            has_subscribers=stream_hub.has_subscribers,
            trace_step_delta_publisher=stream_hub.publish_trace_step_delta,
            agent_runner_factory=agent_factory,
            market_session_is_open=is_market_session_open,
            cancellations_accepted=cancellations_accepted,
            abort_registry=self.abort_registry,
            notifier=self.optional_notification_dispatcher(),
            watchlist=RunWatchlistQuery(self.require_session_factory()),
            order_plan=RunOrderPlanQuery(
                self.require_session_factory(),
                clients.portfolio,
                self.require_public_stock_data(),
                clients.trading,
            ),
            open_findings=RunOpenFindingsQuery(self.require_session_factory()),
            exposure_caps=RecentExposureCapsQuery(self.require_session_factory()),
            run_completion_hook=self.optional_away_mode_service(session),
        )
