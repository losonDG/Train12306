"""Order history page — displays and manages completed/pending orders."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QLabel,
)


class OrderPage(QWidget):
    """Order history viewer."""

    HEADERS = [
        "下单时间", "车次", "出发-到达", "日期",
        "席别", "乘客", "订单号", "状态", "操作",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._api = None
        self._init_ui()

    def set_api(self, api):
        self._api = api

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("我的订单"))
        toolbar.addStretch()
        refresh_btn = QPushButton("刷新订单")
        refresh_btn.clicked.connect(self._refresh)
        toolbar.addWidget(refresh_btn)
        layout.addLayout(toolbar)

        # Table
        self._table = QTableWidget()
        self._table.setColumnCount(len(self.HEADERS))
        self._table.setHorizontalHeaderLabels(self.HEADERS)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setDefaultSectionSize(30)

        header = self._table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.Stretch)

        layout.addWidget(self._table)

    def _refresh(self):
        """Refresh order list from 12306."""
        if not self._api:
            QMessageBox.warning(self, "提示", "请先登录")
            return

        self._table.setRowCount(0)

        try:
            data = self._api.get_order_list()
            orders = data.get("data", {}).get("orderDBList", [])

            self._table.setRowCount(len(orders))
            for row, order in enumerate(orders):
                items = [
                    QTableWidgetItem(order.get("order_date", "")),
                    QTableWidgetItem(order.get("station_train_code", "")),
                    QTableWidgetItem(f"{order.get('from_station_name', '')} → "
                                     f"{order.get('to_station_name', '')}"),
                    QTableWidgetItem(order.get("start_train_date", "")),
                    QTableWidgetItem(order.get("seat_type_name", "")),
                    QTableWidgetItem(order.get("passenger_name", "")),
                    QTableWidgetItem(str(order.get("sequence_no", ""))),
                    QTableWidgetItem(order.get("ticket_status_name", "未知")),
                ]
                for col, item in enumerate(items):
                    item.setTextAlignment(Qt.AlignCenter)
                    self._table.setItem(row, col, item)

                # Add cancel button for unpaid orders
                status = order.get("ticket_status_name", "")
                if status in ("待支付",):
                    cancel_btn = QPushButton("取消")
                    sequence_no = str(order.get("sequence_no", ""))
                    cancel_btn.clicked.connect(
                        lambda checked, s=sequence_no: self._cancel_order(s)
                    )
                    self._table.setCellWidget(row, 8, cancel_btn)

        except Exception as e:
            QMessageBox.critical(self, "错误", f"获取订单失败: {e}")

    def _cancel_order(self, sequence_no: str):
        """Cancel an unpaid order."""
        reply = QMessageBox.question(
            self, "确认取消",
            f"确定取消订单 {sequence_no} 吗？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes and self._api:
            try:
                if self._api.cancel_order(sequence_no):
                    QMessageBox.information(self, "成功", "订单已取消")
                    self._refresh()
                else:
                    QMessageBox.warning(self, "失败", "取消失败，请重试")
            except Exception as e:
                QMessageBox.critical(self, "错误", str(e))
