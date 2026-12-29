"""Packaged task choices survive relaunch without starting a booking task."""

import json
import sys
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMessageBox

from config.settings import SettingsManager
from core.booking.booking_engine import TaskConfig
from core.monitor.ticket_monitor import TicketMonitor
from core.task_store import load_tasks, save_tasks
from gui.task_page import TaskPage
from utils.station_parser import StationParser


def test_task_store_round_trip_and_private_file(tmp_path):
    path = tmp_path / "tasks.json"
    task = TaskConfig(
        task_id="saved", task_name="目标车次", from_station="上海虹桥",
        to_station="南京南", date_start="2026-12-15", date_end="2026-12-15",
        train_filter="G101", seat_types=["二等座"], passengers=["甲"],
        query_interval=1.0,
    )
    save_tasks(path, {task.task_id: task})
    restored = load_tasks(path)
    assert restored["saved"] == task
    assert path.stat().st_mode & 0o077 == 0


def test_legacy_waitlist_choice_is_ignored_without_losing_task(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps([{
        "task_id": "old", "task_name": "旧任务", "from_station": "上海虹桥",
        "to_station": "南京南", "date_start": "2026-12-15",
        "date_end": "2026-12-15", "train_filter": "G101",
        "enable_waitlist": True,
    }]), encoding="utf-8")

    tasks = load_tasks(path)

    assert tasks["old"].train_filter == "G101"
    assert not hasattr(tasks["old"], "enable_waitlist")
    save_tasks(path, tasks)
    assert "enable_waitlist" not in path.read_text(encoding="utf-8")


def test_task_page_loads_saved_task_without_starting_it(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    path = tmp_path / "tasks.json"
    task = TaskConfig(
        task_id="saved", task_name="目标车次", from_station="上海虹桥",
        to_station="南京南", date_start="2026-12-15", date_end="2026-12-15",
        train_filter="G101", seat_types=["二等座"], passengers=["甲"],
        query_interval=1.0,
    )
    save_tasks(path, {task.task_id: task})
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(SettingsManager, "tasks_file", property(lambda self: path))

    monitor = TicketMonitor(station)
    page = TaskPage(station, monitor)

    assert page._tasks["saved"] == task
    assert page._task_list.count() == 1
    assert monitor.task_count == 0
    assert "未开始" in page._state_label.text()
    page.set_api(SimpleNamespace(get_passenger_list=lambda: [{"passenger_name": "甲"}]))
    assert page._passenger_selector.get_selected() == ["甲"]
    page.deleteLater()


def test_packaged_task_page_writes_new_task_to_user_directory(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    path = tmp_path / "tasks.json"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(SettingsManager, "tasks_file", property(lambda self: path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)

    page = TaskPage(station, TicketMonitor(station))
    page._show_new_task_dialog()
    page._task_name_input.setText("新任务")
    page._from_input.setCurrentText("上海虹桥")
    page._to_input.setCurrentText("南京南")
    page._train_filter.setText("G101")
    page._save_current_config()

    assert len(load_tasks(path)) == 1
    assert next(iter(load_tasks(path).values())).train_filter == "G101"
    page.deleteLater()
