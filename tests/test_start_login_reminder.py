"""Starting booking tasks reminds the user to stay signed in on mobile."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication, QMessageBox

from core.booking.booking_engine import TaskConfig
from core.monitor.ticket_monitor import TicketMonitor
from gui.task_page import TaskPage
from utils.station_parser import StationParser


def make_page():
    QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    return TaskPage(station, TicketMonitor(station))


def test_single_start_reminds_after_task_has_started(monkeypatch):
    page = make_page()
    page._passenger_selector.set_passengers([{"passenger_name": "甲"}])
    date = QDate.currentDate().toString("yyyy-MM-dd")
    config = TaskConfig(
        task_id="reminder-test", task_name="指定车次", from_station="上海虹桥",
        to_station="南京南", date_start=date, date_end=date,
        train_filter="G550", passengers=["甲"],
        seat_types=page._seat_selector.get_selected(),
        query_interval=page._interval_spin.value(),
    )
    assert page.add_quick_task(config)

    events = []
    monkeypatch.setattr(page._monitor, "add_task", lambda _: events.append("started") or True)
    monkeypatch.setattr(
        QMessageBox, "information",
        lambda parent, title, message: events.append((title, message)),
    )

    page._start_btn.click()

    assert events[0] == "started"
    assert len(events) == 2
    assert "请保持登录12306手机账号在线" in events[1][1]
    page.deleteLater()


def test_start_all_shows_only_one_reminder(monkeypatch):
    page = make_page()
    page._tasks = {"first": object(), "second": object()}
    starts = []
    reminders = []
    monkeypatch.setattr(
        page, "_start_task",
        lambda show_login_reminder=True: starts.append(show_login_reminder) or True,
    )
    monkeypatch.setattr(
        QMessageBox, "information",
        lambda parent, title, message: reminders.append(message),
    )

    page._start_all()

    assert starts == [False, False]
    assert reminders == ["请保持登录12306手机账号在线"]
    page.deleteLater()
