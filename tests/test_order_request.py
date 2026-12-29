"""Order request contract checks without placing a live order."""

from types import SimpleNamespace

import pytest

from core.api_client import APIClient, BusinessError, SessionExpiredError
from core.booking.order_submitter import OrderSubmitter
from utils.ticket_parser import TicketInfo


def make_ticket():
    return TicketInfo(
        train_no="internal", train_code="G550",
        from_station="AOH", to_station="NKH",
        from_station_name="上海虹桥", to_station_name="南京南",
        start_time="07:22", arrive_time="11:18", duration="03:56",
        start_date="2026-12-02", secret_str="abc%2Bdef%2Fghi",
        seats={"二等座": "有"}, can_book=True,
    )


def test_first_order_request_decodes_secret_and_sends_route():
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": True, "messages": []}

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda url, data, headers, timeout: (
            calls.append((url, data, headers)) or Response()
        )),
        get_headers=lambda referer=None, extra=None: {"Referer": referer, **(extra or {})},
        update_referer=lambda url: None,
    )
    api = APIClient(manager)

    api.submit_order_request(
        secret_str="abc%2Bdef%2Fghi", train_date="2026-12-02",
        back_train_date="2026-12-01", query_from_station="北京西",
        query_to_station="广州",
    )

    _, form, headers = calls[0]
    assert form["secretStr"] == "abc+def/ghi"
    assert form["back_train_date"] == "2026-12-01"
    assert form["query_from_station_name"] == "北京西"
    assert form["query_to_station_name"] == "广州"
    assert headers["Referer"] == "https://kyfw.12306.cn/otn/leftTicket/init"


def test_first_order_request_surfaces_12306_message():
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": False, "messages": ["请勿重复提交订单"], "httpstatus": 200}

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda *args, **kwargs: Response()),
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )

    with pytest.raises(BusinessError, match="请勿重复提交订单"):
        APIClient(manager).submit_order_request("secret", "2026-12-02")


@pytest.mark.parametrize("operation", ["submit", "unfinished_orders"])
def test_order_endpoint_redirect_to_passport_requires_relogin(operation):
    class Response:
        url = "https://kyfw.12306.cn/otn/passport"
        status_code = 200
        headers = {"Content-Type": "text/html"}
        text = "<html>login page</html>"

        def raise_for_status(self):
            pass

        def json(self):
            raise ValueError("not JSON")

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda *args, **kwargs: Response()),
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )
    api = APIClient(manager)

    with pytest.raises(SessionExpiredError, match="重新登录"):
        if operation == "submit":
            api.submit_order_request("secret", "2026-12-02")
        else:
            api.get_order_list()


def test_submitter_stops_retry_when_order_request_redirects_to_login():
    class FakeAPI:
        def submit_order_request(self, **kwargs):
            raise SessionExpiredError("12306 登录已失效，请重新登录")

        def get_order_list(self):
            raise AssertionError("expired session must not query another order endpoint")

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert not result.success
    assert result.stop_retry
    assert not result.uncertain
    assert "重新登录" in result.error_message


def test_submitter_passes_query_route_and_back_date_to_first_step(monkeypatch):
    calls = []

    class FakeAPI:
        def submit_order_request(self, **kwargs):
            calls.append(kwargs)
            raise BusinessError("服务器拒绝")

    monkeypatch.setattr("core.booking.order_submitter.date", SimpleNamespace(
        today=lambda: SimpleNamespace(isoformat=lambda: "2026-12-01")
    ), raising=False)

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02",
        query_from_station="北京西", query_to_station="广州",
    )

    assert result.success is False
    assert calls[0]["back_train_date"] == "2026-12-01"
    assert calls[0]["query_from_station"] == "北京西"
    assert calls[0]["query_to_station"] == "广州"


def test_init_order_context_reads_required_tokens():
    html = """
    var globalRepeatSubmitToken = 'token123';
    var ticketInfoForPassengerForm = {
        'key_check_isChange':'key123',
        'leftTicketStr':'left%2Bticket',
        'train_location':'P7'
    };
    """

    class Response:
        text = html

        def raise_for_status(self):
            pass

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda *args, **kwargs: Response()),
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )

    assert APIClient(manager).init_order_context() == {
        "repeat_submit_token": "token123",
        "key_check_isChange": "key123",
        "left_ticket_str": "left%2Bticket",
        "train_location_code": "P7",
    }


def test_incomplete_order_page_identifies_missing_fields_without_response_body():
    class Response:
        text = "<html>login page</html>"

        def raise_for_status(self):
            pass

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda *args, **kwargs: Response()),
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )

    with pytest.raises(BusinessError, match="缺少") as error:
        APIClient(manager).init_order_context()
    assert "repeat_submit_token" in str(error.value)
    assert "login page" not in str(error.value)


def test_order_submitter_marks_incomplete_order_page_as_stop_retry():
    class FakeAPI:
        def submit_order_request(self, **kwargs):
            return {"status": True}

        def init_order_context(self):
            raise BusinessError("订单页面缺少提交信息")

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02",
    )

    assert not result.success
    assert result.stop_retry
    assert "订单页面缺少提交信息" in result.error_message


def test_passenger_ticket_string_includes_encrypted_identity():
    passenger = {
        "passenger_name": "甲", "passenger_type": "1",
        "passenger_id_type_code": "1",
        "passenger_id_no": "TEST_ID",
        "mobile_no": "TEST_MOBILE",
        "allEncStr": "encrypted-identity",
    }

    value = OrderSubmitter(None)._build_passenger_ticket_str(passenger, "3")

    assert value == "3,0,1,甲,1,TEST_ID,TEST_MOBILE,N,encrypted-identity"


def test_missing_encrypted_identity_stops_before_order_check():
    called = []

    class FakeAPI:
        def submit_order_request(self, **kwargs):
            pass

        def init_order_context(self):
            return {"repeat_submit_token": "token"}

        def get_passenger_list(self, token):
            return [{"passenger_name": "甲", "passenger_id_no": "TEST_ID"}]

        def check_order_info(self, **kwargs):
            called.append("check")

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02",
    )

    assert not result.success
    assert result.stop_retry
    assert called == []


def test_missing_one_of_two_requested_passengers_stops_before_order_check():
    class FakeAPI:
        def submit_order_request(self, **kwargs):
            return {"status": True}

        def init_order_context(self):
            return {"repeat_submit_token": "token"}

        def get_passenger_list(self, token):
            return [{"passenger_name": "甲", "allEncStr": "encrypted"}]

        def check_order_info(self, **kwargs):
            raise AssertionError("must not submit a partial passenger list")

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲", "乙"], "二等座", "2026-12-02",
    )

    assert not result.success
    assert result.stop_retry
    assert "乙" in result.error_message


def test_queue_confirmation_decodes_left_ticket_and_uses_order_token():
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": True, "data": {"submitStatus": True}}

    manager = SimpleNamespace(
        session=SimpleNamespace(post=lambda url, data, headers, timeout: (
            calls.append(data) or Response()
        )),
        get_headers=lambda referer=None, extra=None: extra or {},
        update_referer=lambda url: None,
    )

    APIClient(manager).confirm_single_for_queue(
        "passenger", "old", left_ticket_str="left%2Bticket",
        repeat_submit_token="token123",
    )

    assert calls[0]["leftTicketStr"] == "left+ticket"
    assert calls[0]["REPEAT_SUBMIT_TOKEN"] == "token123"


def test_submitter_uses_order_page_tokens_through_queue(monkeypatch):
    calls = []

    class FakeAPI:
        def submit_order_request(self, **kwargs):
            calls.append(("submit", kwargs))

        def init_order_context(self):
            calls.append(("init", {}))
            return {
                "repeat_submit_token": "token123",
                "key_check_isChange": "key123",
                "left_ticket_str": "left123",
                "train_location_code": "P7",
            }

        def get_passenger_list(self, repeat_submit_token=""):
            calls.append(("passengers", {"token": repeat_submit_token}))
            return [{
                "passenger_name": "甲", "passenger_id_type_code": "1",
                "passenger_id_no": "test-id", "passenger_type": "1",
                "allEncStr": "encrypted-identity",
            }]

        def check_order_info(self, **kwargs):
            calls.append(("check", kwargs))
            return {"submitStatus": True}

        def confirm_single_for_queue(self, **kwargs):
            calls.append(("confirm", kwargs))
            return {"status": True, "data": {"submitStatus": True}}

        def query_order_wait_time(self, token):
            calls.append(("wait", {"token": token}))
            return {"data": {"waitTime": -1, "orderId": "E123", "waitCount": 0}}

        def confirm_order_result(self, order_id, repeat_submit_token):
            calls.append(("verify", {
                "order_id": order_id, "token": repeat_submit_token,
            }))
            return True


    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02",
    )

    assert result.success is True
    assert calls[1][0] == "init"
    assert calls[2] == ("passengers", {"token": "token123"})
    assert calls[3][1]["repeat_submit_token"] == "token123"
    assert calls[4][1]["key_check_isChange"] == "key123"
    assert calls[4][1]["left_ticket_str"] == "left123"
    assert calls[4][1]["train_location_code"] == "P7"
    assert calls[4][1]["repeat_submit_token"] == "token123"
    assert calls[5] == ("wait", {"token": "token123"})
    assert calls[6] == ("verify", {"order_id": "E123", "token": "token123"})


def test_unconfirmed_queue_order_requires_manual_check(monkeypatch):
    class FakeAPI:
        def submit_order_request(self, **kwargs):
            pass

        def init_order_context(self):
            return {
                "repeat_submit_token": "token",
                "key_check_isChange": "key",
                "left_ticket_str": "left",
                "train_location_code": "P7",
            }

        def get_passenger_list(self, token):
            return [{
                "passenger_name": "甲", "passenger_id_no": "test-id",
                "allEncStr": "encrypted-identity",
            }]

        def check_order_info(self, **kwargs):
            return {"submitStatus": True}

        def confirm_single_for_queue(self, **kwargs):
            return {"status": True, "data": {"submitStatus": True}}

        def query_order_wait_time(self, token):
            return {"data": {"waitTime": -1, "orderId": "E123", "waitCount": 0}}

        def confirm_order_result(self, order_id, token):
            raise BusinessError("最终确认失败")

    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)

    result = OrderSubmitter(FakeAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert result.success is False
    assert result.uncertain is True
    assert "官网查看未完成订单" in result.error_message


class FakeQueueAPI:
    def __init__(self, confirmation, wait_result=None):
        self.confirmation = confirmation
        self.wait_result = wait_result
        self.wait_calls = 0
        self.submit_calls = 0
        self.verified_orders = []

    def submit_order_request(self, **kwargs):
        self.submit_calls += 1
        return {"status": True}

    def init_order_context(self):
        return {
            "repeat_submit_token": "token", "key_check_isChange": "key",
            "left_ticket_str": "left", "train_location_code": "P7",
        }

    def get_passenger_list(self, token):
        return [{
            "passenger_name": "甲", "passenger_id_no": "TEST_ID",
            "allEncStr": "encrypted-identity",
        }]

    def check_order_info(self, **kwargs):
        return {"submitStatus": True}

    def confirm_single_for_queue(self, **kwargs):
        if isinstance(self.confirmation, Exception):
            raise self.confirmation
        return self.confirmation

    def query_order_wait_time(self, token):
        self.wait_calls += 1
        return self.wait_result

    def confirm_order_result(self, order_id, token):
        self.verified_orders.append((order_id, token))
        return True


def test_malformed_queue_confirmation_recovers_existing_order_without_resubmitting(monkeypatch):
    api = FakeQueueAPI(
        {"status": True, "data": None},
        {"status": True, "data": {"waitTime": 0, "orderId": "E123", "waitCount": 0}},
    )
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)

    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")

    assert result.success
    assert result.order_id == "E123"
    assert api.submit_calls == 1
    assert api.wait_calls == 1
    assert api.verified_orders == [("E123", "token")]


def test_unreadable_queue_state_stops_after_bounded_checks_without_resubmitting(monkeypatch):
    api = FakeQueueAPI({"status": True, "data": None}, None)
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)

    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")

    assert not result.success
    assert result.uncertain
    assert api.submit_calls == 1
    assert api.wait_calls == 3


@pytest.mark.parametrize("confirmation", [
    {"status": False, "data": "订单状态未知"},
    RuntimeError("确认请求超时"),
])
def test_unexpected_queue_confirmation_needs_manual_order_check(confirmation, monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI(
        confirmation,
        {"status": True, "data": {"waitTime": -100, "orderId": None, "waitCount": 0}},
    )

    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")

    assert not result.success
    assert result.uncertain
    assert api.wait_calls == 3


@pytest.mark.parametrize("confirmation, detail", [
    ({"status": False, "data": "当前订单无法提交"}, "当前订单无法提交"),
    ({"status": False, "data": None, "messages": ["请重新登录"]}, "请重新登录"),
])
def test_queue_confirmation_shows_available_server_reason(confirmation, detail, monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI(
        confirmation,
        {"status": True, "data": {"waitTime": -100, "orderId": None, "waitCount": 0}},
    )

    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")

    assert not result.success
    assert result.uncertain
    assert detail in result.error_message
    assert api.wait_calls == 3


def test_minus_100_wait_time_does_not_claim_session_expired(monkeypatch):
    api = FakeQueueAPI(
        {"status": True, "data": {"submitStatus": True}},
        {"status": True, "data": {"waitTime": -100, "orderId": None, "waitCount": 0}},
    )
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)

    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")

    assert not result.success
    assert result.uncertain
    assert "会话过期" not in result.error_message


def test_unreadable_initial_order_response_stops_for_manual_order_check():
    class UnreadableResponseAPI:
        def submit_order_request(self, **kwargs):
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

        def init_order_context(self):
            raise AssertionError("should not continue after an unknown order response")

    result = OrderSubmitter(UnreadableResponseAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert not result.success
    assert result.uncertain
    assert "未完成订单" in result.error_message


def test_unreadable_initial_response_stays_uncertain_after_one_empty_order_check():
    calls = []

    class CheckedEmptyAPI:
        def submit_order_request(self, **kwargs):
            calls.append("submit")
            raise ValueError("non-JSON response")

        def get_order_list(self):
            calls.append("orders")
            return {"status": True, "data": {"orderDBList": []}}

    result = OrderSubmitter(CheckedEmptyAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert calls == ["submit", "orders"]
    assert not result.success
    assert result.uncertain
    assert not result.stop_retry


def test_unreadable_initial_response_stops_when_order_is_pending():
    class PendingOrderAPI:
        def submit_order_request(self, **kwargs):
            raise ValueError("non-JSON response")

        def get_order_list(self):
            return {"status": True, "data": {"orderDBList": [{"sequence_no": "E123"}]}}

    result = OrderSubmitter(PendingOrderAPI()).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert result.uncertain
    assert "未完成订单" in result.error_message


@pytest.mark.parametrize("code, rejection, pending, retry, polls", [
    (-4, True, {"orderDBList": []}, True, 2),
    (-4, False, {"orderDBList": []}, False, 3),
    (-4, True, {"orderDBList": [{}]}, False, 1),
    (-4, True, {"orderDBList": [], "orderCacheDTO": {"id": 1}}, False, 1),
    (-100, False, {"orderDBList": []}, False, 3),
    (-4, True, {}, False, 3),
])
def test_queue_reconciliation(monkeypatch, code, rejection, pending, retry, polls):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    confirmation = {"status": True, "data": {"submitStatus": False, "errMsg": "余票不足"}} if rejection else {"status": True, "data": None}
    api = FakeQueueAPI(confirmation, {"status": True, "data": {"waitTime": code, "orderId": "", "waitCount": 0}})
    checks = []
    api.get_order_list = lambda: checks.append(1) or {"status": True, "data": pending}
    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02")
    assert checks and api.wait_calls == polls and api.submit_calls == 1
    assert not result.success and result.uncertain == (not retry)


def test_late_queue_id(monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": True, "data": {"submitStatus": True}})
    api.get_order_list = lambda: {"status": True, "data": {"orderDBList": []}}
    states = iter([{"waitTime": -100}, {"waitTime": 0, "orderId": "E123"}])
    api.query_order_wait_time = lambda token: {"status": True, "data": next(states)}
    assert OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02").success
    assert api.submit_calls == 1


def test_mixed_queue_signals_never_release_guard(monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": True, "data": {"submitStatus": False, "errMsg": "扣票失败"}})
    api.get_order_list = lambda: {"status": True, "data": {"orderDBList": []}}
    codes = iter([-100, -4, -4])
    api.query_order_wait_time = lambda token: {"status": True, "data": {"waitTime": next(codes), "waitCount": 0}}
    assert OrderSubmitter(api).submit(make_ticket(), ["甲"], "二等座", "2026-12-02").uncertain


@pytest.mark.parametrize("status, pending, retry, polls", [
    (False, [{}, {"orderDBList": [], "orderDBListTotal": "0"}, {"orderDBList": []}], True, 3),
    (False, [{}, {}, {}], False, 3),
    (True, [{"orderDBList": []}] * 3, False, 3),
    (False, [{"orderDBList": [], "orderCacheDTO": {"queue": True}}], False, 1),
    (False, [{"orderDBList": [], "orderDBListTotal": 1}], False, 1),
    (False, [{"orderDBList": [], "orderCacheList": [{}]}], False, 1),
])
def test_inventory_failure_rechecks_before_retry(monkeypatch, status, pending, retry, polls):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": status, "data": "扣票失败"},
                       {"status": True, "data": {"waitTime": -4, "orderId": "", "waitCount": 0}})
    answers = iter(pending)
    api.get_order_list = lambda: {"status": True, "data": next(answers)}
    submitter = OrderSubmitter(api)
    result = submitter.submit(make_ticket(), ["甲"], "硬卧", "2027-01-01")
    assert api.wait_calls == polls
    assert not result.success and result.uncertain == (not retry)
    assert api.submit_calls == submitter.submit_count == 1


def test_unknown_pending_then_late_id(monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": False, "data": "扣票失败"})
    api.get_order_list = lambda: {"status": True, "data": None}
    answers = iter([{"waitTime": -4, "waitCount": 0}, {"orderId": "E321"}])
    api.query_order_wait_time = lambda token: {"status": True, "data": next(answers)}
    result = OrderSubmitter(api).submit(make_ticket(), ["甲"], "硬卧", "2027-01-01")
    assert result.success and result.order_id == "E321" and api.submit_calls == 1


def test_attempts_count_same_train_seat_date_only(monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": False, "data": "扣票失败"},
                       {"status": True, "data": {"waitTime": -4, "waitCount": 0}})
    api.get_order_list = lambda: {"status": True, "data": {"orderDBList": []}}
    submitter = OrderSubmitter(api)
    for seat in ["二等座", "硬卧", "硬卧"]:
        result = submitter.submit(make_ticket(), ["甲"], seat, "2027-01-01")
        assert not result.uncertain and not result.success
    assert submitter.submit_count == 3 and submitter.retry_count == 1


def test_conflicting_order_id_blocks_retries(monkeypatch):
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI({"status": False, "data": "扣票失败", "orderId": "E123"},
                       {"status": True, "data": {"waitTime": -4, "waitCount": 0}})
    api.get_order_list = lambda: {"status": True, "data": {"orderDBList": []}}
    assert OrderSubmitter(api).submit(make_ticket(), ["甲"], "硬卧", "2027-01-01").uncertain
