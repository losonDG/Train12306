"""Checked query results become a saved, stopped task."""

import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from config.settings import SettingsManager
from core.monitor.ticket_monitor import TicketMonitor
from core.task_store import load_tasks
from gui.query_page import QueryPage
from gui.task_page import TaskPage
from gui.widgets.train_table import TrainTableModel
from gui.widgets.seat_selector import SeatSelector
from utils.station_parser import StationParser


def test_all_result_rows_can_be_checked_including_presale():
    QApplication.instance() or QApplication([])
    model = TrainTableModel()
    model.set_tickets([
        {"train_code": "G101", "status": "可订", "can_book": True},
        {"train_code": "D901", "status": "14点50分起售", "can_book": False},
    ])
    for row in range(2):
        index = model.index(row, 0)
        assert model.flags(index) & Qt.ItemIsUserCheckable
        assert model.setData(index, Qt.Checked, Qt.CheckStateRole)
    assert model.checked_codes() == ["G101", "D901"]
    model.set_tickets([{"train_code": "G202", "status": "无票"}])
    assert model.checked_codes() == []


def test_quick_book_creates_stopped_task_with_checked_trains(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    path = tmp_path / "tasks.json"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(SettingsManager, "tasks_file", property(lambda self: path))
    monitor = TicketMonitor(station)
    query = QueryPage(station)
    task_page = TaskPage(station, monitor)
    query.set_api(SimpleNamespace(get_passenger_list=lambda: [
        {"passenger_name": "甲", "passenger_type_name": "成人"},
    ]))
    query._from_input.setCurrentText("上海虹桥")
    query._to_input.setCurrentText("南京南")
    query._table.update_tickets([
        {"train_code": "G101", "status": "可订"},
        {"train_code": "D901", "status": "14点50分起售"},
    ])
    query._last_query_route = (
        query._date_input.date().toString("yyyy-MM-dd"), "上海虹桥", "南京南"
    )
    for row in range(2):
        assert query._table.model().setData(
            query._table.model().index(row, 0), Qt.Checked, Qt.CheckStateRole
        )
    monkeypatch.setattr(query, "_choose_passengers", lambda passengers: ["甲"])
    seat_prompts = []
    monkeypatch.setattr(query, "_choose_seats", lambda current: (
        seat_prompts.append(current) or ["硬卧", "二等座"]
    ))
    monkeypatch.setattr(query, "_ask_task_name", lambda codes: "指定车次")
    created = []
    query.quick_task_requested.connect(created.append)

    query._on_quick_book()

    assert len(created) == 1
    config = created[0]
    assert config.train_filter == "G101,D901"
    assert config.passengers == ["甲"]
    assert seat_prompts == [query._seat_selector.get_selected()]
    assert config.seat_types == ["硬卧", "二等座"]
    assert config.from_station == "上海虹桥"
    assert config.to_station == "南京南"
    assert task_page.add_quick_task(config)
    assert task_page._task_list.count() == 1
    assert "未开始" in task_page._state_label.text()
    assert monitor.task_count == 0
    assert next(iter(load_tasks(path).values())) == config
    query.deleteLater()
    task_page.deleteLater()


def test_seat_dialog_starts_with_query_selection_and_saves_changes():
    app = QApplication.instance() or QApplication([])
    station = SimpleNamespace(name_to_code={})
    query = QueryPage(station)

    def choose_soft_sleeper():
        dialog = app.activeModalWidget()
        selector = dialog.findChild(SeatSelector)
        assert selector.get_selected() == ["二等座"]
        selector.set_selected(["软卧"])
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()

    QTimer.singleShot(0, choose_soft_sleeper)
    assert query._choose_seats(["二等座"]) == ["软卧"]
    query.deleteLater()


def test_query_side_by_side_without_seat_columns():
    app = QApplication.instance() or QApplication([])
    page = QueryPage(SimpleNamespace(name_to_code={}))
    page.resize(1200, 650)
    page.show()
    app.processEvents()
    assert page._seat_selector.mapTo(page, page._seat_selector.rect().topRight()).x() < page._table.mapTo(page, page._table.rect().topLeft()).x()
    assert page._table.model().HEADERS == [
        "勾选", "车次", "状态/起售时间", "出发站", "到达站", "出发时间", "到达时间", "历时"
    ]
    page.close()
    page.deleteLater()
