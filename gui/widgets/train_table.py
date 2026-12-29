"""Train ticket table widget — QTableView with color-coded availability."""

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor, QBrush, QPalette
from PySide6.QtWidgets import QApplication, QTableView, QHeaderView


class TrainTableModel(QAbstractTableModel):
    """Table model for 12306 ticket query results."""

    HEADERS = [
        "勾选", "车次", "状态/起售时间", "出发站", "到达站", "出发时间", "到达时间",
        "历时",
    ]

    def __init__(self):
        super().__init__()
        self._tickets: list[dict] = []
        self._checked_codes: set[str] = set()

    def set_tickets(self, tickets: list[dict]):
        """Replace all tickets."""
        self.beginResetModel()
        self._tickets = tickets
        self._checked_codes.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._tickets)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.HEADERS)

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None

        ticket = self._tickets[index.row()]
        col = index.column()

        if col == 0:
            if role == Qt.CheckStateRole:
                return Qt.Checked if ticket.get("train_code") in self._checked_codes else Qt.Unchecked
            if role == Qt.TextAlignmentRole:
                return int(Qt.AlignCenter)
            return None

        if role == Qt.DisplayRole:
            return self._get_value(ticket, col - 1)

        if role == Qt.ToolTipRole:
            return self._get_value(ticket, col - 1)

        if role == Qt.BackgroundRole and col == 2 and "起售" in ticket.get("status", ""):
            dark = QApplication.palette().color(QPalette.Base).lightness() < 128
            return QBrush(QColor("#423e2b" if dark else "#fff8e7"))

        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignCenter)

        return None

    def flags(self, index: QModelIndex):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0:
            flags |= Qt.ItemIsUserCheckable
        return flags

    def setData(self, index: QModelIndex, value, role=Qt.EditRole):
        if not index.isValid() or index.column() != 0 or role != Qt.CheckStateRole:
            return False
        code = self._tickets[index.row()].get("train_code")
        if not code:
            return False
        if value == Qt.Checked or value == Qt.CheckState.Checked.value:
            self._checked_codes.add(code)
        else:
            self._checked_codes.discard(code)
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        return True

    def checked_codes(self) -> list[str]:
        return [ticket["train_code"] for ticket in self._tickets
                if ticket.get("train_code") in self._checked_codes]

    def headerData(self, section: int, orientation: Qt.Orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            if section < len(self.HEADERS):
                return self.HEADERS[section]
        return None

    def _get_value(self, ticket: dict, col: int) -> str:
        keys = [
            "train_code", "status", "from", "to", "start_time", "arrive_time",
            "duration",
        ]
        return str(ticket.get(keys[col], "")) if col < len(keys) else ""

    def get_ticket(self, row: int) -> dict:
        """Get the ticket dict at a given row."""
        if 0 <= row < len(self._tickets):
            return self._tickets[row]
        return {}


class TrainTable(QTableView):
    """QTableView configured for displaying train ticket results."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._model = TrainTableModel()
        self.setModel(self._model)

        # Configure appearance
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QTableView.SelectRows)
        self.setSelectionMode(QTableView.SingleSelection)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setDefaultSectionSize(30)

        # Configure header
        header = self.horizontalHeader()
        header.setMinimumSectionSize(48)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)

        self.verticalHeader().setVisible(False)

    def update_tickets(self, tickets: list[dict]):
        """Update table with new ticket data."""
        self._model.set_tickets(tickets)

    def get_selected_ticket(self) -> dict:
        """Get the currently selected ticket dict."""
        indexes = self.selectedIndexes()
        if indexes:
            return self._model.get_ticket(indexes[0].row())
        return {}

    def checked_codes(self) -> list[str]:
        return self._model.checked_codes()

    def clear(self):
        """Clear all rows."""
        self._model.set_tickets([])
