"""The macOS bundle must never write into its read-only resource directory."""

import sys
from pathlib import Path

import yaml


def test_frozen_settings_bootstrap_writable_user_files(tmp_path, monkeypatch):
    from config import settings as settings_module

    bundle = tmp_path / "bundle"
    (bundle / "config").mkdir(parents=True)
    (bundle / "config" / "config.yaml").write_text(
        yaml.safe_dump({"query": {"interval": 0.3}}), encoding="utf-8"
    )
    (bundle / "config" / "stations.json").write_text("{}", encoding="utf-8")
    (bundle / ".env").write_text("ACCOUNT_PASSWORD=should_not_load\n", encoding="utf-8")

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(settings_module.SettingsManager, "_instance", None)

    packaged = settings_module.SettingsManager()
    writable = home / "Library" / "Application Support" / "Train12306"
    assert packaged.base_dir == bundle
    assert packaged.data_dir == writable
    assert packaged.cookies_dir == writable / "cookies"
    assert packaged.cache_dir == writable / "cache"
    assert packaged.stations_file == writable / "cache" / "stations.json"
    assert packaged.stations_file.read_text(encoding="utf-8") == "{}"
    assert packaged.logs_dir == home / "Library" / "Logs" / "Train12306"
    assert (writable / "config.yaml").is_file()
    assert packaged.get("query.interval") == 0.3
    assert not (writable / ".env").exists()
    assert (bundle / "config" / "stations.json").read_text(encoding="utf-8") == "{}"
