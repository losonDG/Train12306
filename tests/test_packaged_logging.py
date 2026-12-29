"""Windowed macOS bundles have no attached terminal stream."""

import sys


def test_logging_starts_without_terminal_stderr(tmp_path, monkeypatch):
    from config.settings import SettingsManager
    from utils.logger import setup_logging

    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(SettingsManager, "logs_dir", property(lambda self: tmp_path))
    setup_logging()
    assert list(tmp_path.glob("app_*.log"))
