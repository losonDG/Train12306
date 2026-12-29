"""A lost response remains guarded after the process restarts."""

from core.booking.order_intent import OrderIntentStore
from core.booking.order_submitter import OrderSubmitter
from tests.test_order_request import FakeQueueAPI, make_ticket


def test_unresolved_order_blocks_another_submission_after_restart(tmp_path):
    calls = []
    path = tmp_path / "order-intent.json"

    class UnreadableAPI:
        def submit_order_request(self, **kwargs):
            calls.append("submit")
            raise ValueError("response was lost")

        def get_order_list(self):
            return {"status": True, "data": {"orderDBList": []}}

    first = OrderSubmitter(UnreadableAPI(), OrderIntentStore(path)).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )
    second = OrderSubmitter(UnreadableAPI(), OrderIntentStore(path)).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert first.uncertain and second.uncertain
    assert calls == ["submit"]
    assert OrderIntentStore(path).pending()
    assert "甲" not in path.read_text(encoding="utf-8")


def test_definite_rejection_releases_submission_guard(tmp_path):
    from core.api_client import BusinessError

    path = tmp_path / "order-intent.json"

    class RejectedAPI:
        def submit_order_request(self, **kwargs):
            raise BusinessError("余票不足")

    result = OrderSubmitter(RejectedAPI(), OrderIntentStore(path)).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02"
    )

    assert not result.success and not result.uncertain
    assert not OrderIntentStore(path).pending()


def test_confirmed_order_is_reported_even_if_local_guard_update_fails(tmp_path, monkeypatch):
    guard = OrderIntentStore(tmp_path / "intent.json")
    monkeypatch.setattr(guard, "mark_confirmed", lambda order_id: (_ for _ in ()).throw(
        OSError("disk temporarily unavailable")
    ))
    monkeypatch.setattr("core.booking.order_submitter.time.sleep", lambda _: None)
    api = FakeQueueAPI(
        {"status": True, "data": {"submitStatus": True}},
        {"status": True, "data": {"waitTime": -1, "orderId": "E123", "waitCount": 0}},
    )

    result = OrderSubmitter(api, guard).submit(
        make_ticket(), ["甲"], "二等座", "2026-12-02",
    )

    assert result.success and result.order_id == "E123"
    assert guard.pending()
