"""Captcha responses must be images before the login UI can display them."""

import io
import os
from types import SimpleNamespace

import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.api_client import APIClient, APIError
from gui.captcha_dialog import CaptchaImageWidget


class FakeResponse:
    content = b""

    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


def make_client(content):
    session = SimpleNamespace(get=lambda *args, **kwargs: FakeResponse(content))
    manager = SimpleNamespace(session=session, update_referer=lambda url: None)
    return APIClient(manager)


@pytest.mark.parametrize("content", [b"", b"<html>error</html>"])
def test_captcha_endpoint_rejects_non_images(content):
    with pytest.raises(APIError, match="图形验证码"):
        make_client(content).get_captcha_image()


def test_captcha_endpoint_accepts_real_image():
    buffer = io.BytesIO()
    Image.new("RGB", (293, 190), "white").save(buffer, format="PNG")
    content = buffer.getvalue()

    assert make_client(content).get_captcha_image() == content


def test_captcha_widget_rejects_invalid_image_instead_of_showing_blank():
    QApplication.instance() or QApplication([])
    widget = CaptchaImageWidget()

    with pytest.raises(ValueError, match="验证码图片"):
        widget.set_image(b"")

    assert widget._pixmap is None


