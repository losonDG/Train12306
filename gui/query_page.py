"""Query page — ticket search form and results table."""

from datetime import datetime
import uuid

from PySide6.QtCore import Qt, QThread, Signal, QDate
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QFormLayout, QLineEdit, QPushButton, QDateEdit,
    QComboBox, QCompleter, QMessageBox, QLabel, QDialog,
    QDialogButtonBox, QInputDialog, QScrollArea, QFrame,
)

from core.booking.booking_engine import TaskConfig
from core.api_client import APIClient, SessionExpiredError
from core.session_manager import SessionManager
from utils.station_parser import StationParser
from utils.ticket_parser import TicketParser, TicketInfo, is_seat_available
from utils.date_utils import today_str, tomorrow_str
from config.settings import settings as app_settings
from gui.widgets.train_table import TrainTable
from gui.widgets.seat_selector import SeatSelector
from gui.widgets.passenger_selector import PassengerSelector
from gui.appearance import configure_form, style_primary_button


class QueryPage(QWidget):
    """Ticket query page with search form and results table."""

    quick_task_requested = Signal(object)

    def __init__(self, station_parser: StationParser, parent=None):
        super().__init__(parent)
        self._station = station_parser
        self._api: APIClient = None
        self._last_query_route: tuple[str, str, str] | None = None
        self._init_ui()

    def set_api(self, api: APIClient):
        """Set the API client after login."""
        self._api = api

    def _init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        # ---- Query Form ----
        form_group = QGroupBox("查询条件")
        form = QFormLayout(form_group)
        configure_form(form)

        # Date
        self._date_input = QDateEdit()
        self._date_input.setCalendarPopup(True)
        self._date_input.setDate(QDate.fromString(tomorrow_str(), "yyyy-MM-dd"))
        self._date_input.setMinimumDate(QDate.currentDate())
        self._date_input.setMaximumWidth(220)
        form.addRow("日期:", self._date_input)

        # From station
        self._from_input = QComboBox()
        self._from_input.setEditable(True)
        self._from_input.setMinimumWidth(200)
        self._from_input.setMaximumWidth(420)
        form.addRow("出发站:", self._from_input)

        # To station
        self._to_input = QComboBox()
        self._to_input.setEditable(True)
        self._to_input.setMinimumWidth(200)
        self._to_input.setMaximumWidth(420)
        form.addRow("到达站:", self._to_input)

        # Train filter
        self._filter_input = QLineEdit()
        self._filter_input.setMaximumWidth(520)
        self._filter_input.setPlaceholderText("如: G* (高铁), D* (动车), G1*")
        form.addRow("车次过滤:", self._filter_input)

        # Seat selector
        self._seat_selector = SeatSelector()
        form.addRow(self._seat_selector)
        form.addRow(QLabel("席别仅用于统计可订车次，不隐藏其他车次。"))

        # Query button
        btn_layout = QHBoxLayout()
        self._query_btn = QPushButton("查询车票")
        self._query_btn.setMinimumHeight(36)
        self._query_btn.setMinimumWidth(120)
        self._query_btn.setDefault(True)
        style_primary_button(self._query_btn)
        self._query_btn.clicked.connect(self._do_query)
        btn_layout.addWidget(self._query_btn)
        btn_layout.addStretch()

        self._status_label = QLabel("")
        btn_layout.addWidget(self._status_label)
        self._status_label.setWordWrap(True)
        form.addRow(btn_layout)
        sidebar = QScrollArea()
        sidebar.setFrameShape(QFrame.NoFrame)
        sidebar.setWidgetResizable(True)
        sidebar.setWidget(form_group)
        sidebar.setFixedWidth(max(370, form_group.minimumSizeHint().width() + 16))
        layout.addWidget(sidebar)

        # ---- Results Table ----
        result_group = QGroupBox("查询结果")
        result_layout = QVBoxLayout(result_group)

        self._table = TrainTable()
        self._table.doubleClicked.connect(self._on_double_click)
        result_layout.addWidget(self._table)

        # Bottom bar
        bottom = QHBoxLayout()
        self._result_count = QLabel("")
        self._result_count.setWordWrap(True)
        bottom.addWidget(self._result_count)
        bottom.addStretch()
        self._quick_book_btn = QPushButton("创建抢票任务…")
        self._quick_book_btn.clicked.connect(self._on_quick_book)
        bottom.addWidget(self._quick_book_btn)
        result_layout.addLayout(bottom)

        layout.addWidget(result_group, 1)

        # Populate station autocomplete
        self._load_stations()

    def _load_stations(self):
        """Load station names into combo boxes with autocomplete."""
        stations = self._station.name_to_code
        names = sorted(stations.keys())

        completer = QCompleter(names)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)

        self._from_input.addItems(names)
        self._from_input.setCompleter(completer)

        completer2 = QCompleter(names)
        completer2.setCaseSensitivity(Qt.CaseInsensitive)
        completer2.setFilterMode(Qt.MatchContains)
        self._to_input.addItems(names)
        self._to_input.setCompleter(completer2)

    def _do_query(self):
        """Execute a ticket query."""
        if not self._api:
            QMessageBox.warning(self, "提示", "请先在登录页面登录12306账号")
            return

        from_station = self._from_input.currentText().strip()
        to_station = self._to_input.currentText().strip()

        if not from_station or not to_station:
            QMessageBox.warning(self, "提示", "请输入出发站和到达站")
            return

        train_date = self._date_input.date().toString("yyyy-MM-dd")
        self._last_query_route = None
        self._table.clear()

        self._query_btn.setEnabled(False)
        self._status_label.setText("查询中...")

        try:
            from_code = self._station.get_code(from_station)
            to_code = self._station.get_code(to_station)

            if not from_code:
                QMessageBox.warning(self, "提示", f"未找到出发站: {from_station}")
                self._query_btn.setEnabled(True)
                self._status_label.setText("")
                return
            if not to_code:
                QMessageBox.warning(self, "提示", f"未找到到达站: {to_station}")
                self._query_btn.setEnabled(True)
                self._status_label.setText("")
                return

            # Check login
            if not self._api._sm.is_logged_in:
                try:
                    self._api._sm.check_login_status()
                    if not self._api._sm.is_logged_in:
                        QMessageBox.warning(self, "提示", "登录已过期，请重新登录")
                        self._query_btn.setEnabled(True)
                        self._status_label.setText("")
                        return
                except Exception:
                    pass

            data = self._api.query_tickets(train_date, from_code, to_code)
            tickets = TicketParser.parse(data, station_parser=self._station)

            # Keep unavailable and presale trains visible; seats affect only the summary.
            train_filter = self._filter_input.text().strip() or None
            seat_types = self._seat_selector.get_selected()
            filtered = TicketParser.filter_tickets(
                tickets,
                train_filter=train_filter,
                seat_types=None,
                require_bookable=False,
            )

            # Update table
            table_data = []
            for t in filtered:
                row = {
                    "train_code": t.train_code,
                    "status": (
                        t.sale_message or "暂不可订" if not t.can_book else
                        "可订" if t.has_ticket else "无票"
                    ),
                    "can_book": t.can_book,
                    "from": t.from_station_name,
                    "to": t.to_station_name,
                    "start_time": t.start_time,
                    "arrive_time": t.arrive_time,
                    "duration": t.duration,
                }
                table_data.append(row)

            self._table.update_tickets(table_data)
            self._last_query_route = (train_date, from_station, to_station)
            selected_available = sum(
                t.can_book and any(
                    is_seat_available(t.get_seat_count(seat))
                    for seat in (seat_types or t.seats)
                )
                for t in filtered
            )
            self._result_count.setText(
                f"共 {len(filtered)} 趟列车（所选席别当前可订 {selected_available} 趟；"
                f"总计 {len(tickets)} 趟）"
            )
            self._status_label.setText(f"查询完成 · {datetime.now().strftime('%H:%M:%S')}")

        except SessionExpiredError:
            QMessageBox.warning(self, "提示", "登录已过期，请重新登录")
        except Exception as e:
            QMessageBox.critical(self, "查询失败", str(e))
            self._status_label.setText("查询失败")
        finally:
            self._query_btn.setEnabled(True)

    def _on_double_click(self, index):
        """Handle double-click on a ticket row."""
        ticket = self._table.get_selected_ticket()
        if ticket:
            self._status_label.setText(
                f"选中: {ticket.get('train_code', '')} "
                f"{ticket.get('from', '')}→{ticket.get('to', '')}"
            )

    def _on_quick_book(self):
        """Collect passengers and a name for a stopped task."""
        codes = self._table.checked_codes()
        if not codes:
            QMessageBox.information(self, "提示", "请先勾选至少一趟目标车次")
            return
        route = self._last_query_route
        if route is None or route != (
            self._date_input.date().toString("yyyy-MM-dd"),
            self._from_input.currentText().strip(),
            self._to_input.currentText().strip(),
        ):
            QMessageBox.warning(self, "提示", "查询条件已变化，请重新查询并勾选车次")
            return
        if self._api is None:
            QMessageBox.warning(self, "提示", "请先登录 12306")
            return
        try:
            passengers = self._api.get_passenger_list() or []
        except Exception as exc:
            QMessageBox.warning(self, "读取乘客失败", str(exc))
            return
        if not passengers:
            QMessageBox.warning(self, "提示", "没有可选的常用乘客，请在 12306 官网添加后重试")
            return
        selected = self._choose_passengers(passengers)
        if not selected:
            return
        seats = self._choose_seats(self._seat_selector.get_selected())
        if not seats:
            return
        name = self._ask_task_name(codes)
        if not name:
            return
        self.quick_task_requested.emit(TaskConfig(
            task_id=str(uuid.uuid4())[:8],
            task_name=name,
            from_station=route[1],
            to_station=route[2],
            date_start=route[0],
            date_end=route[0],
            seat_types=seats,
            train_filter=",".join(codes),
            passengers=selected,
            auto_book=True,
            query_interval=app_settings.query_interval,
        ))

    def _choose_passengers(self, passengers: list[dict]) -> list[str]:
        dialog = QDialog(self)
        dialog.setWindowTitle("选择乘车人")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("选择此任务的乘车人："))
        selector = PassengerSelector(parent=dialog)
        selector.set_passengers(passengers)
        layout.addWidget(selector)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("下一步：选择席别")

        def accept_selected():
            if selector.get_selected():
                dialog.accept()
            else:
                QMessageBox.warning(dialog, "提示", "请至少选择一位乘车人")

        buttons.accepted.connect(accept_selected)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return selector.get_selected() if dialog.exec() == QDialog.Accepted else []

    def _choose_seats(self, current: list[str]) -> list[str]:
        dialog = QDialog(self)
        dialog.setWindowTitle("选择可接受的席别")
        dialog.setMinimumWidth(700)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("勾选这项任务可以尝试预订的席别："))
        selector = SeatSelector(parent=dialog)
        selector.set_selected(current)
        layout.addWidget(selector)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("下一步：任务名称")

        def accept_selected():
            if selector.get_selected():
                dialog.accept()
            else:
                QMessageBox.warning(dialog, "提示", "请至少选择一种席别")

        buttons.accepted.connect(accept_selected)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return selector.get_selected() if dialog.exec() == QDialog.Accepted else []

    def _ask_task_name(self, codes: list[str]) -> str:
        suggested = f"{codes[0]}{'等' if len(codes) > 1 else ''} 抢票"
        while True:
            name, accepted = QInputDialog.getText(
                self, "创建任务", "任务名称：", text=suggested
            )
            if not accepted:
                return ""
            if name.strip():
                return name.strip()
            QMessageBox.warning(self, "提示", "请输入任务名称")

