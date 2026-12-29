"""Read-only search shows every returned train, including presale rows."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from gui.query_page import QueryPage
from utils.ticket_parser import TicketInfo, TicketParser


def _train(index: int, presale: bool) -> TicketInfo:
    return TicketInfo(
        train_no=str(index), train_code=f"G{100 + index}",
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="14:08", arrive_time="17:10", duration="03:02",
        start_date="2026-12-15", secret_str="",
        seats={"二等座": "" if presale else "有"},
        can_book=not presale,
        sale_message="14点45分起售" if presale else "预订",
    )


def test_search_shows_all_fifteen_and_official_sale_time(monkeypatch):
    QApplication.instance() or QApplication([])
    station = SimpleNamespace(
        name_to_code={"上海虹桥": "AOH", "南京南": "NKH"},
        get_code=lambda name: {"上海虹桥": "AOH", "南京南": "NKH"}.get(name),
    )
    page = QueryPage(station)
    page.set_api(SimpleNamespace(
        _sm=SimpleNamespace(is_logged_in=True),
        query_tickets=lambda *args: {"status": True},
    ))
    page._from_input.setCurrentText("上海虹桥")
    page._to_input.setCurrentText("南京南")
    monkeypatch.setattr(page._seat_selector, "get_selected", lambda: ["二等座"])
    trains = [_train(index, index >= 11) for index in range(15)]
    monkeypatch.setattr(TicketParser, "parse", lambda *args, **kwargs: trains)

    page._do_query()

    model = page._table.model()
    assert model.rowCount() == 15
    assert model.data(model.index(11, 2), Qt.DisplayRole) == "14点45分起售"
    assert model.data(model.index(0, 2), Qt.DisplayRole) == "可订"
    assert "15 趟" in page._result_count.text()
    page.deleteLater()
