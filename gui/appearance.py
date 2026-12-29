"""Small macOS appearance helpers that keep Qt's native widget style."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFormLayout, QPushButton


THEME_LABELS = {
    "system": "跟随系统",
    "light": "浅色",
    "dark": "深色",
    "starry": "星空",
    "ocean": "海洋",
}


def apply_appearance_theme(theme: str) -> None:
    """Use Qt's color-scheme hint without replacing the platform style."""
    app = QApplication.instance()
    if app is None:
        return
    schemes = {
        "system": Qt.ColorScheme.Unknown,
        "light": Qt.ColorScheme.Light,
        "dark": Qt.ColorScheme.Dark,
        "starry": Qt.ColorScheme.Dark,
        "ocean": Qt.ColorScheme.Dark,
    }
    app.styleHints().setColorScheme(schemes.get(theme, Qt.ColorScheme.Unknown))
    if theme not in {"starry", "ocean"}:
        app.setStyleSheet("")
        return

    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    stars = (root / "assets" / "starry.png").as_posix()
    pane_background = f'#101c33 url("{stars}") repeat top left'
    if theme == "ocean":
        pane_background = "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #123a49,stop:1 #081e30)"
    stylesheet = """
        QMainWindow, QDialog { background-color: #0b1428; }
        QTabWidget::pane {
            background: $pane;
            border: 1px solid #304363;
        }
        QLabel, QCheckBox, QGroupBox { color: #e6edff; }
        QGroupBox {
            background-color: rgba(14, 26, 48, 215);
            border: 1px solid #34496f;
            border-radius: 9px;
            margin-top: 12px;
        }
        QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTextEdit,
        QPlainTextEdit, QListView, QTableView {
            background-color: #101d35;
            color: #e6edff;
            selection-background-color: #385991;
            selection-color: #ffffff;
        }
        QTableView { alternate-background-color: #172743; gridline-color: #304363; }
    """.replace("$pane", pane_background)
    if theme == "ocean":
        for original, ocean in (
            ("#0b1428", "#092331"), ("#304363", "#2a5966"),
            ("#34496f", "#316575"), ("rgba(14, 26, 48, 215)", "rgba(10, 40, 54, 225)"),
            ("#101d35", "#0c2939"), ("#172743", "#133647"),
            ("#385991", "#246f78"), ("#e6edff", "#e2f7fa"),
        ):
            stylesheet = stylesheet.replace(original, ocean)
    app.setStyleSheet(stylesheet)



def configure_form(form: QFormLayout) -> None:
    """Keep forms left aligned and let fields use the window width on macOS."""
    form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
    form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(10)


def style_primary_button(button: QPushButton) -> None:
    """Give the main action a restrained macOS accent while other controls stay native."""
    button.setStyleSheet("""
        QPushButton {
            background-color: #007aff;
            color: white;
            border: none;
            border-radius: 8px;
            padding: 7px 16px;
            font-weight: 600;
        }
        QPushButton:hover { background-color: #006be6; }
        QPushButton:pressed { background-color: #005ecb; }
        QPushButton:disabled {
            background-color: palette(mid);
            color: palette(window-text);
        }
    """)
