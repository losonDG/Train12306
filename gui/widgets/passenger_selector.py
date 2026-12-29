"""Passenger selector widget — checkbox list for saved passengers."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QGroupBox, QCheckBox,
    QPushButton, QHBoxLayout, QScrollArea,
)


class PassengerSelector(QGroupBox):
    """Checkbox list that displays saved passengers for selection."""

    selection_changed = Signal(list)  # selected passenger names

    def __init__(self, title: str = "选择乘客", parent=None):
        super().__init__(title, parent)
        self._checkboxes: dict[str, QCheckBox] = {}
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)

        # Scroll area for checkboxes
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(180)

        self._checkbox_widget = QWidget()
        self._checkbox_layout = QVBoxLayout(self._checkbox_widget)
        self._checkbox_layout.setAlignment(Qt.AlignTop)
        scroll.setWidget(self._checkbox_widget)

        layout.addWidget(scroll)

        # Buttons
        btn_layout = QHBoxLayout()
        self._select_all_btn = QPushButton("全选")
        self._select_all_btn.clicked.connect(self._select_all)
        self._deselect_all_btn = QPushButton("全不选")
        self._deselect_all_btn.clicked.connect(self._deselect_all)

        btn_layout.addWidget(self._select_all_btn)
        btn_layout.addWidget(self._deselect_all_btn)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

    def set_passengers(self, passengers: list[dict]):
        """Populate checkboxes from passenger list.

        Each passenger dict should have:
            passenger_name, passenger_id_no, passenger_type_name
        """
        # Clear checkboxes and the old trailing stretch before rebuilding.
        while self._checkbox_layout.count():
            item = self._checkbox_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._checkboxes.clear()

        for p in passengers:
            name = p.get("passenger_name", "")
            id_type = p.get("passenger_type_name", "成人")
            display = f"{name} ({id_type})"
            cb = QCheckBox(display)
            cb.setProperty("passenger_data", p)
            cb.toggled.connect(self._on_toggle)
            self._checkbox_layout.addWidget(cb)
            self._checkboxes[name] = cb

        # Add stretch at the end
        self._checkbox_layout.addStretch()

    def set_selected(self, names: list[str]):
        selected = set(names)
        for name, checkbox in self._checkboxes.items():
            checkbox.setChecked(name in selected)

    def get_selected(self) -> list[str]:
        """Get list of selected passenger names."""
        return [name for name, cb in self._checkboxes.items() if cb.isChecked()]

    def get_selected_data(self) -> list[dict]:
        """Get full passenger data for selected passengers."""
        result = []
        for cb in self._checkboxes.values():
            if cb.isChecked():
                data = cb.property("passenger_data")
                if data:
                    result.append(data)
        return result

    def _on_toggle(self):
        self.selection_changed.emit(self.get_selected())

    def _select_all(self):
        for cb in self._checkboxes.values():
            cb.setChecked(True)

    def _deselect_all(self):
        for cb in self._checkboxes.values():
            cb.setChecked(False)
