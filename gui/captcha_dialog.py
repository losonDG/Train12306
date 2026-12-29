"""Captcha dialog — modal window for manual captcha input.

Displays the 12306 8-grid captcha image and allows the user
to click on cells that match the prompt.
"""

from typing import Optional

from PySide6.QtCore import Qt, Signal, QPoint
from PySide6.QtGui import QPixmap, QPainter, QPen, QColor, QMouseEvent, QPaintEvent
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QWidget, QSizePolicy,
)

from core.captcha.coord_mapper import CoordMapper


class CaptchaImageWidget(QWidget):
    """Clickable image widget for captcha cell selection."""

    cell_clicked = Signal(int)    # cell index 0-7
    cell_deselected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap: Optional[QPixmap] = None
        self._mapper = CoordMapper()
        self._selected_cells: set[int] = set()
        self._hovered_cell: int = -1
        self.setMouseTracking(True)
        self.setMinimumSize(300, 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_image(self, image_bytes: bytes):
        """Load captcha image from bytes."""
        pixmap = QPixmap()
        if not image_bytes or not pixmap.loadFromData(image_bytes) or pixmap.isNull():
            raise ValueError("验证码图片无效，请重新获取")
        self._pixmap = pixmap
        self._mapper = CoordMapper(pixmap.width(), pixmap.height())
        self._selected_cells.clear()
        self.update()

    def get_answer(self) -> str:
        """Get the coordinate answer string for selected cells."""
        return self._mapper.coords_to_answer_string(list(self._selected_cells))

    def clear_selection(self):
        self._selected_cells.clear()
        self.update()

    def mousePressEvent(self, event: QMouseEvent):
        if not self._pixmap:
            return
        cell = self._mapper.coord_to_cell(event.pos().x(), event.pos().y())
        if cell is not None:
            if cell in self._selected_cells:
                self._selected_cells.discard(cell)
                self.cell_deselected.emit(cell)
            else:
                self._selected_cells.add(cell)
                self.cell_clicked.emit(cell)
            self.update()

    def paintEvent(self, event: QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        if self._pixmap:
            # Scale pixmap to widget size
            scaled = self._pixmap.scaled(
                self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            # Center the image
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)

            # Draw grid overlay on the scaled image
            painter.save()
            painter.translate(x, y)
            painter.scale(scaled.width() / self._pixmap.width(),
                          scaled.height() / self._pixmap.height())

            # Draw cell borders
            pen = QPen(QColor(255, 255, 255, 80), 1)
            painter.setPen(pen)
            cell_w = self._pixmap.width() // 4
            cell_h = self._pixmap.height() // 2
            for row in range(2):
                for col in range(4):
                    rect = (col * cell_w, row * cell_h, cell_w, cell_h)
                    painter.drawRect(*rect)

            # Highlight selected cells
            highlight = QColor(0, 200, 83, 120)
            painter.setBrush(highlight)
            painter.setPen(QPen(QColor(0, 200, 83), 2))
            for idx in self._selected_cells:
                row = idx // 4
                col = idx % 4
                rect = (col * cell_w, row * cell_h, cell_w, cell_h)
                painter.drawRect(*rect)

            # Draw cell numbers
            painter.setPen(QColor(255, 255, 255, 100))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            for idx in range(8):
                row = idx // 4
                col = idx % 4
                number = str(idx + 1)
                painter.drawText(
                    col * cell_w + 4, (row + 1) * cell_h - 4, number
                )

            painter.restore()


class CaptchaDialog(QDialog):
    """Modal dialog for manual captcha input."""

    def __init__(self, image_bytes: bytes, parent=None):
        super().__init__(parent)
        self.setWindowTitle("验证码输入 — 点击包含目标物品的图片")
        self.setModal(True)
        self.setMinimumSize(400, 300)
        self._answer: Optional[str] = None
        self._init_ui(image_bytes)

    def _init_ui(self, image_bytes: bytes):
        layout = QVBoxLayout(self)

        # Captcha image widget
        self._image_widget = CaptchaImageWidget()
        self._image_widget.set_image(image_bytes)
        layout.addWidget(self._image_widget)

        # Instruction label
        instructions = QLabel(
            "请点击图中所有包含 <b>提示文字中物品</b> 的图片格子\n"
            "（仔细观察图中提示文字，如'路牌'、'打字机'等，选中所有匹配的格子）"
        )
        instructions.setAlignment(Qt.AlignCenter)
        instructions.setStyleSheet("font-size: 12px; padding: 8px;")
        layout.addWidget(instructions)

        # Current selection label
        self._selection_label = QLabel("当前未选择任何格子")
        self._selection_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._selection_label)

        self._image_widget.cell_clicked.connect(self._on_selection_changed)
        self._image_widget.cell_deselected.connect(self._on_selection_changed)

        # Buttons
        btn_layout = QHBoxLayout()

        refresh_btn = QPushButton("刷新验证码")
        refresh_btn.clicked.connect(lambda: self.done(2))  # code 2 = refresh
        btn_layout.addWidget(refresh_btn)

        btn_layout.addStretch()

        clear_btn = QPushButton("清除选择")
        clear_btn.clicked.connect(lambda: self._image_widget.clear_selection())
        btn_layout.addWidget(clear_btn)

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        confirm_btn = QPushButton("确认")
        confirm_btn.setDefault(True)
        confirm_btn.clicked.connect(self._on_confirm)
        btn_layout.addWidget(confirm_btn)

        layout.addLayout(btn_layout)

    def _on_confirm(self):
        self._answer = self._image_widget.get_answer()
        if self._answer:
            self.accept()
        else:
            # No cells selected — maybe user didn't understand
            self._selection_label.setText("⚠️ 请至少选择一个格子！")
            self._selection_label.setStyleSheet("font-weight: 600;")

    def _on_selection_changed(self, _):
        selected = self._image_widget._selected_cells
        if selected:
            indices = [str(i + 1) for i in sorted(selected)]
            self._selection_label.setText(f"已选择格子: {', '.join(indices)}")
            self._selection_label.setStyleSheet("font-weight: 600;")
        else:
            self._selection_label.setText("当前未选择任何格子")
            self._selection_label.setStyleSheet("")

    @property
    def answer(self) -> Optional[str]:
        return self._answer
