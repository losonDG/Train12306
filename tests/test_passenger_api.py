"""Passenger API failures must be distinguishable from an empty contact list."""

from types import SimpleNamespace

import pytest

from core.api_client import APIClient, APIError


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def client_for(payload):
    session = SimpleNamespace(post=lambda *args, **kwargs: FakeResponse(payload))
    manager = SimpleNamespace(
        session=session,
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )
    return APIClient(manager)


def test_failed_passenger_request_reports_error():
    with pytest.raises(APIError, match="乘客"):
        client_for({"status": False, "messages": ["乘客信息不可用"]}).get_passenger_list()


def test_missing_passenger_array_is_empty_list():
    assert client_for({"status": True, "data": {"normal_passengers": None}}).get_passenger_list() == []
