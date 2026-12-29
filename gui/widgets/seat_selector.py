"""Seat type selector widget."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QCheckBox, QGroupBox,
)


class SeatSelector(QGroupBox):
    """Seat type checkbox group with preference ordering."""

    selection_changed = Signal(list)  # ordered list of selected seat types

    SEAT_TYPES = [
        "商务座", "特等座", "一等座", "二等座",
        "高级软卧", "一等卧", "二等卧", "软卧", "动卧",
        "硬卧", "软座", "硬座", "无座",
    ]

    # Which seats belong to which category
    HIGH_SPEED_SEATS = ["商务座", "特等座", "一等座", "二等座"]
    REGULAR_SEATS = ["软座", "硬座", "无座"]

    def __init__(self, title: str = "席别选择", parent=None):
        super().__init__(title, parent)
        self._checkboxes: dict[str, QCheckBox] = {}
        self._default_checked = ["二等座", "一等座", "硬卧"]
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)

        # Create rows by category
        categories = [
            ("高铁/动车:", self.HIGH_SPEED_SEATS),
            ("动车卧铺:", ["一等卧", "二等卧", "动卧"]),
            ("卧铺:", ["高级软卧", "软卧", "硬卧"]),
            ("普通:", self.REGULAR_SEATS),
        ]

        for label, seats in categories:
            row = QHBoxLayout()
            # Category label (stretch to align right)
            from PySide6.QtWidgets import QLabel
            lbl = QLabel(label)
            lbl.setFixedWidth(65)
            row.addWidget(lbl)

            for seat in seats:
                cb = QCheckBox(seat)
                if seat in self._default_checked:
                    cb.setChecked(True)
                cb.toggled.connect(self._on_toggle)
                self._checkboxes[seat] = cb
                row.addWidget(cb)
            row.addStretch()
            main_layout.addLayout(row)

        # "Select all high-speed" shortcut
        from PySide6.QtWidgets import QPushButton
        shortcuts = QHBoxLayout()
        btn_hs = QPushButton("高铁/动车全选")
        btn_hs.clicked.connect(lambda: self._toggle_group(self.HIGH_SPEED_SEATS))
        btn_all = QPushButton("全选")
        btn_all.clicked.connect(lambda: self._select_all())
        btn_none = QPushButton("全不选")
        btn_none.clicked.connect(lambda: self._deselect_all())

        shortcuts.addWidget(btn_hs)
        shortcuts.addWidget(btn_all)
        shortcuts.addWidget(btn_none)
        shortcuts.addStretch()
        main_layout.addLayout(shortcuts)

    def get_selected(self) -> list[str]:
        """Get selected seat types in checkbox order (preference order)."""
        return [s for s in self.SEAT_TYPES
                if s in self._checkboxes and self._checkboxes[s].isChecked()]

    def set_selected(self, seat_types: list[str]):
        """Set checked seats."""
        for seat, cb in self._checkboxes.items():
            cb.setChecked(seat in seat_types)

    def _on_toggle(self):
        self.selection_changed.emit(self.get_selected())

    def _select_all(self):
        for cb in self._checkboxes.values():
            cb.setChecked(True)

    def _deselect_all(self):
        for cb in self._checkboxes.values():
            cb.setChecked(False)

    def _toggle_group(self, group: list[str]):
        # Toggle: if all checked, uncheck all; otherwise check all
        all_checked = all(self._checkboxes[s].isChecked()
                          for s in group if s in self._checkboxes)
        for s in group:
            if s in self._checkboxes:
                self._checkboxes[s].setChecked(not all_checked)


# Need this import for the nested usage above
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout
