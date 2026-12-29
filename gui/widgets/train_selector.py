"""Checkbox list of trains returned for one route and travel date."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout

from utils.ticket_parser import TicketInfo


class TrainSelector(QGroupBox):
    selection_changed = Signal(list)

    def __init__(self, parent=None):
        super().__init__("当天车次", parent)
        layout = QVBoxLayout(self)
        self._list = QListWidget()
        self._list.setMaximumHeight(190)
        self._list.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._list)

        actions = QHBoxLayout()
        select_all = QPushButton("全选")
        select_all.clicked.connect(self.select_all)
        actions.addWidget(select_all)
        clear_all = QPushButton("清空勾选")
        clear_all.clicked.connect(self.clear_selection)
        actions.addWidget(clear_all)
        actions.addStretch()
        layout.addLayout(actions)

    def set_trains(self, trains: list[TicketInfo], selected_codes: list[str] | None = None):
        selected = set(selected_codes or [])
        self._list.blockSignals(True)
        self._list.clear()
        for train in trains:
            status = (
                "可订：" + ", ".join(train.available_seats)
                if train.can_book and train.has_ticket else
                train.sale_message or "无票"
            )
            label = (
                f"{train.train_code}  {train.from_station_name}→{train.to_station_name}  "
                f"{train.start_time}-{train.arrive_time}  {status}"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, train.train_code)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if train.train_code in selected else Qt.Unchecked)
            self._list.addItem(item)
        self._list.blockSignals(False)

    def clear(self):
        self._list.clear()

    def selected_codes(self) -> list[str]:
        return [
            self._list.item(row).data(Qt.UserRole)
            for row in range(self._list.count())
            if self._list.item(row).checkState() == Qt.Checked
        ]

    def select_all(self):
        for row in range(self._list.count()):
            self._list.item(row).setCheckState(Qt.Checked)

    def clear_selection(self):
        for row in range(self._list.count()):
            self._list.item(row).setCheckState(Qt.Unchecked)

    def _on_item_changed(self, _item):
        self.selection_changed.emit(self.selected_codes())
