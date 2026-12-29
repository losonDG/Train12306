"""Settings page — notification, booking, and appearance configuration."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QFormLayout, QLineEdit, QSpinBox, QCheckBox,
    QComboBox, QDoubleSpinBox, QPushButton, QScrollArea,
    QMessageBox, QLabel,
)

from config.settings import settings
from gui.appearance import (
    THEME_LABELS, apply_appearance_theme, configure_form, style_primary_button,
)


class SettingsPage(QWidget):
    """Application settings configuration page."""

    query_interval_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        # ---- Email Notification ----
        email_group = QGroupBox("邮件通知")
        email_layout = QVBoxLayout(email_group)

        self._email_enabled = QCheckBox("启用邮件通知")
        email_layout.addWidget(self._email_enabled)

        email_form = QFormLayout()
        configure_form(email_form)
        self._email_smtp = QLineEdit()
        self._email_smtp.setPlaceholderText("smtp.qq.com")
        email_form.addRow("SMTP服务器:", self._email_smtp)

        self._email_port = QSpinBox()
        self._email_port.setRange(1, 65535)
        self._email_port.setValue(465)
        email_form.addRow("端口:", self._email_port)

        self._email_sender = QLineEdit()
        self._email_sender.setPlaceholderText("sender@example.com")
        email_form.addRow("发件邮箱:", self._email_sender)

        self._email_password = QLineEdit()
        self._email_password.setEchoMode(QLineEdit.Password)
        self._email_password.setPlaceholderText("SMTP授权码 (非邮箱密码)")
        email_form.addRow("授权码:", self._email_password)

        self._email_receiver = QLineEdit()
        self._email_receiver.setPlaceholderText("receiver@example.com")
        email_form.addRow("收件邮箱:", self._email_receiver)

        email_layout.addLayout(email_form)

        email_test_btn = QPushButton("发送测试邮件")
        email_test_btn.clicked.connect(self._test_email)
        email_layout.addWidget(email_test_btn)

        # Toggle form sensitivity
        def toggle_email(enabled):
            for w in [self._email_smtp, self._email_port, self._email_sender,
                       self._email_password, self._email_receiver, email_test_btn]:
                w.setEnabled(enabled)
        self._email_enabled.toggled.connect(toggle_email)
        toggle_email(False)

        layout.addWidget(email_group)

        # ---- WeChat Notification ----
        wechat_group = QGroupBox("微信通知")
        wechat_layout = QVBoxLayout(wechat_group)

        self._wechat_enabled = QCheckBox("启用微信通知")
        wechat_layout.addWidget(self._wechat_enabled)

        wechat_form = QFormLayout()
        configure_form(wechat_form)
        self._wechat_platform = QComboBox()
        self._wechat_platform.addItems(["serverchan", "pushplus", "wecom_bot"])
        wechat_form.addRow("平台:", self._wechat_platform)

        self._wechat_token = QLineEdit()
        self._wechat_token.setEchoMode(QLineEdit.Password)
        self._wechat_token.setPlaceholderText("Token / Key / SendKey")
        wechat_form.addRow("Token:", self._wechat_token)

        wechat_layout.addLayout(wechat_form)

        wechat_test_btn = QPushButton("发送测试消息")
        wechat_test_btn.clicked.connect(self._test_wechat)
        wechat_layout.addWidget(wechat_test_btn)

        def toggle_wechat(enabled):
            for w in [self._wechat_platform, self._wechat_token, wechat_test_btn]:
                w.setEnabled(enabled)
        self._wechat_enabled.toggled.connect(toggle_wechat)
        toggle_wechat(False)

        layout.addWidget(wechat_group)

        # ---- Booking Settings ----
        booking_group = QGroupBox("抢票设置")
        booking_form = QFormLayout(booking_group)
        configure_form(booking_form)

        self._interval_spin = QDoubleSpinBox()
        self._interval_spin.setDecimals(1)
        self._interval_spin.setSingleStep(0.1)
        self._interval_spin.setRange(0.2, 60.0)
        self._interval_spin.setValue(settings.query_interval)
        self._interval_spin.setSuffix(" 秒")
        booking_form.addRow("默认查询间隔:", self._interval_spin)

        self._max_retries = QSpinBox()
        self._max_retries.setRange(1, 10)
        self._max_retries.setValue(settings.max_retries)
        booking_form.addRow("最大重试次数:", self._max_retries)

        layout.addWidget(booking_group)

        # ---- Appearance ----
        appearance_group = QGroupBox("外观")
        appearance_form = QFormLayout(appearance_group)
        configure_form(appearance_form)

        self._theme_combo = QComboBox()
        for key, label in THEME_LABELS.items():
            self._theme_combo.addItem(label, key)
        self._theme_combo.setCurrentIndex(self._theme_combo.findData(settings.gui_theme))
        self._theme_combo.currentIndexChanged.connect(
            lambda: apply_appearance_theme(self._theme_combo.currentData())
        )
        appearance_form.addRow("主题:", self._theme_combo)

        self._tray_cb = QCheckBox("最小化到系统托盘")
        self._tray_cb.setChecked(True)
        appearance_form.addRow("", self._tray_cb)

        layout.addWidget(appearance_group)

        # ---- Save Button ----
        save_btn = QPushButton("保存设置")
        save_btn.setMinimumHeight(32)
        save_btn.setDefault(True)
        style_primary_button(save_btn)
        save_btn.clicked.connect(self._save_settings)
        layout.addWidget(save_btn)

        layout.addStretch()
        scroll.setWidget(panel)

        # Main layout
        outer = QVBoxLayout(self)
        outer.addWidget(scroll)

    def _test_email(self):
        """Send a test email."""
        try:
            from core.notification.email_notifier import EmailNotifier
            notifier = EmailNotifier(
                smtp_server=self._email_smtp.text(),
                smtp_port=self._email_port.value(),
                sender=self._email_sender.text(),
                password=self._email_password.text(),
                receiver=self._email_receiver.text(),
            )
            if notifier.test():
                QMessageBox.information(self, "成功", "测试邮件发送成功！")
            else:
                QMessageBox.warning(self, "失败", "测试邮件发送失败，请检查配置")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"发送失败: {e}")

    def _test_wechat(self):
        """Send a test WeChat message."""
        try:
            from core.notification.wechat_notifier import WechatNotifier
            notifier = WechatNotifier(
                platform=self._wechat_platform.currentText(),
                token=self._wechat_token.text(),
            )
            if notifier.test():
                QMessageBox.information(self, "成功", "测试消息发送成功！")
            else:
                QMessageBox.warning(self, "失败", "测试消息发送失败，请检查Token")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"发送失败: {e}")

    def _save_settings(self):
        """Persist the booking defaults and update the current task form."""
        try:
            settings.update_booking_defaults(
                self._interval_spin.value(), self._max_retries.value()
            )
            settings.update_gui_theme(self._theme_combo.currentData())
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self.query_interval_changed.emit(self._interval_spin.value())
        apply_appearance_theme(settings.gui_theme)
        QMessageBox.information(
            self, "提示",
            f"默认查询间隔和最大重试次数已保存到：\n{settings.config_file}\n"
            "通知账号等其他设置请在 .env 中编辑。"
        )
