"""Task page — manage multiple concurrent booking tasks.

The most complex page: QSplitter with task list on the left
and task detail/configuration on the right.
"""

import uuid
import fnmatch
import sys
from datetime import datetime

from loguru import logger

from PySide6.QtCore import Qt, Signal, Slot, QDate
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QListWidget, QListWidgetItem, QPushButton, QGroupBox,
    QFormLayout, QLineEdit, QDateEdit, QComboBox,
    QDoubleSpinBox, QCheckBox, QLabel, QMessageBox, QStackedWidget,
    QAbstractItemView, QScrollArea, QFrame,
)

from core.booking.booking_engine import TaskConfig
from core.booking.order_intent import OrderIntentStore
from core.task_store import load_tasks, save_tasks
from core.api_client import APIClient
from config.settings import settings
from core.notification.base import BaseNotifier
from core.monitor.ticket_monitor import TicketMonitor
from utils.station_parser import StationParser
from utils.date_utils import tomorrow_str
from gui.widgets.seat_selector import SeatSelector
from gui.widgets.passenger_selector import PassengerSelector
from gui.widgets.train_selector import TrainSelector
from gui.train_lookup_thread import TrainLookupThread
from gui.appearance import configure_form, style_primary_button


class TaskPage(QWidget):
    """Task management page with multi-task support."""

    task_started = Signal(str)    # task_id
    task_stopped = Signal(str)    # task_id

    def __init__(self, station_parser: StationParser,
                 ticket_monitor: TicketMonitor, parent=None):
        super().__init__(parent)
        self._station = station_parser
        self._monitor = ticket_monitor
        self._tasks: dict[str, TaskConfig] = {}
        self._api: APIClient | None = None
        self._default_interval = settings.query_interval
        self._notifiers: list[BaseNotifier] = []
        self._train_list_loaded = False
        self._train_selection_needs_refresh = False
        self._train_form_revision = 0
        self._train_lookup_revision: int | None = None
        self._train_lookup_thread: TrainLookupThread | None = None
        self._init_ui()

        # Connect monitor signals
        self._monitor.task_added.connect(self._on_task_added)
        self._monitor.task_removed.connect(self._on_task_removed)
        self._monitor.task_state_changed.connect(self._on_task_state_changed)
        self._monitor.query_result.connect(self._on_query_result)
        self._monitor.booking_status.connect(self._on_booking_status)
        self._load_saved_tasks()

    def _load_saved_tasks(self):
        if not getattr(sys, "frozen", False):
            return
        try:
            self._tasks = load_tasks(settings.tasks_file)
        except (OSError, ValueError) as exc:
            logger.warning(f"无法读取已保存任务：{exc}")
            return
        for config in self._tasks.values():
            item = QListWidgetItem(config.task_name)
            item.setData(Qt.UserRole, config.task_id)
            self._task_list.addItem(item)
        if self._tasks:
            self._task_list.setCurrentRow(0)

    def _persist_tasks(self, updated: dict[str, TaskConfig]):
        if not getattr(sys, "frozen", False):
            return True
        try:
            save_tasks(settings.tasks_file, updated)
            return True
        except OSError as exc:
            QMessageBox.critical(self, "保存任务失败", str(exc))
            return False

    def add_quick_task(self, config: TaskConfig) -> bool:
        """Save a query selection for manual start from the task page."""
        if not (config.task_name and config.train_filter and config.passengers):
            QMessageBox.warning(self, "提示", "任务缺少名称、车次或乘车人")
            return False
        if config.task_id in self._tasks:
            config.task_id = str(uuid.uuid4())[:8]
        updated = {**self._tasks, config.task_id: config}
        if not self._persist_tasks(updated):
            return False
        self._tasks[config.task_id] = config
        item = QListWidgetItem(config.task_name)
        item.setData(Qt.UserRole, config.task_id)
        self._task_list.addItem(item)
        self._task_list.setCurrentItem(item)
        return True

    def set_notifiers(self, notifiers: list[BaseNotifier]):
        self._notifiers = notifiers
        self._monitor.set_notifiers(notifiers)

    def shutdown(self):
        """Let an in-flight read-only lookup finish before destroying its QThread."""
        if self._train_lookup_thread and self._train_lookup_thread.isRunning():
            self._train_lookup_thread.wait()

    def set_api(self, api: APIClient | None):
        """Load saved passengers after login and clear them on logout."""
        self._api = api
        self._passenger_selector.set_passengers([])
        self._refresh_passengers_btn.setEnabled(api is not None)
        self._lookup_trains_btn.setEnabled(api is not None)
        if api is None:
            self._passenger_status.setText("登录后加载常用乘客")
            self._clear_train_list()
        else:
            self._load_passengers(prefer_saved=True)

    def _load_passengers(self, prefer_saved=False):
        if self._api is None:
            return
        selected = self._passenger_selector.get_selected()
        if prefer_saved:
            current = self._tasks.get(getattr(self, "_current_editing_id", None))
            if current:
                selected = current.passengers
        try:
            passengers = self._api.get_passenger_list() or []
        except Exception as exc:
            self._passenger_status.setText(f"加载乘客失败：{exc}")
            return
        self._passenger_selector.set_passengers(passengers)
        self._passenger_selector.set_selected(selected)
        self._passenger_status.setText(f"已加载 {len(passengers)} 位常用乘客")

    def set_default_interval(self, seconds: float):
        self._default_interval = seconds
        if getattr(self, "_current_editing_id", None) is None:
            self._interval_spin.setValue(seconds)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        splitter = QSplitter(Qt.Horizontal)

        # ---- Left Panel: Task List ----
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 4, 0)

        # Toolbar
        toolbar = QHBoxLayout()
        self._add_task_btn = QPushButton("+ 新建任务")
        self._add_task_btn.clicked.connect(self._show_new_task_dialog)
        toolbar.addWidget(self._add_task_btn)

        self._start_all_btn = QPushButton("▶ 全部开始")
        self._start_all_btn.clicked.connect(self._start_all)
        toolbar.addWidget(self._start_all_btn)

        self._stop_all_btn = QPushButton("■ 全部停止")
        self._stop_all_btn.clicked.connect(self._stop_all)
        toolbar.addWidget(self._stop_all_btn)
        left_layout.addLayout(toolbar)

        # Task list
        self._task_list = QListWidget()
        self._task_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self._task_list.currentRowChanged.connect(self._on_task_selected)
        left_layout.addWidget(self._task_list)

        splitter.addWidget(left_panel)

        # ---- Right Panel: Task Detail ----
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)

        self._detail_stack = QStackedWidget()

        # Page 0: Empty placeholder
        empty = QLabel("← 选择一个任务或新建任务")
        empty.setAlignment(Qt.AlignCenter)
        empty.setStyleSheet("font-size: 16px;")
        self._detail_stack.addWidget(empty)

        # Page 1+: Task detail (dynamically added)
        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.NoFrame)
        detail_scroll.setWidget(self._create_detail_panel())
        self._detail_stack.addWidget(detail_scroll)

        right_layout.addWidget(self._detail_stack)
        splitter.addWidget(right_panel)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter)

    def _create_detail_panel(self) -> QWidget:
        """Create the task detail/configuration panel."""
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # Task name and basic info
        form_group = QGroupBox("任务配置")
        form = QFormLayout(form_group)
        configure_form(form)

        self._task_name_input = QLineEdit()
        self._task_name_input.setPlaceholderText("如: 端午回家抢票")
        form.addRow("任务名称:", self._task_name_input)

        self._from_input = QComboBox()
        self._from_input.setEditable(True)
        self._from_input.setMinimumWidth(180)
        form.addRow("出发站:", self._from_input)

        self._to_input = QComboBox()
        self._to_input.setEditable(True)
        self._to_input.setMinimumWidth(180)
        form.addRow("到达站:", self._to_input)

        # Date range
        date_layout = QHBoxLayout()
        self._date_start = QDateEdit()
        self._date_start.setCalendarPopup(True)
        self._date_start.setDate(QDate.fromString(
            tomorrow_str(), "yyyy-MM-dd"
        ))
        self._date_end = QDateEdit()
        self._date_end.setCalendarPopup(True)
        self._date_end.setDate(QDate.fromString(
            tomorrow_str(), "yyyy-MM-dd"
        ))
        date_layout.addWidget(QLabel("从"))
        date_layout.addWidget(self._date_start)
        date_layout.addWidget(QLabel("到"))
        date_layout.addWidget(self._date_end)
        date_layout.addStretch()
        form.addRow("日期范围:", date_layout)

        # Train filter
        self._train_filter = QLineEdit()
        self._train_filter.setPlaceholderText("如: G*,D* (留空=不限)")
        self._train_filter.textEdited.connect(self._on_manual_train_filter_edited)
        form.addRow("车次过滤:", self._train_filter)

        # Query interval
        self._interval_spin = QDoubleSpinBox()
        self._interval_spin.setDecimals(1)
        self._interval_spin.setSingleStep(0.1)
        self._interval_spin.setRange(0.2, 60.0)
        self._interval_spin.setValue(self._default_interval)
        self._interval_spin.setSuffix(" 秒")
        form.addRow("查询间隔:", self._interval_spin)
        interval_note = QLabel("最短可设 0.2 秒；实际请求频率仍受限流和网络响应时间影响。")
        interval_note.setWordWrap(True)
        form.addRow("", interval_note)

        layout.addWidget(form_group)

        train_picker = QGroupBox("查询并勾选车次")
        train_picker_layout = QVBoxLayout(train_picker)
        lookup_row = QHBoxLayout()
        self._lookup_trains_btn = QPushButton("查询所选日期全部车次")
        self._lookup_trains_btn.setEnabled(False)
        self._lookup_trains_btn.clicked.connect(self._query_trains)
        lookup_row.addWidget(self._lookup_trains_btn)
        self._train_lookup_status = QLabel("登录后可按日期和车站查询")
        lookup_row.addWidget(self._train_lookup_status)
        lookup_row.addStretch()
        train_picker_layout.addLayout(lookup_row)
        self._train_selector = TrainSelector()
        self._train_selector.selection_changed.connect(self._on_train_selection_changed)
        train_picker_layout.addWidget(self._train_selector)
        sale_note = QLabel(
            "未起售车次也可勾选并启动：程序会定期核对起售时间，"
            "并尽量对齐起售秒发起查询；确认所选席别可订后立即尝试下单。"
        )
        sale_note.setWordWrap(True)
        train_picker_layout.addWidget(sale_note)
        layout.addWidget(train_picker)

        self._from_input.editTextChanged.connect(self._clear_train_list)
        self._to_input.editTextChanged.connect(self._clear_train_list)
        self._date_start.dateChanged.connect(self._clear_train_list)
        self._date_end.dateChanged.connect(self._clear_train_list)

        # Seat selector
        self._seat_selector = SeatSelector()
        layout.addWidget(self._seat_selector)

        # Passenger selector
        passenger_tools = QHBoxLayout()
        self._passenger_status = QLabel("登录后加载常用乘客")
        passenger_tools.addWidget(self._passenger_status)
        passenger_tools.addStretch()
        self._refresh_passengers_btn = QPushButton("刷新乘客")
        self._refresh_passengers_btn.setEnabled(False)
        self._refresh_passengers_btn.clicked.connect(self._load_passengers)
        passenger_tools.addWidget(self._refresh_passengers_btn)
        layout.addLayout(passenger_tools)
        self._passenger_selector = PassengerSelector()
        layout.addWidget(self._passenger_selector)

        # Options
        options_group = QGroupBox("选项")
        options_layout = QVBoxLayout(options_group)
        self._auto_book_cb = QCheckBox("查到票后自动下单")
        self._auto_book_cb.setChecked(True)
        options_layout.addWidget(self._auto_book_cb)

        layout.addWidget(options_group)

        # Action buttons
        action_layout = QHBoxLayout()
        self._start_btn = QPushButton("开始抢票")
        self._start_btn.setMinimumHeight(32)
        self._start_btn.setDefault(True)
        style_primary_button(self._start_btn)
        self._start_btn.clicked.connect(self._start_current_task)
        action_layout.addWidget(self._start_btn)

        self._stop_btn = QPushButton("停止")
        self._stop_btn.setMinimumHeight(32)
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._stop_current_task)
        action_layout.addWidget(self._stop_btn)

        self._save_btn = QPushButton("保存配置")
        self._save_btn.clicked.connect(self._save_current_config)
        action_layout.addWidget(self._save_btn)

        self._delete_btn = QPushButton("删除任务")
        self._delete_btn.clicked.connect(self._delete_current_task)
        action_layout.addWidget(self._delete_btn)
        action_layout.addStretch()
        layout.addLayout(action_layout)

        # Status
        status_group = QGroupBox("任务状态")
        status_layout = QFormLayout(status_group)
        configure_form(status_layout)
        self._state_label = QLabel("未开始")
        self._state_label.setStyleSheet("font-weight: 600;")
        status_layout.addRow("状态:", self._state_label)
        self._stats_label = QLabel("查询次数: 0 | 命中: 0 | 下单: 0 | 重试: 0")
        status_layout.addRow("统计:", self._stats_label)
        self._query_result_label = QLabel("尚无查询结果")
        self._query_result_label.setWordWrap(True)
        status_layout.addRow("最近查询:", self._query_result_label)
        self._booking_label = QLabel("尚未尝试下单")
        self._booking_label.setWordWrap(True)
        status_layout.addRow("最近下单:", self._booking_label)
        layout.addWidget(status_group)

        layout.addStretch()
        return panel

    # ---- Station autocomplete ----

    def _load_station_combos(self):
        """Populate station combos for detail panel."""
        names = sorted(self._station.name_to_code.keys())
        for cb in [self._from_input, self._to_input]:
            if cb.count() == 0:
                cb.addItems(names)

    def _clear_train_list(self, *_args, invalidate=True):
        if invalidate and self._train_list_loaded:
            self._train_selection_needs_refresh = True
        self._train_form_revision += 1
        self._train_selector.clear()
        self._train_list_loaded = False
        if self._api is not None:
            self._train_lookup_status.setText("查询条件已变化，请重新查询车次")

    def _on_manual_train_filter_edited(self, _text: str):
        self._clear_train_list(invalidate=False)
        self._train_selection_needs_refresh = False

    def _query_trains(self):
        if self._api is None:
            QMessageBox.warning(self, "提示", "请先登录 12306")
            return
        if self._train_lookup_thread and self._train_lookup_thread.isRunning():
            return
        date = self._date_start.date().toString("yyyy-MM-dd")
        if self._date_end.date() != self._date_start.date():
            QMessageBox.warning(self, "提示", "勾选车次时，请将日期范围设为同一天")
            return
        from_code = self._station.get_code(self._from_input.currentText().strip())
        to_code = self._station.get_code(self._to_input.currentText().strip())
        if not from_code or not to_code:
            QMessageBox.warning(self, "提示", "请先选择有效的出发站和到达站")
            return

        request = (date, from_code, to_code)
        self._clear_train_list()
        self._train_lookup_status.setText("正在查询当天全部车次…")
        self._lookup_trains_btn.setEnabled(False)
        try:
            session = self._api._sm.fork()
        except Exception as exc:
            self._lookup_trains_btn.setEnabled(True)
            self._train_lookup_status.setText(f"查询失败：{exc}")
            return
        self._train_lookup_revision = self._train_form_revision
        thread = TrainLookupThread(session, self._station, request, self)
        self._train_lookup_thread = thread
        thread.results_ready.connect(self._show_train_results)
        thread.lookup_failed.connect(self._on_train_lookup_failed)
        thread.finished.connect(self._on_train_lookup_finished)
        thread.start()

    @Slot(object, object)
    def _show_train_results(self, request: tuple[str, str, str], trains: list):
        self._lookup_trains_btn.setEnabled(self._api is not None)
        current = (
            self._date_start.date().toString("yyyy-MM-dd"),
            self._station.get_code(self._from_input.currentText().strip()),
            self._station.get_code(self._to_input.currentText().strip()),
        )
        if (
            self._api is None or current != request
            or self._date_end.date() != self._date_start.date()
            or (
                self._train_lookup_revision is not None
                and self._train_lookup_revision != self._train_form_revision
            )
        ):
            self._train_lookup_status.setText("查询条件已变化，请重新查询车次")
            return

        patterns = [part.strip() for part in self._train_filter.text().split(",") if part.strip()]
        selected = [
            train.train_code for train in trains
            if any(fnmatch.fnmatchcase(train.train_code, pattern) for pattern in patterns)
        ]
        self._train_selector.set_trains(trains, selected)
        self._train_filter.setText(",".join(self._train_selector.selected_codes()))
        self._train_list_loaded = True
        self._train_selection_needs_refresh = False
        self._train_lookup_status.setText(
            f"共 {len(trains)} 趟，已勾选 {len(selected)} 趟；含未起售和无票车次"
        )

    @Slot(str)
    def _on_train_lookup_failed(self, message: str):
        self._lookup_trains_btn.setEnabled(self._api is not None)
        if self._train_lookup_revision != self._train_form_revision:
            self._train_lookup_status.setText("查询条件已变化，请重新查询车次")
            return
        self._train_lookup_status.setText(f"查询失败：{message}")

    @Slot()
    def _on_train_lookup_finished(self):
        thread = self._train_lookup_thread
        self._train_lookup_thread = None
        if thread is not None:
            thread.deleteLater()

    @Slot(list)
    def _on_train_selection_changed(self, codes: list[str]):
        self._train_filter.setText(",".join(codes))
        self._train_lookup_status.setText(
            f"共 {self._train_selector._list.count()} 趟，已勾选 {len(codes)} 趟"
        )

    # ---- Task CRUD ----

    def _show_new_task_dialog(self):
        """Show dialog to create a new task or switch to detail panel."""
        self._load_station_combos()
        # Clear inputs
        self._task_name_input.setText("")
        self._train_filter.clear()
        self._clear_train_list(invalidate=False)
        self._train_selection_needs_refresh = False
        self._passenger_selector.set_selected([])
        self._interval_spin.setValue(self._default_interval)
        self._task_name_input.setFocus()
        self._detail_stack.setCurrentIndex(1)
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._state_label.setText("未开始 (新建)")
        self._current_editing_id = None

    def _save_current_config(self):
        """Create a task or update the selected task's saved configuration."""
        name = self._task_name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请输入任务名称")
            return

        from_st = self._from_input.currentText().strip()
        to_st = self._to_input.currentText().strip()
        if not from_st or not to_st:
            QMessageBox.warning(self, "提示", "请输入出发站和到达站")
            return
        if self._train_selection_needs_refresh:
            QMessageBox.warning(self, "提示", "日期或车站已变化，请重新查询并勾选车次")
            return
        if self._train_list_loaded and not self._train_selector.selected_codes():
            QMessageBox.warning(self, "提示", "请至少勾选一趟车次，避免误抢其他车次")
            return

        task_id = getattr(self, "_current_editing_id", None)
        is_update = task_id in self._tasks
        if is_update and self._monitor.get_task_state(task_id) not in (
            None, "COMPLETED", "FAILED", "STOPPED"
        ):
            QMessageBox.warning(self, "提示", "请先停止任务，再修改并保存车次条件")
            return
        if not is_update:
            task_id = str(uuid.uuid4())[:8]

        # Build config
        config = TaskConfig(
            task_id=task_id,
            task_name=name,
            from_station=from_st,
            to_station=to_st,
            date_start=self._date_start.date().toString("yyyy-MM-dd"),
            date_end=self._date_end.date().toString("yyyy-MM-dd"),
            seat_types=self._seat_selector.get_selected(),
            train_filter=self._train_filter.text().strip(),
            passengers=self._passenger_selector.get_selected(),
            auto_book=self._auto_book_cb.isChecked(),
            query_interval=self._interval_spin.value(),
        )

        updated = {**self._tasks, config.task_id: config}
        if not self._persist_tasks(updated):
            return
        self._tasks[config.task_id] = config
        self._current_editing_id = config.task_id

        if is_update:
            for row in range(self._task_list.count()):
                item = self._task_list.item(row)
                if item.data(Qt.UserRole) == task_id:
                    item.setText(name)
                    break
        else:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, config.task_id)
            self._task_list.addItem(item)
            self._task_list.setCurrentItem(item)

        QMessageBox.information(self, "成功", f"任务 [{name}] 已保存！点击 [开始抢票] 启动")

    def _start_current_task(self):
        """Handle the start button without a Qt signal lambda cycle."""
        return self._start_task(show_login_reminder=True)

    def _start_task(self, show_login_reminder: bool):
        """Start the currently displayed task."""
        task_id = getattr(self, '_current_editing_id', None)
        # Or get from selected list item
        if not task_id:
            item = self._task_list.currentItem()
            if item:
                task_id = item.data(Qt.UserRole)
        if not task_id or task_id not in self._tasks:
            QMessageBox.warning(self, "提示", "请先保存任务配置")
            return

        config = self._tasks[task_id]
        if self._train_selection_needs_refresh:
            QMessageBox.warning(self, "提示", "日期或车站已变化，请重新查询并勾选车次")
            return
        if self._train_list_loaded and not self._train_selector.selected_codes():
            QMessageBox.warning(self, "提示", "请先勾选目标车次并保存配置")
            return
        selected_item = self._task_list.currentItem()
        if selected_item and selected_item.data(Qt.UserRole) == task_id:
            saved = (
                config.task_name, config.from_station, config.to_station,
                config.date_start, config.date_end, config.train_filter,
                config.seat_types, config.passengers, config.auto_book,
                config.query_interval,
            )
            current = (
                self._task_name_input.text().strip(),
                self._from_input.currentText().strip(),
                self._to_input.currentText().strip(),
                self._date_start.date().toString("yyyy-MM-dd"),
                self._date_end.date().toString("yyyy-MM-dd"),
                self._train_filter.text().strip(),
                self._seat_selector.get_selected(),
                self._passenger_selector.get_selected(),
                self._auto_book_cb.isChecked(),
                self._interval_spin.value(),
            )
            if current != saved:
                QMessageBox.warning(self, "提示", "任务配置尚未保存，请先点击 [保存配置]")
                return
        # Validate
        code_from = self._station.get_code(config.from_station)
        code_to = self._station.get_code(config.to_station)
        if not code_from or not code_to:
            QMessageBox.warning(self, "提示", "无法解析车站代码，请检查站名")
            return

        if not config.passengers:
            QMessageBox.warning(self, "提示", "请至少选择一位乘客")
            return

        booking_message = self._monitor.get_all_task_states().get(task_id, {}).get(
            "booking_message", ""
        )
        account = getattr(getattr(self._api, "_sm", None), "username", "")
        guard = OrderIntentStore.for_username(account) if account else None
        if booking_message.startswith("订单状态待核实：") or (guard and guard.pending()):
            answer = QMessageBox.question(
                self, "先核实订单",
                "请先在 12306 官网或 App 确认没有待支付、排队中的订单。"
                "确认没有未完成订单后，是否重新开始抢票？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
            if guard:
                guard.clear()

        # Start through monitor
        if self._monitor.get_task_state(task_id) in ("COMPLETED", "FAILED", "STOPPED"):
            self._monitor.remove_task(task_id)
        success = self._monitor.add_task(config)
        if success:
            self._start_btn.setEnabled(False)
            self._stop_btn.setEnabled(True)
            self._state_label.setText("▶ 运行中")
            self._state_label.setStyleSheet("font-weight: 600;")
            self.task_started.emit(task_id)
            if show_login_reminder:
                QMessageBox.information(
                    self, "登录提醒", "请保持登录12306手机账号在线"
                )
        return success

    def _stop_current_task(self):
        """Stop the currently displayed task."""
        task_id = getattr(self, '_current_editing_id', None)
        item = self._task_list.currentItem()
        if item:
            task_id = item.data(Qt.UserRole)

        if task_id:
            self._monitor.stop_task(task_id)
            self._start_btn.setEnabled(True)
            self._stop_btn.setEnabled(False)
            self._state_label.setText("已停止")
            self._state_label.setStyleSheet("font-weight: 600;")

    def _delete_current_task(self):
        """Delete the currently displayed task."""
        task_id = getattr(self, '_current_editing_id', None)
        item = self._task_list.currentItem()
        if item:
            task_id = item.data(Qt.UserRole)

        if task_id:
            resp = QMessageBox.question(self, "确认删除",
                                        f"确定删除任务 [{self._tasks[task_id].task_name}] 吗？")
            if resp == QMessageBox.Yes:
                updated = {key: value for key, value in self._tasks.items() if key != task_id}
                if not self._persist_tasks(updated):
                    return
                self._monitor.remove_task(task_id)
                self._tasks.pop(task_id, None)
                # Remove from list
                row = self._task_list.currentRow()
                if row >= 0:
                    self._task_list.takeItem(row)

    def _start_all(self):
        """Start all configured tasks."""
        started = False
        for task_id in self._tasks:
            self._current_editing_id = task_id
            started = self._start_task(show_login_reminder=False) or started
        if started:
            QMessageBox.information(self, "登录提醒", "请保持登录12306手机账号在线")

    def _stop_all(self):
        """Stop all running tasks."""
        self._monitor.stop_all()
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)

    # ---- Task list interaction ----

    def _on_task_selected(self, row: int):
        """Handle task selection in the list."""
        if row < 0:
            return
        item = self._task_list.item(row)
        task_id = item.data(Qt.UserRole)
        if task_id in self._tasks:
            config = self._tasks[task_id]
            switching_task = getattr(self, "_current_editing_id", None) != task_id
            self._current_editing_id = task_id
            if switching_task:
                self._clear_train_list(invalidate=False)
            # Populate form
            self._load_station_combos()
            self._task_name_input.setText(config.task_name)
            self._from_input.setCurrentText(config.from_station)
            self._to_input.setCurrentText(config.to_station)
            self._date_start.setDate(QDate.fromString(config.date_start, "yyyy-MM-dd"))
            self._date_end.setDate(QDate.fromString(config.date_end, "yyyy-MM-dd"))
            self._train_filter.setText(config.train_filter)
            self._interval_spin.setValue(config.query_interval)
            self._passenger_selector.set_selected(config.passengers)
            self._seat_selector.set_selected(config.seat_types)
            self._auto_book_cb.setChecked(config.auto_book)
            if switching_task:
                self._train_selection_needs_refresh = False
            self._detail_stack.setCurrentIndex(1)

            # Update status
            state = self._monitor.get_task_state(task_id)
            if state:
                if state in ("COMPLETED", "FAILED", "STOPPED"):
                    self._start_btn.setEnabled(True)
                    self._stop_btn.setEnabled(False)
                else:
                    self._start_btn.setEnabled(False)
                    self._stop_btn.setEnabled(True)
                self._state_label.setText(state)
            else:
                self._start_btn.setEnabled(True)
                self._stop_btn.setEnabled(False)
                self._state_label.setText("已保存 (未开始)")
            info = self._monitor.get_all_task_states().get(task_id, {})
            self._update_stats(info)
            self._query_result_label.setText(info.get("query_summary", "尚无查询结果"))
            self._booking_label.setText(info.get("booking_message", "尚未尝试下单"))

    def _update_stats(self, info):
        self._stats_label.setText(
            f"查询次数: {info.get('query_count', 0)} | 命中: {info.get('match_count', 0)}"
            f" | 下单: {info.get('submit_count', 0)} | 重试: {info.get('retry_count', 0)}"
        )

    # ---- Monitor signal handlers ----

    @Slot(str)
    def _on_task_added(self, task_id: str):
        self._state_label.setText("▶ 运行中")
        self._state_label.setStyleSheet("font-weight: 600;")

    @Slot(str)
    def _on_task_removed(self, task_id: str):
        pass

    @Slot(str, int, int, str)
    def _on_query_result(self, task_id: str, queries: int, matches: int, summary: str):
        if getattr(self, "_current_editing_id", None) != task_id:
            return
        info = self._monitor.get_all_task_states().get(task_id, {})
        self._update_stats(dict(info, query_count=queries, match_count=matches))
        self._query_result_label.setText(summary)

    @Slot(str, bool, str)
    def _on_booking_status(self, task_id: str, success: bool, message: str):
        if getattr(self, "_current_editing_id", None) != task_id:
            return
        self._update_stats(self._monitor.get_all_task_states().get(task_id, {}))
        self._booking_label.setText(
            f"下单成功：{message}" if success else
            message if message.startswith("订单状态待核实：") else
            f"下单失败：{message}"
        )

    @Slot(str, str)
    def _on_task_state_changed(self, task_id: str, state: str):
        if getattr(self, '_current_editing_id', None) == task_id:
            self._state_label.setText(state)
            if state in ("COMPLETED",):
                self._state_label.setStyleSheet("font-weight: 600;")
                self._start_btn.setEnabled(True)
                self._stop_btn.setEnabled(False)
            elif state in ("FAILED",):
                self._state_label.setStyleSheet("font-weight: 600;")
                self._start_btn.setEnabled(True)
                self._stop_btn.setEnabled(False)
            elif state == "STOPPED":
                self._state_label.setStyleSheet("font-weight: 600;")
                self._start_btn.setEnabled(True)
                self._stop_btn.setEnabled(False)
            elif state == "QUERYING":
                self._state_label.setStyleSheet("font-weight: 600;")

        # Update stats
        states = self._monitor.get_all_task_states()
        if task_id in states and getattr(self, '_current_editing_id', None) == task_id:
            info = states[task_id]
            self._update_stats(info)

