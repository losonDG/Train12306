"""Background ticket monitor — manages multiple concurrent booking tasks.

Provides lifecycle management for multiple BookingEngine instances,
each running on its own QThread.
"""

from typing import Dict, Optional

from PySide6.QtCore import QObject, QThread, Signal, Slot

from loguru import logger

from core.booking.booking_engine import BookingEngine, TaskConfig, BookingState
from core.session_manager import SessionManager
from core.monitor.rate_limiter import RateLimiter
from config.settings import settings
from utils.station_parser import StationParser


class TicketMonitor(QObject):
    """Manages multiple concurrent booking tasks.

    Each task runs in its own QThread with its own BookingEngine.
    The monitor provides centralized start/stop/status tracking.
    """

    # ---- Signals ----
    task_added = Signal(str)                # task_id
    task_removed = Signal(str)              # task_id
    task_state_changed = Signal(str, str)   # (task_id, state_name)
    monitor_log = Signal(str, str)          # (task_id, message)
    query_result = Signal(str, int, int, str)  # (task_id, queries, matches, summary)
    booking_status = Signal(str, bool, str)  # (task_id, success, message)
    all_tasks_stopped = Signal()

    def __init__(self, station_parser: StationParser, parent: QObject = None):
        super().__init__(parent)
        self._station_parser = station_parser
        self._tasks: Dict[str, dict] = {}  # task_id -> {engine, thread, config}
        self._notifiers: list = []
        self._authenticated_session: Optional[SessionManager] = None
        self._query_rate_limiter = RateLimiter(
            rate=settings.rate_limit_rps,
            burst=settings.rate_limit_burst,
            penalty=settings.rate_limit_penalty,
        )

    def set_authenticated_session(self, session: Optional[SessionManager]):
        """Use the verified desktop login for subsequently created tasks."""
        self._authenticated_session = session

    def set_notifiers(self, notifiers: list):
        """Set notification channels for new tasks."""
        self._notifiers = notifiers

    def add_task(self, config: TaskConfig) -> bool:
        """Add and start a new booking task.

        Args:
            config: TaskConfig with all task parameters.

        Returns:
            True if task was created and started.
        """
        if config.task_id in self._tasks:
            logger.warning(f"Task {config.task_id} already exists")
            return False

        # Create engine
        engine = BookingEngine(
            config, self._station_parser,
            authenticated_session=self._authenticated_session,
            shared_rate_limiter=self._query_rate_limiter,
        )
        engine.set_notifiers(self._notifiers)

        # Create thread
        thread = QThread()

        # Move engine to thread
        engine.moveToThread(thread)

        # Wire signals for thread lifecycle
        thread.started.connect(engine.start)
        engine.status_changed.connect(self._on_task_status)
        engine.log_message.connect(self._on_task_log)
        engine.error_occurred.connect(self._on_task_error)
        engine.booking_result.connect(self._on_booking_result)
        engine.query_result.connect(self.query_result)

        # Connect engine cleanup when thread finishes
        def cleanup():
            if thread.isRunning():
                thread.quit()
                thread.wait(3000)

        engine.status_changed.connect(
            lambda tid, state: cleanup() if state in ("COMPLETED", "FAILED", "STOPPED")
            else None
        )

        # Store
        self._tasks[config.task_id] = {
            "engine": engine,
            "thread": thread,
            "config": config,
        }

        # Start
        thread.start()
        self.task_added.emit(config.task_id)
        logger.info(f"Task started: {config.task_name} ({config.task_id})")
        return True

    def stop_task(self, task_id: str):
        """Stop a specific task gracefully."""
        task = self._tasks.get(task_id)
        if not task:
            return

        engine: BookingEngine = task["engine"]
        thread: QThread = task["thread"]

        engine.stop()

        if thread.isRunning():
            thread.quit()
            thread.wait(5000)

        logger.info(f"Task stopped: {task_id}")

    def stop_all(self):
        """Stop all running tasks."""
        for task_id in list(self._tasks.keys()):
            self.stop_task(task_id)
        self.all_tasks_stopped.emit()

    def remove_task(self, task_id: str):
        """Stop and remove a task."""
        self.stop_task(task_id)
        if task_id in self._tasks:
            del self._tasks[task_id]
            self.task_removed.emit(task_id)

    def get_task_state(self, task_id: str) -> Optional[str]:
        """Get the current state name of a task."""
        task = self._tasks.get(task_id)
        if task:
            return task["engine"].state.name
        return None

    def get_all_task_states(self) -> dict[str, dict]:
        """Get states of all tasks.

        Returns:
            Dict mapping task_id to {state, query_count, match_count, config}.
        """
        result = {}
        for tid, task in self._tasks.items():
            engine: BookingEngine = task["engine"]
            config: TaskConfig = task["config"]
            result[tid] = {
                "state": engine.state.name,
                "query_count": engine.query_count,
                "match_count": engine.match_count,
                "submit_count": getattr(engine._order_submitter, "submit_count", 0),
                "retry_count": getattr(engine._order_submitter, "retry_count", 0),
                "query_summary": engine.last_query_summary,
                "booking_message": engine.last_booking_message,
                "timing": engine.last_timing,
                "config": config,
            }
        return result

    @property
    def active_tasks(self) -> list[str]:
        """List active (non-terminal) task IDs."""
        active = []
        for tid, task in self._tasks.items():
            state = task["engine"].state
            if state not in (BookingState.COMPLETED, BookingState.FAILED, BookingState.STOPPED):
                active.append(tid)
        return active

    @property
    def task_count(self) -> int:
        return len(self._tasks)

    @property
    def active_count(self) -> int:
        return len(self.active_tasks)

    # ---- Signal Handlers ----

    @Slot(str, str)
    def _on_task_status(self, task_id: str, state: str):
        self.task_state_changed.emit(task_id, state)
        self.monitor_log.emit(task_id, f"状态: {state}")

    @Slot(str, str, str)
    def _on_task_log(self, task_id: str, level: str, message: str):
        self.monitor_log.emit(task_id, f"[{level.upper()}] {message}")

    @Slot(str, str)
    def _on_task_error(self, task_id: str, error: str):
        self.monitor_log.emit(task_id, f"❌ 错误: {error}")

    @Slot(str, bool, str)
    def _on_booking_result(self, task_id: str, success: bool, message: str):
        self.booking_status.emit(task_id, success, message)
        if success:
            self.monitor_log.emit(task_id, f"✅ {message}")
        else:
            self.monitor_log.emit(task_id, f"❌ {message}")
