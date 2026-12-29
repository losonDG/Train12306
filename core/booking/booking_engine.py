"""Booking Engine — state machine that orchestrates the entire booking flow.

Runs on a dedicated QThread. Communicates with the GUI exclusively
through PySide6 signals (thread-safe).

State machine:
    IDLE → LOGGING_IN → QUERYING → SUBMITTING_ORDER → WAITING_QUEUE
    → COMPLETED / FAILED (terminal states)

On failure in QUERYING/SUBMITTING, retries definite booking failures.
"""

import threading
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional, Callable

from PySide6.QtCore import QObject, Signal

from loguru import logger

from config.settings import settings as app_settings
from core.session_manager import SessionManager
from core.api_client import APIClient, RateLimitError
from core.booking.query_engine import QueryEngine, QueryError
from core.booking.sale_schedule import presale_wait_seconds, next_sale_seconds
from core.booking.sale_query_hedge import hedged_query
from core.booking.order_submitter import OrderSubmitter, OrderResult
from core.booking.order_intent import OrderIntentStore
from core.monitor.rate_limiter import RateLimiter
from core.notification.base import BaseNotifier
from utils.station_parser import StationParser
from utils.ticket_parser import TicketInfo


class BookingState(Enum):
    IDLE = auto()
    LOGGING_IN = auto()
    LOGGED_IN = auto()
    QUERYING = auto()
    SUBMITTING_ORDER = auto()
    WAITING_QUEUE = auto()
    COMPLETED = auto()
    FAILED = auto()
    STOPPED = auto()


@dataclass
class TaskConfig:
    """Configuration for a single booking task."""
    task_id: str = ""
    task_name: str = ""
    account_name: str = "default"
    from_station: str = ""
    to_station: str = ""
    date_start: str = ""            # YYYY-MM-DD
    date_end: str = ""              # YYYY-MM-DD (same as start for single-day)
    seat_types: list[str] = field(default_factory=lambda: ["二等座", "一等座"])
    train_filter: str = ""          # e.g. "G*" or "G1*,D*"
    passengers: list[str] = field(default_factory=list)
    auto_book: bool = True
    query_interval: float = 1.0     # seconds between polls


class BookingEngine(QObject):
    """State machine for one booking task. Runs on a QThread.

    Connects to GUI via Qt signals (thread-safe).
    """

    # ---- Signals (emitted from worker thread) ----
    status_changed = Signal(str, str)       # (task_id, new_state)
    log_message = Signal(str, str, str)     # (task_id, level, message)
    ticket_found = Signal(str, dict)        # (task_id, ticket_info_dict)
    booking_result = Signal(str, bool, str) # (task_id, success, message)
    progress_update = Signal(str, int, int) # (task_id, current_query, total_queries)
    query_result = Signal(str, int, int, str)  # (task_id, queries, matches, summary)
    error_occurred = Signal(str, str)       # (task_id, error_message)

    def __init__(
        self,
        config: TaskConfig,
        station_parser: StationParser,
        parent: QObject = None,
        authenticated_session: SessionManager | None = None,
        shared_rate_limiter: RateLimiter | None = None,
    ):
        super().__init__(parent)
        self.config = config
        self._station_parser = station_parser
        self._authenticated_session = authenticated_session
        self._shared_rate_limiter = shared_rate_limiter
        self._state = BookingState.IDLE
        self._stop_event = threading.Event()

        # Components (created fresh for each run)
        self._session_mgr: Optional[SessionManager] = None
        self._api: Optional[APIClient] = None
        self._query_engine: Optional[QueryEngine] = None
        self._order_submitter: Optional[OrderSubmitter] = None
        self._rate_limiter: Optional[RateLimiter] = None
        self._notifiers: list[BaseNotifier] = []

        # Statistics
        self.query_count: int = 0
        self.match_count: int = 0
        self.last_query_summary: str = "尚无查询结果"
        self.last_booking_message: str = "尚未尝试下单"
        self._failed_booking_until: dict[tuple[str, str, str], float] = {}
        self._booking_attempts: dict[tuple[str, str, str], int] = {}
        self._sale_preflight_key: tuple[str, int] | None = None
        self._sale_release_at: float | None = None
        self._sale_release_date: str | None = None
        self._sale_hedge_used = False
        self._sale_hedge_delay = 1.0
        self._clock = time.perf_counter
        self.last_timing: dict[str, float | str] = {}

    # ==================== Public API ====================

    def set_notifiers(self, notifiers: list[BaseNotifier]):
        """Set notification channels."""
        self._notifiers = notifiers

    def start(self):
        """Start the booking engine. Call from the owning QThread."""
        self._stop_event.clear()
        self._state = BookingState.IDLE
        self._sale_release_at = None
        self._sale_release_date = None
        self._sale_hedge_used = False
        self._log("info", f"任务启动: {self.config.task_name} "
                   f"({self.config.from_station} → {self.config.to_station})")
        self._run()

    def stop(self):
        """Gracefully stop the booking engine."""
        self._log("info", "正在停止任务...")
        self._stop_event.set()
        self._state = BookingState.STOPPED
        self.status_changed.emit(self.config.task_id, "STOPPED")

    @property
    def state(self) -> BookingState:
        return self._state

    # ==================== Main Loop ====================

    def _run(self):
        """Main booking loop. Runs on the worker thread."""
        try:
            # --- Phase 1: Initialize components ---
            self._init_components()

            # --- Phase 2: Login ---
            if not self._do_login():
                self._set_state(BookingState.FAILED)
                self._notify("登录失败", f"任务 [{self.config.task_name}] 登录失败，任务终止")
                return

            self._set_state(BookingState.LOGGED_IN)

            if not self._preflight_booking():
                self._set_state(BookingState.FAILED)
                return

            # --- Phase 3: Query Loop ---
            self._set_state(BookingState.QUERYING)

            # Build date list
            from utils.date_utils import date_range
            dates = list(date_range(self.config.date_start, self.config.date_end))
            self._log("info", f"开始监控: {len(dates)} 天 ({self.config.date_start} ~ {self.config.date_end})")

            while not self._stop_event.is_set():
                for date in dates:
                    if self._stop_event.is_set():
                        break

                    # Rate limit
                    if not self._rate_limiter.acquire(timeout=30):
                        self._log("warning", "限流等待超时，跳过本轮查询")
                        self._sleep(self.config.query_interval)
                        continue

                    # Query
                    query_started = self._clock()
                    try:
                        tickets = self._query_tickets(date)
                    except (RateLimitError, QueryError) as exc:
                        self.last_timing["query_ms"] = round(
                            (self._clock() - query_started) * 1000, 1
                        )
                        if isinstance(exc, RateLimitError):
                            self._rate_limiter.report_rate_limited()
                        self.query_count += 1
                        self.last_query_summary = f"查询失败：{exc}"
                        self.query_result.emit(
                            self.config.task_id, self.query_count,
                            self.match_count, self.last_query_summary,
                        )
                        self._log("warning", self.last_query_summary)
                        self._sleep(self.config.query_interval)
                        continue
                    query_finished = self._clock()
                    self.last_timing["query_ms"] = round(
                        (query_finished - query_started) * 1000, 1
                    )
                    self.query_count += 1
                    self.progress_update.emit(
                        self.config.task_id, self.query_count, len(dates)
                    )

                    # Filter
                    filtered = self._query_engine.filter(
                        tickets,
                        train_filter=self.config.train_filter or None,
                        seat_types=self.config.seat_types,
                        require_bookable=True,
                        passenger_count=max(1, len(self.config.passengers)),
                    )

                    if filtered:
                        self.match_count += 1
                    self.last_query_summary = QueryEngine.summarize_results(
                        tickets, filtered, self.config.train_filter
                    )
                    self.query_result.emit(
                        self.config.task_id, self.query_count,
                        self.match_count, self.last_query_summary,
                    )

                    if filtered:
                        self._log("info", f"🎫 发现 {len(filtered)} 趟列车有票!")
                        for t in filtered:
                            self._log("info", f"  {t.train_code} {t.from_station_name}→"
                                              f"{t.to_station_name} {t.start_time}-{t.arrive_time} "
                                              f"可订:{', '.join(t.available_seats)}")

                        # Try to book
                        if self.config.auto_book:
                            now = time.monotonic()
                            self._failed_booking_until = {
                                key: until for key, until in self._failed_booking_until.items()
                                if until > now
                            }
                            excluded = {
                                (train_code, seat_type)
                                for (travel_date, train_code, seat_type) in self._failed_booking_until
                                if travel_date == date
                            }
                            excluded.update(
                                (train_code, seat_type)
                                for (travel_date, train_code, seat_type), attempts
                                in self._booking_attempts.items()
                                if travel_date == date and attempts >= app_settings.max_retries + 1
                            )
                            # Use at most one fresh fallback from the same snapshot.
                            for attempt in range(2):
                                if self._stop_event.is_set():
                                    break
                                best = self._query_engine.find_best_ticket(
                                    filtered, self.config.seat_types,
                                    self.config.train_filter or None,
                                    excluded=excluded,
                                    passenger_count=max(1, len(self.config.passengers)),
                                )
                                if not best:
                                    break
                                ticket, seat_type = best
                                # Emit ticket found signal
                                self.ticket_found.emit(self.config.task_id, {
                                    "train_code": ticket.train_code,
                                    "from": ticket.from_station_name,
                                    "to": ticket.to_station_name,
                                    "date": date,
                                    "start_time": ticket.start_time,
                                    "arrive_time": ticket.arrive_time,
                                    "seat_type": seat_type,
                                    "available": ticket.get_seat_count(seat_type),
                                })

                                submit_started = self._clock()
                                result = self._do_booking(ticket, seat_type, date)
                                submit_finished = self._clock()
                                self.last_timing["query_to_submit_ms"] = round(
                                    (submit_started - query_finished) * 1000, 1
                                )
                                self.last_timing["submit_ms"] = round(
                                    (submit_finished - submit_started) * 1000, 1
                                )
                                self._log(
                                    "info", "本轮耗时：查询 "
                                    f"{self.last_timing['query_ms']} ms，"
                                    f"查询后至下单 {self.last_timing['query_to_submit_ms']} ms，"
                                    f"下单处理 {self.last_timing['submit_ms']} ms"
                                )
                                if result.success:
                                    self._set_state(BookingState.COMPLETED)
                                    self.booking_result.emit(
                                        self.config.task_id, True,
                                        f"订票成功! {ticket.train_code} "
                                        f"{seat_type} 订单号:{result.order_id}"
                                    )
                                    self._notify(
                                        "🎉 订票成功!",
                                        f"车次: {ticket.train_code}\n"
                                        f"日期: {date}\n"
                                        f"区间: {ticket.from_station_name} → {ticket.to_station_name}\n"
                                        f"时间: {ticket.start_time} - {ticket.arrive_time}\n"
                                        f"席别: {seat_type}\n"
                                        f"乘客: {', '.join(result.passengers)}\n"
                                        f"订单号: {result.order_id}\n"
                                        f"请尽快在30分钟内完成支付!"
                                    )
                                    return  # Task complete!
                                elif result.uncertain:
                                    self._log("warning", "订单状态待核实，已停止重试以避免重复下单")
                                    self._set_state(BookingState.STOPPED)
                                    return
                                elif result.stop_retry:
                                    self._log("warning", "订单页面异常，已停止重复提交；请检查 12306 官网订单与登录状态")
                                    self._set_state(BookingState.FAILED)
                                    return
                                else:
                                    key = (date, ticket.train_code, seat_type)
                                    self._booking_attempts[key] = self._booking_attempts.get(key, 0) + 1
                                    if self._booking_attempts[key] >= app_settings.max_retries + 1:
                                        self._log("warning", f"{ticket.train_code} {seat_type} 已达到最多 {app_settings.max_retries} 次重试")
                                    self._failed_booking_until[key] = (
                                        time.monotonic() + max(1.0, self.config.query_interval)
                                    )
                                    if "余票不足" not in result.error_message and "扣票失败" not in result.error_message:
                                        break
                                    excluded.add((ticket.train_code, seat_type))
                    else:
                        self._log("debug", f"查询 #{self.query_count}: {date} {self.last_query_summary}")

                    # Keep network checks away from the final sale seconds.
                    sale_seconds = next_sale_seconds(tickets, self.config.train_filter)
                    if sale_seconds is not None and 0 < sale_seconds <= 60:
                        release_at = time.monotonic() + sale_seconds
                        if (self._sale_release_date != date
                                or self._sale_release_at is None
                                or abs(self._sale_release_at - release_at) > 1):
                            self._sale_hedge_used = False
                        self._sale_release_at = release_at
                        self._sale_release_date = date
                    preflight_key = (
                        date, round(time.time() + sale_seconds)
                    ) if sale_seconds is not None else None
                    should_preflight = (
                        preflight_key is not None and 10 < sale_seconds <= 60
                        and preflight_key != self._sale_preflight_key
                    )
                    should_check_periodically = (
                        self.query_count % 50 == 0 and self.query_count > 0
                        and (sale_seconds is None or sale_seconds > 10)
                    )
                    if not self._stop_event.is_set() and (should_preflight or should_check_periodically):
                        if not self._check_login():
                            self._set_state(BookingState.FAILED)
                            return
                        if should_preflight:
                            self._sale_preflight_key = preflight_key

                    # Apply the same pause between every pair of queries.
                    if not self._stop_event.is_set():
                        delay = self.config.query_interval
                        if len(dates) == 1 and not filtered:
                            delay = presale_wait_seconds(
                                tickets, self.config.train_filter, delay
                            )
                        self._sleep(delay)

        except Exception as e:
            self._log("error", f"运行时异常: {e}")
            self.error_occurred.emit(self.config.task_id, str(e))
            self._set_state(BookingState.FAILED)
        finally:
            if self._session_mgr:
                self._session_mgr.close()

    # ==================== Initialization ====================

    def _query_tickets(self, date: str) -> list[TicketInfo]:
        kwargs = {
            "train_date": date,
            "from_station": self.config.from_station,
            "to_station": self.config.to_station,
        }
        now = time.monotonic()
        release_at = self._sale_release_at
        if (release_at is None or self._sale_release_date != date
                or self._sale_hedge_used
                or not -0.1 <= now - release_at <= 8.0
                or self._session_mgr is None):
            return self._query_engine.query(**kwargs)

        self._sale_hedge_used = True
        hedged_started = self._clock()

        def lookup(source: str) -> tuple[list[TicketInfo], object, str]:
            # Each concurrent GET owns a separate cookie jar. The order
            # submission session is untouched until a winning reply arrives.
            query_session = self._session_mgr.fork()
            try:
                query = QueryEngine(APIClient(query_session), self._station_parser)
                tickets = query.query(**kwargs)
                return tickets, query_session.session.cookies.copy(), source
            finally:
                query_session.session.close()

        def allow_backup() -> bool:
            if self._stop_event.is_set():
                return False
            allowed = self._rate_limiter.acquire(timeout=0.01)
            if allowed:
                self._log("info", "开售查票超过 1 秒，发起一次备用查询")
            return allowed

        tickets, cookies, source = hedged_query(
            lambda: lookup("首发"), lambda: lookup("备用"),
            delay=self._sale_hedge_delay,
            allow_backup=allow_backup, no_backup_on=(RateLimitError,),
        )
        self._session_mgr.session.cookies.update(cookies)
        self._log("info", f"开售查票由{source}请求返回，耗时 "
                          f"{(self._clock() - hedged_started) * 1000:.1f} ms")
        return tickets

    def _init_components(self):
        """Initialize all components for a fresh run."""
        username = app_settings.account_username(self.config.account_name)
        self._session_mgr = (
            self._authenticated_session.fork()
            if self._authenticated_session else SessionManager(username)
        )
        self._api = APIClient(self._session_mgr)
        self._query_engine = QueryEngine(self._api, self._station_parser)
        self._order_submitter = OrderSubmitter(
            self._api, OrderIntentStore.for_username(self._session_mgr.username)
        )
        self._rate_limiter = self._shared_rate_limiter or RateLimiter(
            rate=app_settings.rate_limit_rps,
            burst=app_settings.rate_limit_burst,
            penalty=app_settings.rate_limit_penalty,
        )
        # Notifiers set via set_notifiers()

    # ==================== Login ====================

    def _preflight_booking(self) -> bool:
        """Catch missing task choices before the sale window."""
        if not self.config.auto_book or self._api is None:
            return True
        if not self.config.passengers:
            self._log("error", "请先选择乘车人")
            return False
        if not self.config.seat_types or any(
            seat not in OrderSubmitter.SEAT_CODES for seat in self.config.seat_types
        ):
            self._log("error", "请选择有效席别")
            return False
        try:
            available = self._api.get_passenger_list()
        except Exception as exc:
            self._log("error", f"乘客预检查失败：{exc}")
            return False
        names = {item.get("passenger_name") for item in available}
        missing = [name for name in self.config.passengers if name not in names]
        if missing:
            self._log("error", f"乘客预检查缺少：{', '.join(missing)}")
            return False
        self._log("info", f"起售前检查通过：{len(self.config.passengers)} 位乘客和席别已确认")
        return True

    def _do_login(self) -> bool:
        """Accept only a session verified by the official 12306 website."""
        self._set_state(BookingState.LOGGING_IN)
        if not self._session_mgr.username:
            self._log("error", "请先在登录页通过 12306 官网登录")
            return False
        if self._session_mgr.check_login_status():
            self._log("info", "12306 官网会话有效")
            return True
        self._log("error", "登录已过期，请在登录页重新通过 12306 官网登录")
        return False

    def _check_login(self) -> bool:
        """Stop the task when its copied browser session expires."""
        if self._session_mgr.check_login_status():
            return True
        self._log("warning", "登录已过期，请在登录页重新通过 12306 官网登录")
        return False

    # ==================== Booking ====================

    def _do_booking(self, ticket: TicketInfo, seat_type: str, date: str) -> OrderResult:
        """Execute the booking flow for a found ticket."""
        self._set_state(BookingState.SUBMITTING_ORDER)
        self._log("info", f"正在提交订单: {ticket.train_code} {seat_type}...")

        result = self._order_submitter.submit(
            ticket=ticket,
            passengers=self.config.passengers,
            seat_type=seat_type,
            train_date=date,
            query_from_station=self.config.from_station,
            query_to_station=self.config.to_station,
        )

        if result.success:
            self.last_booking_message = f"订票成功：{ticket.train_code} {seat_type}"
            self._log("info", f"✅ 订票成功! 订单号: {result.order_id}")
        elif result.uncertain:
            self.last_booking_message = f"订单状态待核实：{result.error_message}"
            self._log("warning", self.last_booking_message)
            self.booking_result.emit(self.config.task_id, False, self.last_booking_message)
        else:
            self.last_booking_message = f"下单失败：{result.error_message}"
            self._log("warning", f"❌ 订票失败: {result.error_message}")
            self.booking_result.emit(self.config.task_id, False, result.error_message)

        return result

    # ==================== Helpers ====================

    def _set_state(self, state: BookingState):
        self._state = state
        self.status_changed.emit(self.config.task_id, state.name)

    def _log(self, level: str, message: str):
        """Emit log to GUI and loguru."""
        log_func = getattr(logger, level, logger.info)
        prefix = f"[{self.config.task_name}]"
        log_func(f"{prefix} {message}")
        self.log_message.emit(self.config.task_id, level, message)

    def _sleep(self, seconds: float):
        """Wait precisely until the interval ends or the task is stopped."""
        self._stop_event.wait(max(0.0, seconds))

    def _notify(self, title: str, content: str):
        """Send notification through all configured channels."""
        for notifier in self._notifiers:
            try:
                notifier.send(title, content)
            except Exception as e:
                logger.error(f"Notification failed [{type(notifier).__name__}]: {e}")
