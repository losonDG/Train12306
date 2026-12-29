from copy import deepcopy

import yaml
from PySide6.QtWidgets import QApplication, QMessageBox

from config.settings import SettingsManager, settings
from gui.settings_page import SettingsPage


def test_settings_page_saves_interval_and_retry_limit(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump(settings._config), encoding="utf-8")
    monkeypatch.setattr(settings, "_config", deepcopy(settings._config))
    monkeypatch.setattr(SettingsManager, "config_file", property(lambda self: config_file))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)

    page = SettingsPage()
    page._interval_spin.setValue(1.0)
    page._max_retries.setValue(5)
    page._save_settings()

    saved = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert saved["query"]["interval"] == 1.0
    assert saved["booking"]["max_retries"] == 5
    assert settings.query_interval == 1.0
    assert settings.max_retries == 5
    page.deleteLater()
