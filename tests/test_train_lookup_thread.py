"""Background train lookup returns every train for a selected day."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui.train_lookup_thread import TrainLookupThread
from utils.station_parser import StationParser


def test_background_lookup_keeps_pre_sale_trains(monkeypatch):
    app = QApplication.instance() or QApplication([])
    station = StationParser()
    station.load()
    closed = []
    session = SimpleNamespace(session=SimpleNamespace(close=lambda: closed.append(True)))
    requests = []
    fields = [""] * 40
    fields[3] = "G550"
    fields[11] = "IS_TIME_NOT_BUY"
    fields[1] = "13点45分起售"
    fields[6] = "AOH"
    fields[7] = "NKH"

    class FakeAPI:
        def __init__(self, session):
            pass

        def query_tickets(self, date, from_code, to_code):
            requests.append((date, from_code, to_code))
            return {"status": True, "data": {"result": ["|".join(fields)]}}

    monkeypatch.setattr("gui.train_lookup_thread.APIClient", FakeAPI)
    worker = TrainLookupThread(session, station, ("2026-12-02", "BXP", "GZQ"))
    results = []
    worker.results_ready.connect(lambda request, trains: results.append((request, trains)))

    worker.start()
    assert worker.wait(1000)
    app.processEvents()

    assert requests == [("2026-12-02", "BXP", "GZQ")]
    assert len(results[0][1]) == 1
    assert results[0][1][0].sale_message == "13点45分起售"
    assert closed == [True]
