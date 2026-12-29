"""Background read-only ticket lookup for the task train selector."""

from PySide6.QtCore import QThread, Signal

from core.api_client import APIClient
from core.session_manager import SessionManager
from utils.station_parser import StationParser
from utils.ticket_parser import TicketParser


class TrainLookupThread(QThread):
    results_ready = Signal(object, object)  # request tuple, all parsed trains
    lookup_failed = Signal(str)

    def __init__(
        self, session: SessionManager, station: StationParser,
        request: tuple[str, str, str], parent=None,
    ):
        super().__init__(parent)
        self._session = session
        self._station = station
        self._request = request

    def run(self):
        date, from_code, to_code = self._request
        try:
            data = APIClient(self._session).query_tickets(date, from_code, to_code)
            if not data.get("status", False):
                messages = data.get("messages") or []
                message = messages[0] if isinstance(messages, list) and messages else "12306 查询失败"
                raise ValueError(message)
            trains = TicketParser.parse(data, station_parser=self._station)
            self.results_ready.emit(self._request, trains)
        except Exception as exc:
            self.lookup_failed.emit(str(exc))
        finally:
            self._session.session.close()
