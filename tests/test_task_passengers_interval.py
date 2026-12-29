"""Task configuration loads saved passengers and preserves fractional intervals."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QDate, QThread, Signal
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QMessageBox

from core.monitor.ticket_monitor import TicketMonitor
from core.booking.booking_engine import BookingEngine, TaskConfig
from core.booking.order_submitter import OrderResult
from gui.task_page import TaskPage
from utils.station_parser import StationParser
from utils.ticket_parser import TicketInfo


def make_page():
    QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    return TaskPage(station, TicketMonitor(station))


def test_login_populates_and_logout_clears_passenger_choices():
    page = make_page()
    passengers = [
        {"passenger_name": "甲", "passenger_type_name": "成人"},
        {"passenger_name": "乙", "passenger_type_name": "成人"},
    ]

    page.set_api(SimpleNamespace(get_passenger_list=lambda: passengers))
    assert list(page._passenger_selector._checkboxes) == ["甲", "乙"]

    page.set_api(None)
    assert page._passenger_selector._checkboxes == {}


def test_passenger_refresh_preserves_selection():
    page = make_page()
    api = SimpleNamespace(get_passenger_list=lambda: [{"passenger_name": "甲"}])
    page.set_api(api)
    page._passenger_selector.set_selected(["甲"])

    page._load_passengers()

    assert page._passenger_selector.get_selected() == ["甲"]


def test_missing_passenger_data_shows_zero_without_crashing():
    page = make_page()

    page.set_api(SimpleNamespace(get_passenger_list=lambda: None))

    assert page._passenger_selector._checkboxes == {}
    assert "0 位" in page._passenger_status.text()


def test_task_interval_accepts_and_restores_0_2_seconds(monkeypatch):
    page = make_page()
    assert isinstance(page._interval_spin, QDoubleSpinBox)
    page._show_new_task_dialog()
    page._task_name_input.setText("测试任务")
    page._from_input.setCurrentText("北京")
    page._to_input.setCurrentText("上海")
    page._interval_spin.setValue(0.2)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)

    page._save_current_config()
    saved = page._tasks[page._current_editing_id]
    page._interval_spin.setValue(3.0)
    page._on_task_selected(page._task_list.currentRow())

    assert saved.query_interval == 0.2
    assert page._interval_spin.value() == 0.2


def test_saving_train_filter_updates_selected_task_instead_of_creating_another(monkeypatch):
    page = make_page()
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    page._show_new_task_dialog()
    page._task_name_input.setText("指定车次")
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._save_current_config()
    task_id = page._current_editing_id

    page._train_filter.setText("G550")
    page._save_current_config()

    assert page._task_list.count() == 1
    assert page._current_editing_id == task_id
    assert page._tasks[task_id].train_filter == "G550"


def test_start_refuses_unsaved_train_filter_to_avoid_booking_other_trains(monkeypatch):
    page = make_page()
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    page._show_new_task_dialog()
    page._task_name_input.setText("指定车次")
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._passenger_selector.set_passengers([{"passenger_name": "甲"}])
    page._passenger_selector.set_selected(["甲"])
    page._save_current_config()
    page._train_filter.setText("G550")
    calls = []
    monkeypatch.setattr(page._monitor, "add_task", lambda config: calls.append(config) or True)

    page._start_current_task()

    assert calls == []
    assert any("保存" in warning for warning in warnings)


def make_train(code, can_book=True, sale_message="", seat_status="有"):
    return TicketInfo(
        train_no=f"internal-{code}", train_code=code,
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="07:22", arrive_time="11:18", duration="03:56",
        start_date="2026-12-02", secret_str="secret",
        seats={"二等座": seat_status}, can_book=can_book,
        sale_message=sale_message,
    )


def test_train_list_shows_all_states_and_checks_exact_codes():
    page = make_page()
    page._api = SimpleNamespace()
    page._show_new_task_dialog()
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    trains = [
        make_train("G550"),
        make_train("G551", can_book=False, sale_message="13点45分起售"),
        make_train("G552", seat_status="无"),
    ]

    page._show_train_results(("2026-12-02", "BXP", "GZQ"), trains)

    assert page._train_selector._list.count() == 3
    assert "起售" in page._train_selector._list.item(1).text()
    assert "无票" in page._train_selector._list.item(2).text()
    page._train_selector._list.item(0).setCheckState(Qt.Checked)
    assert page._train_filter.text() == "G550"
    page._train_selector._list.item(1).setCheckState(Qt.Checked)
    assert page._train_filter.text() == "G550,G551"


def test_no_checked_train_cannot_save_as_all_trains(monkeypatch):
    page = make_page()
    page._api = SimpleNamespace()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    page._show_new_task_dialog()
    page._task_name_input.setText("只抢指定车次")
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    page._show_train_results(
        ("2026-12-02", "BXP", "GZQ"), [make_train("G550")]
    )

    page._save_current_config()

    assert page._tasks == {}
    assert any("勾选" in warning for warning in warnings)


def test_checked_trains_are_saved_as_exact_filter(monkeypatch):
    page = make_page()
    page._api = SimpleNamespace()
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    page._show_new_task_dialog()
    page._task_name_input.setText("选车次")
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    page._show_train_results(
        ("2026-12-02", "BXP", "GZQ"), [make_train("G550"), make_train("G551")]
    )
    page._train_selector._list.item(1).setCheckState(Qt.Checked)

    page._save_current_config()

    saved = page._tasks[page._current_editing_id]
    assert saved.train_filter == "G551"
    assert page._train_selector.selected_codes() == ["G551"]
    from core.booking.query_engine import QueryEngine
    matching = QueryEngine.filter(
        QueryEngine.__new__(QueryEngine),
        [make_train("G550"), make_train("G551")],
        train_filter=saved.train_filter, seat_types=["二等座"],
    )
    assert [train.train_code for train in matching] == ["G551"]


def test_results_for_old_date_are_ignored():
    page = make_page()
    page._api = SimpleNamespace()
    page._show_new_task_dialog()
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 3))
    page._date_end.setDate(QDate(2026, 12, 3))

    page._show_train_results(("2026-12-02", "BXP", "GZQ"), [make_train("G550")])

    assert page._train_selector._list.count() == 0
    assert not page._train_list_loaded


def test_lookup_result_is_ignored_after_switching_tasks_with_same_route():
    page = make_page()
    page._api = SimpleNamespace()
    page._show_new_task_dialog()
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    page._train_lookup_revision = page._train_form_revision

    page._show_new_task_dialog()
    page._show_train_results(("2026-12-02", "BXP", "GZQ"), [make_train("G550")])

    assert page._train_selector._list.count() == 0
    assert not page._train_list_loaded


def test_lookup_converts_manual_pattern_to_exact_checked_train_codes():
    page = make_page()
    page._api = SimpleNamespace()
    page._show_new_task_dialog()
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    page._train_filter.setText("G*")

    page._show_train_results(
        ("2026-12-02", "BXP", "GZQ"),
        [make_train("G550"), make_train("G551")],
    )

    assert page._train_filter.text() == "G550,G551"


def test_changing_date_after_selection_requires_new_lookup_before_save(monkeypatch):
    page = make_page()
    page._api = SimpleNamespace()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    page._show_new_task_dialog()
    page._task_name_input.setText("只抢指定车次")
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    page._show_train_results(("2026-12-02", "BXP", "GZQ"), [make_train("G550")])
    page._train_selector._list.item(0).setCheckState(Qt.Checked)

    page._date_start.setDate(QDate(2026, 12, 3))
    page._date_end.setDate(QDate(2026, 12, 3))
    page._save_current_config()

    assert page._tasks == {}
    assert any("重新查询" in warning for warning in warnings)


def test_lookup_button_uses_selected_day_and_route(monkeypatch):
    page = make_page()
    page._show_new_task_dialog()
    page._from_input.setCurrentText("北京西")
    page._to_input.setCurrentText("广州")
    page._date_start.setDate(QDate(2026, 12, 2))
    page._date_end.setDate(QDate(2026, 12, 2))
    session = SimpleNamespace(session=SimpleNamespace(close=lambda: None))
    page._api = SimpleNamespace(_sm=SimpleNamespace(fork=lambda: session))
    requests = []

    class FakeThread(QThread):
        results_ready = Signal(object, object)
        lookup_failed = Signal(str)

        def __init__(self, received_session, station, request, parent):
            super().__init__(parent)
            requests.append((received_session, request))

        def start(self):
            pass

    monkeypatch.setattr("gui.task_page.TrainLookupThread", FakeThread)

    page._query_trains()

    assert requests == [(session, ("2026-12-02", "BXP", "GZQ"))]


def test_backend_waits_full_interval_between_queries_on_different_dates(monkeypatch):
    config = TaskConfig(
        task_id="interval-test", task_name="test",
        from_station="北京", to_station="上海",
        date_start="2026-12-01", date_end="2026-12-02",
        query_interval=0.2,
    )
    engine = BookingEngine(config, StationParser())
    pauses = []
    calls = []

    class FakeQuery:
        def query(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                engine._stop_event.set()
            return []

        def filter(self, *args, **kwargs):
            return []

    def init_components():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    monkeypatch.setattr(engine, "_init_components", init_components)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_sleep", pauses.append)

    engine._run()

    assert len(calls) == 2
    assert pauses[0] == 0.2


def test_query_result_updates_selected_task_status():
    page = make_page()
    page._current_editing_id = "selected"

    page._monitor.query_result.emit(
        "selected", 2, 0, "查询到 15 趟列车，尚未起售：13点45分起售"
    )
    QApplication.processEvents()

    assert page._stats_label.text() == "查询次数: 2 | 命中: 0 | 下单: 0 | 重试: 0"
    assert "尚未起售" in page._query_result_label.text()


def test_query_result_does_not_replace_other_task_status():
    page = make_page()
    page._current_editing_id = "selected"

    page._monitor.query_result.emit("other", 8, 0, "未查询到列车")
    QApplication.processEvents()

    assert page._stats_label.text() == "查询次数: 0 | 命中: 0 | 下单: 0 | 重试: 0"
    assert page._query_result_label.text() == "尚无查询结果"


def test_failed_order_is_visible_on_task_page():
    page = make_page()
    page._current_editing_id = "selected"

    page._monitor.booking_status.emit("selected", False, "订单提交失败: 请勿重复提交")
    QApplication.processEvents()

    assert "请勿重复提交" in page._booking_label.text()


def test_task_page_enables_restart_after_automatic_stop():
    page = make_page()
    page._current_editing_id = "selected"
    page._start_btn.setEnabled(False)
    page._stop_btn.setEnabled(True)

    page._on_task_state_changed("selected", "STOPPED")

    assert page._start_btn.isEnabled()
    assert not page._stop_btn.isEnabled()


def test_stopped_task_can_start_again(monkeypatch):
    page = make_page()
    config = TaskConfig(
        task_id="selected", task_name="test", from_station="北京",
        to_station="上海", date_start="2026-12-02", date_end="2026-12-02",
        passengers=["甲"],
    )
    page._tasks["selected"] = config
    page._current_editing_id = "selected"
    calls = []
    monkeypatch.setattr(page._monitor, "get_task_state", lambda task_id: "STOPPED")
    monkeypatch.setattr(page._monitor, "remove_task", lambda task_id: calls.append("remove"))
    monkeypatch.setattr(page._monitor, "add_task", lambda config: calls.append("add") or True)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: calls.append("reminder"))

    page._start_current_task()

    assert calls == ["remove", "add", "reminder"]
    page.deleteLater()
    QApplication.instance().processEvents()


def test_uncertain_order_requires_confirmation_before_restart(monkeypatch):
    page = make_page()
    config = TaskConfig(
        task_id="selected", task_name="test", from_station="北京",
        to_station="上海", date_start="2026-12-02", date_end="2026-12-02",
        passengers=["甲"],
    )
    page._tasks["selected"] = config
    page._current_editing_id = "selected"
    calls = []
    monkeypatch.setattr(page._monitor, "get_task_state", lambda task_id: "STOPPED")
    monkeypatch.setattr(page._monitor, "get_all_task_states", lambda: {
        "selected": {"booking_message": "订单状态待核实：请在官网查看未完成订单"}
    })
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.No)
    monkeypatch.setattr(page._monitor, "remove_task", lambda task_id: calls.append("remove"))
    monkeypatch.setattr(page._monitor, "add_task", lambda task: calls.append("add") or True)

    page._start_current_task()

    assert calls == []


def test_persisted_order_guard_requires_confirmation_after_restart(monkeypatch, tmp_path):
    from core.booking.order_intent import OrderIntentStore

    page = make_page()
    config = TaskConfig(
        task_id="selected", task_name="test", from_station="北京",
        to_station="上海", date_start="2026-12-02", date_end="2026-12-02",
        passengers=["甲"],
    )
    page._tasks["selected"] = config
    page._current_editing_id = "selected"
    page._api = SimpleNamespace(_sm=SimpleNamespace(username="test-account"))
    guard = OrderIntentStore(tmp_path / "intent.json")
    assert guard.begin("G550", "2026-12-02", "二等座", 1)
    monkeypatch.setattr(OrderIntentStore, "for_username", lambda username: guard)
    monkeypatch.setattr(page._monitor, "get_all_task_states", lambda: {})
    monkeypatch.setattr(page._monitor, "get_task_state", lambda task_id: "STOPPED")
    monkeypatch.setattr(page._monitor, "remove_task", lambda task_id: None)
    starts = []
    monkeypatch.setattr(page._monitor, "add_task", lambda task: starts.append(task.task_id) or True)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.No)

    page._start_current_task()
    assert starts == [] and guard.pending()

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes)
    page._start_current_task()
    assert starts == ["selected"] and not guard.pending()
    page.deleteLater()
    QApplication.instance().processEvents()


def test_booking_engine_emits_failed_order_result():
    config = TaskConfig(task_id="selected", task_name="test")
    engine = BookingEngine(config, StationParser())
    engine._order_submitter = SimpleNamespace(submit=lambda **kwargs: OrderResult(
        success=False, error_message="12306 拒绝了订单"
    ))
    events = []
    engine.booking_result.connect(lambda *args: events.append(args))
    ticket = SimpleNamespace(train_code="G550")

    engine._do_booking(ticket, "二等座", "2026-12-02")

    assert events == [("selected", False, "12306 拒绝了订单")]


def test_uncertain_order_is_displayed_as_pending_verification():
    config = TaskConfig(task_id="selected", task_name="test")
    engine = BookingEngine(config, StationParser())
    engine._order_submitter = SimpleNamespace(submit=lambda **kwargs: OrderResult(
        success=False, uncertain=True, error_message="请在官网查看未完成订单"
    ))
    events = []
    engine.booking_result.connect(lambda *args: events.append(args))

    engine._do_booking(SimpleNamespace(train_code="G550"), "二等座", "2026-12-02")

    assert engine.last_booking_message.startswith("订单状态待核实：")
    assert events[0][2].startswith("订单状态待核实：")

    page = make_page()
    page._current_editing_id = "selected"
    page._on_booking_status(*events[0])
    assert page._booking_label.text().startswith("订单状态待核实：")


def test_uncertain_order_stops_before_another_attempt(monkeypatch):
    config = TaskConfig(
        task_id="selected", task_name="test", from_station="北京西",
        to_station="广州", date_start="2026-12-02", date_end="2026-12-02",
        seat_types=["二等座"], auto_book=True,
    )
    engine = BookingEngine(config, StationParser())
    ticket = TicketInfo(
        train_no="internal", train_code="G550",
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="07:22", arrive_time="11:18", duration="03:56",
        start_date="2026-12-02", secret_str="secret",
        seats={"二等座": "有"}, can_book=True,
    )
    queries = []

    class FakeQuery:
        def query(self, **kwargs):
            queries.append(kwargs)
            if len(queries) == 2:
                engine._stop_event.set()
            return [ticket]

        def filter(self, tickets, **kwargs):
            return tickets

        def find_best_ticket(self, *args, **kwargs):
            return ticket, "二等座"

    def init_components():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    monkeypatch.setattr(engine, "_init_components", init_components)
    monkeypatch.setattr(engine, "_do_login", lambda: True)
    monkeypatch.setattr(engine, "_do_booking", lambda *args: OrderResult(
        success=False, error_message="订单待核实", uncertain=True
    ))

    engine._run()

    assert len(queries) == 1
    assert engine.state.name == "STOPPED"


def test_booking_engine_reports_pre_sale_query_without_match(monkeypatch):
    config = TaskConfig(
        task_id="pre-sale", task_name="test",
        from_station="北京西", to_station="广州",
        date_start="2026-12-15", date_end="2026-12-15",
        query_interval=0.2,
    )
    engine = BookingEngine(config, StationParser())
    results = []
    engine.query_result.connect(lambda *args: results.append(args))
    train = TicketInfo(
        train_no="internal", train_code="G101",
        from_station="BXP", to_station="GZQ",
        from_station_name="北京西", to_station_name="广州",
        start_time="15:00", arrive_time="20:00",
        duration="05:00", start_date="2026-12-15",
        secret_str="", seats={"二等座": "*"},
        can_book=False, sale_message="13点45分起售",
    )

    class FakeQuery:
        def query(self, **kwargs):
            engine._stop_event.set()
            return [train]

        def filter(self, *args, **kwargs):
            return []

    def init_components():
        engine._session_mgr = SimpleNamespace(close=lambda: None)
        engine._rate_limiter = SimpleNamespace(acquire=lambda timeout: True)
        engine._query_engine = FakeQuery()

    monkeypatch.setattr(engine, "_init_components", init_components)
    monkeypatch.setattr(engine, "_do_login", lambda: True)

    engine._run()

    assert results == [("pre-sale", 1, 0, "查询到 1 趟列车，尚未起售：13点45分起售")]
    assert engine.match_count == 0
