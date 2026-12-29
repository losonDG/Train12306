"""Email notifier using SMTP over SSL/TLS."""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime

from loguru import logger

from core.notification.base import BaseNotifier


class EmailNotifier(BaseNotifier):
    """Send email notifications via SMTP.

    Supports QQ, 163, Gmail, and other standard SMTP servers.
    Uses SSL on port 465 by default, or STARTTLS on port 587.
    """

    def __init__(
        self,
        smtp_server: str,
        smtp_port: int,
        sender: str,
        password: str,
        receiver: str,
    ):
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.sender = sender
        self.password = password  # SMTP authorization code, not login password
        self.receiver = receiver

    def send(self, title: str, content: str) -> bool:
        """Send an email notification."""
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = f"[12306抢票] {title}"
            msg["From"] = self.sender
            msg["To"] = self.receiver
            msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S +0800")

            # Plain text body
            text_part = MIMEText(content, "plain", "utf-8")
            msg.attach(text_part)

            # HTML body (formatted ticket info)
            html_content = self._build_html(title, content)
            html_part = MIMEText(html_content, "html", "utf-8")
            msg.attach(html_part)

            # Send
            if self.smtp_port == 465:
                # SSL connection
                with smtplib.SMTP_SSL(self.smtp_server, self.smtp_port, timeout=30) as server:
                    server.login(self.sender, self.password)
                    server.sendmail(self.sender, self.receiver, msg.as_string())
            else:
                # STARTTLS connection
                with smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=30) as server:
                    server.starttls()
                    server.login(self.sender, self.password)
                    server.sendmail(self.sender, self.receiver, msg.as_string())

            logger.info(f"Email sent to {self.receiver}: {title}")
            return True

        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            return False

    def test(self) -> bool:
        """Send a test email."""
        return self.send(
            title="测试邮件",
            content="这是一封来自12306抢票系统的测试邮件。\n"
                     f"发送时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                     "如果您收到此邮件，说明邮件通知配置正确。",
        )

    def _build_html(self, title: str, content: str) -> str:
        """Build a simple HTML email body with ticket info formatting."""
        content_html = content.replace("\n", "<br>")
        return f"""
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><style>
            body {{ font-family: 'Microsoft YaHei', sans-serif; }}
            .header {{ background: #1a73e8; color: white; padding: 16px; border-radius: 8px 8px 0 0; }}
            .body {{ padding: 16px; border: 1px solid #ddd; border-top: none; border-radius: 0 0 8px 8px; }}
            .footer {{ color: #888; font-size: 12px; margin-top: 16px; }}
        </style></head>
        <body>
            <div class="header"><h2>🚄 {title}</h2></div>
            <div class="body">{content_html}</div>
            <div class="footer">📧 由12306自动抢票系统发送 — {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
        </body>
        </html>
        """
