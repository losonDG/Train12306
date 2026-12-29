"""Desktop login through the official 12306 website."""

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QGroupBox, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from config.settings import settings
from core.api_client import APIClient
from core.session_manager import SessionManager
from gui.official_login_dialog import OfficialLoginDialog
from gui.appearance import configure_form, style_primary_button


class SavedSessionThread(QThread):
    checked = Signal(object, bool)

    def __init__(self, username: str, parent=None):
        super().__init__(parent)
        self.username = username

    def run(self):
        manager = SessionManager(self.username)
        valid = bool(manager.session.cookies) and manager.check_login_status()
        self.checked.emit(manager, valid)


class LoginPage(QWidget):
    """Use official login and share its verified session with the app."""

    login_success = Signal(str)
    login_failed = Signal(str)
    logged_out = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._session_mgr: SessionManager | None = None
        self._api: APIClient | None = None
        self._is_logged_in = False
        self._restore_thread: SavedSessionThread | None = None
        self._login_in_progress = False
        self._init_ui()

    def start_restore(self):
        """Check saved cookies with 12306 before reusing them."""
        username = self._username_input.text().strip()
        if not username or self._is_logged_in or self._restore_thread:
            return
        if not SessionManager.cookie_path_for(username).is_file():
            return
        self._status_detail.setText("正在核验已保存的登录状态…")
        thread = SavedSessionThread(username, self)
        self._restore_thread = thread
        thread.checked.connect(self._on_restore_checked)
        thread.finished.connect(self._on_restore_finished)
        thread.start()

    def _on_restore_checked(self, manager: SessionManager, valid: bool):
        if valid and not self._is_logged_in and not self._login_in_progress:
            self._activate_session(manager, "已通过 12306 官网核实保存的登录状态")
        else:
            manager.session.close()
            if not valid and not self._is_logged_in:
                self._status_detail.setText("保存的登录状态已过期，请在 12306 官网重新登录")

    def _on_restore_finished(self):
        if self._restore_thread:
            self._restore_thread.deleteLater()
            self._restore_thread = None

    def shutdown(self):
        if self._restore_thread and self._restore_thread.isRunning():
            self._restore_thread.wait()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)
        account_group = QGroupBox("账号信息")
        form = QFormLayout(account_group)
        configure_form(form)

        self._username_input = QLineEdit()
        self._username_input.setPlaceholderText("12306 账号或手机号")
        self._username_input.setText(settings.account_username())
        form.addRow("账号:", self._username_input)

        self._login_btn = QPushButton("在 12306 官网登录")
        self._login_btn.setMinimumHeight(36)
        style_primary_button(self._login_btn)
        self._login_btn.clicked.connect(self._do_login)
        form.addRow("", self._login_btn)

        self._logout_btn = QPushButton("退出登录")
        self._logout_btn.setVisible(False)
        self._logout_btn.clicked.connect(self._do_logout)
        form.addRow("", self._logout_btn)
        layout.addWidget(account_group)

        note = QLabel("登录窗口会打开 12306 官网。请在网页中自行完成密码、短信或扫码验证。")
        note.setWordWrap(True)
        layout.addWidget(note)

        status_group = QGroupBox("登录状态")
        status_layout = QVBoxLayout(status_group)
        self._status_label = QLabel("未登录")
        status_layout.addWidget(self._status_label)
        self._status_detail = QLabel("")
        self._status_detail.setWordWrap(True)
        status_layout.addWidget(self._status_detail)
        layout.addWidget(status_group)
        layout.addStretch()

    def _do_login(self):
        username = self._username_input.text().strip()
        if not username:
            QMessageBox.warning(self, "提示", "请先输入 12306 账号或手机号")
            return

        manager = SessionManager(username)
        manager.session.cookies.clear()  # do not mix an old session with this login
        dialog = OfficialLoginDialog(manager, self)
        self._login_in_progress = True
        result = dialog.exec()
        self._login_in_progress = False
        verified = dialog.verified
        dialog.deleteLater()
        if result != QDialog.Accepted or not verified:
            manager.session.close()
            return

        self._activate_session(manager, "已通过 12306 官网核实登录状态")

    def _activate_session(self, manager: SessionManager, detail: str):
        if self._session_mgr and self._session_mgr is not manager:
            self._session_mgr.session.close()
        self._session_mgr = manager
        self._api = APIClient(manager)
        self._is_logged_in = True
        self._status_label.setText(f"已登录 ({manager.username})")
        self._status_detail.setText(detail)
        self._login_btn.setVisible(False)
        self._logout_btn.setVisible(True)
        self.login_success.emit(manager.username)

    def _do_logout(self):
        if self._session_mgr:
            self._session_mgr.clear_cookies()
            self._session_mgr.session.close()
        self._session_mgr = None
        self._api = None
        self._is_logged_in = False
        self._status_label.setText("未登录")
        self._status_detail.setText("")
        self._login_btn.setVisible(True)
        self._logout_btn.setVisible(False)
        self.logged_out.emit()

    @property
    def is_logged_in(self) -> bool:
        return self._is_logged_in

    @property
    def session_manager(self) -> SessionManager | None:
        return self._session_mgr

    @property
    def api_client(self) -> APIClient | None:
        return self._api
