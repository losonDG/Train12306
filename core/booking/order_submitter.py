"""Order submission — executes the 4-step 12306 order pipeline.

Step 1: POST submitOrderRequest (with secretStr)
Step 2: GET passenger list, filter matching names
Step 3: POST checkOrderInfo, extract tokens
Step 4: POST confirmSingleForQueue
Step 5: Poll queryOrderWaitTime until resolved
"""

import time
from datetime import date
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

from core.api_client import APIClient, BusinessError, SessionExpiredError
from core.booking.order_intent import OrderIntentStore
from utils.ticket_parser import TicketInfo


@dataclass
class OrderResult:
    """Result of an order submission attempt."""
    success: bool
    order_id: str = ""
    train_number: str = ""
    seat_type: str = ""
    queue_position: int = 0
    wait_time: int = 0
    error_message: str = ""
    uncertain: bool = False  # Submission outcome cannot be verified; check official orders.
    stop_retry: bool = False  # Order page was unusable; avoid repeated submissions.
    passengers: list[str] = field(default_factory=list)


class OrderSubmitter:
    """Executes the 12306 order submission pipeline.

    Stateless — receives all data as parameters.
    """

    # Seat type code mapping
    SEAT_CODES = {
        "商务座": "9",
        "特等座": "P",
        "一等座": "M",
        "二等座": "O",
        "高级软卧": "6",
        "软卧": "4",
        "一等卧": "I",
        "二等卧": "J",
        "动卧": "F",
        "硬卧": "3",
        "软座": "2",
        "硬座": "1",
        "无座": "1",
    }

    def __init__(self, api_client: APIClient, intent_store: OrderIntentStore | None = None):
        self._api = api_client
        self._intent_store = intent_store
        self.submit_count = 0
        self.retry_count = 0
        self._attempted = set()

    @staticmethod
    def _queue_error_reason(response: object) -> str:
        """Extract a short server reason without logging the full order response."""
        if not isinstance(response, dict):
            return ""
        data = response.get("data")
        messages = response.get("messages")
        if isinstance(messages, list):
            messages = next((item for item in messages if isinstance(item, str) and item.strip()), "")
        candidates = (
            response.get("message"), messages,
            data if isinstance(data, str) else None,
            data.get("errMsg") if isinstance(data, dict) else None,
        )
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                return " ".join(candidate.split())[:160]
        return ""

    def _pending_state(self) -> str:
        try:
            response = self._api.get_order_list()
            data = response.get("data") if isinstance(response, dict) else None
            ok = isinstance(response, dict) and response.get("status") is True
            fields = data if isinstance(data, dict) else {}
            orders = fields.get("orderDBList")
            total = fields.get("orderDBListTotal", 0)
            cached = any(fields.get(k) for k in ("orderCacheDTO", "orderCacheList", "orderCacheDTOList"))
            logger.info(
                f"未完成订单核对：成功={ok}，数据类型={type(data).__name__}，"
                f"订单列表类型={type(orders).__name__}，缓存记录={cached}，"
                f"总数类型={type(total).__name__}"
            )
            if ok:
                if cached or orders or (str(total).isdigit() and int(total) > 0):
                    return "存在未完成订单或排队记录"
                if (orders == [] and str(total) == "0" and not response.get("messages")
                        and not response.get("orderId") and not response.get("orderCacheDTO")
                        and not fields.get("errMsg") and not fields.get("orderId")):
                    return "暂未查到未完成订单"
        except Exception as exc:
            logger.warning(f"未完成订单核对异常：{type(exc).__name__}")
        return "无法核实未完成订单"

    def submit(
        self,
        ticket: TicketInfo,
        passengers: list[str],
        seat_type: str,
        train_date: str,
        query_from_station: str = "",
        query_to_station: str = "",
    ) -> OrderResult:
        if self._intent_store is not None:
            try:
                started = self._intent_store.begin(
                    ticket.train_code, train_date, seat_type, len(passengers)
                )
            except OSError as exc:
                return OrderResult(
                    success=False, train_number=ticket.train_code,
                    error_message=f"无法保存订单核对状态：{exc}", uncertain=True,
                )
            if not started:
                return OrderResult(
                    success=False, train_number=ticket.train_code,
                    error_message="已有待核实或待支付订单，请先在 12306 核对", uncertain=True,
                )
        try:
            result = self._submit_once(
                ticket, passengers, seat_type, train_date,
                query_from_station, query_to_station,
            )
        except BaseException:
            # A crash or interruption after the first request is ambiguous.
            raise
        if self._intent_store is not None:
            try:
                if result.success:
                    self._intent_store.mark_confirmed(result.order_id)
                elif not result.uncertain:
                    self._intent_store.clear()
            except Exception as exc:
                logger.warning(
                    "Order intent update failed after server result: "
                    f"{type(exc).__name__}; guard remains for reconciliation"
                )
        return result

    def _submit_once(
        self, ticket: TicketInfo, passengers: list[str], seat_type: str,
        train_date: str, query_from_station: str = "",
        query_to_station: str = "",
    ) -> OrderResult:
        """Execute the full order submission pipeline.

        Args:
            ticket: The ticket to book.
            passengers: List of passenger names to book for.
            seat_type: Desired seat type (Chinese name, e.g. '二等座').
            train_date: YYYY-MM-DD travel date.

        Returns:
            OrderResult with success status and details.
        """
        logger.info(f"Starting order submission: {ticket.train_code} "
                     f"{seat_type} for {len(passengers)} passengers")

        # Step 1: Submit order request
        try:
            key = (train_date, ticket.train_code, seat_type)
            self.submit_count += 1
            self.retry_count += int(key in self._attempted)
            self._attempted.add(key)
            self._api.submit_order_request(
                secret_str=ticket.secret_str,
                train_date=train_date,
                back_train_date=date.today().isoformat(),
                query_from_station=query_from_station or ticket.from_station_name,
                query_to_station=query_to_station or ticket.to_station_name,
            )
            logger.info("Step 1: Order request submitted ✓")
        except BusinessError as e:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"订单提交失败: {e}",
            )
        except SessionExpiredError as e:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=str(e),
                stop_retry=True,
            )
        except Exception as exc:
            logger.warning(f"Initial order response could not be verified: {type(exc).__name__}")
            # The first request never reached queue confirmation. Check the
            # official unfinished-order list before allowing another attempt.
            self._pending_state()
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message="订单请求结果无法确认，请在 12306 官网查看未完成订单并重新登录",
                uncertain=True,
            )

        context_started = time.monotonic()
        # Step 2: Enter the order page and read its one-time submission context.
        try:
            context = self._api.init_order_context()
            logger.info(f"订单初始化耗时 {(time.monotonic() - context_started)*1000:.1f} ms")
        except Exception as e:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"获取订单页面失败: {e}",
                stop_retry=True,
            )

        # Step 3: Get passenger list
        try:
            passenger_started = time.monotonic()
            passenger_list = self._api.get_passenger_list(
                context["repeat_submit_token"]
            )
            logger.info(f"获取乘客耗时 {(time.monotonic() - passenger_started)*1000:.1f} ms, Retrieved {len(passenger_list)} saved passengers ✓")
        except Exception as e:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"获取乘客列表失败: {e}",
            )

        # Filter selected passengers
        selected = [p for p in passenger_list if p.get("passenger_name") in passengers]
        missing = [name for name in passengers if name not in {
            p.get("passenger_name") for p in selected
        }]
        if missing:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"乘客列表不完整，缺少：{', '.join(missing)}。请刷新乘客后重试",
                stop_retry=True,
            )
        if not selected:
            available = [p.get("passenger_name") for p in passenger_list]
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"未找到匹配的乘客。可用: {', '.join(available[:10])}",
            )
        if any(not passenger.get("allEncStr") for passenger in selected):
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message="乘客加密信息缺失，请重新登录 12306 后重试",
                stop_retry=True,
            )
        logger.info(f"Matched {len(selected)} passenger(s)")

        # Build passenger ticket strings
        seat_code = self.SEAT_CODES.get(seat_type, "O")
        passenger_ticket_parts = []
        old_passenger_parts = []

        for p in selected:
            pt_str = self._build_passenger_ticket_str(p, seat_code)
            op_str = self._build_old_passenger_str(p)
            passenger_ticket_parts.append(pt_str)
            old_passenger_parts.append(op_str)

        passenger_ticket_str = "_".join(passenger_ticket_parts)
        old_passenger_str = "_".join(old_passenger_parts) + "_"

        # Step 3: Check order info
        try:
            check_data = self._api.check_order_info(
                passenger_ticket_str=passenger_ticket_str,
                old_passenger_str=old_passenger_str,
                passenger_name=selected[0].get("passenger_name", ""),
                passenger_id_no=selected[0].get("passenger_id_no", ""),
                repeat_submit_token=context["repeat_submit_token"],
            )
            logger.info("Step 3: Order info checked ✓")
        except BusinessError as e:
            return OrderResult(
                success=False,
                train_number=ticket.train_code,
                seat_type=seat_type,
                error_message=f"订单校验失败: {e}",
            )

        # Step 4: Confirm and join queue
        queue_issue = ""
        rejected = False
        try:
            confirm_result = self._api.confirm_single_for_queue(
                passenger_ticket_str=passenger_ticket_str,
                old_passenger_str=old_passenger_str,
                key_check_isChange=context["key_check_isChange"],
                left_ticket_str=context["left_ticket_str"],
                train_location_code=context["train_location_code"],
                seat_type=seat_code,
                repeat_submit_token=context["repeat_submit_token"],
            )
        except Exception as e:
            queue_issue = f"队列确认结果未知：{e}"
        else:
            confirm_data = confirm_result.get("data") if isinstance(confirm_result, dict) else None
            reason = self._queue_error_reason(confirm_result)
            detail = f"（{reason}）" if reason else ""
            if not isinstance(confirm_data, dict):
                # A text response alone cannot override missing or positive status.
                rejected = (
                    isinstance(confirm_data, str) and confirm_result.get("status") is False
                    and confirm_data.strip().rstrip("！!") in {"余票不足", "扣票失败"}
                    and reason == confirm_data.strip()
                    and not confirm_result.get("messages") and not confirm_result.get("message")
                )
                queue_issue = f"队列确认返回异常{detail}"
            elif not confirm_result.get("status", False) or not confirm_data.get("submitStatus", False):
                rejected = (
                    confirm_result.get("status") is True
                    and confirm_data.get("submitStatus") is False
                    and reason.rstrip("！!") in {"余票不足", "扣票失败"}
                )
                queue_issue = f"队列确认未成功{detail}"
            if rejected and (confirm_result.get("orderId") or confirm_result.get("orderCacheDTO")
                             or (isinstance(confirm_data, dict) and
                                 (confirm_data.get("orderId") or confirm_data.get("orderCacheDTO")))):
                rejected = False
        if queue_issue:
            logger.warning(f"{queue_issue}；明确拒单={rejected}；正在核对排队结果")
        else:
            logger.info("Step 4: Confirmed for queue ✓")

        # Step 5: Poll for wait time / result
        order_id = ""
        wait_time = 0
        queue_pos = 0
        max_polls = 30  # max 60 seconds
        submit_token = context["repeat_submit_token"]
        poll_failures = 0

        abnormal = 0
        rejected_checks = 0
        for poll_count in range(max_polls):
            if poll_count:
                time.sleep(1 if abnormal else 2)
            try:
                wait_result = self._api.query_order_wait_time(submit_token)
                if not isinstance(wait_result, dict) or wait_result.get("status") is False:
                    raise ValueError("invalid queue status")
                data = wait_result.get("data")
                if not isinstance(data, dict) or not ({"waitTime", "orderId"} & data.keys()):
                    raise ValueError("missing queue state")
                wait_time = int(data.get("waitTime", -1))
                order_id = data.get("orderId", "")
                queue_pos = int(data.get("waitCount") or 0)
                poll_failures = 0

                logger.debug(f"Poll {poll_count + 1}: waitTime={wait_time}, "
                             f"hasOrder={bool(order_id)}, queuePos={queue_pos}")

                if order_id and order_id != "0":
                    try:
                        self._api.confirm_order_result(order_id, submit_token)
                    except Exception as exc:
                        return OrderResult(
                            success=False,
                            train_number=ticket.train_code,
                            seat_type=seat_type,
                            error_message=f"订单待核实：{exc}。请在 12306 官网查看未完成订单",
                            uncertain=True,
                        )
                    logger.info("Step 5: Order confirmed")
                    return OrderResult(
                        success=True,
                        order_id=order_id,
                        train_number=ticket.train_code,
                        seat_type=seat_type,
                        queue_position=queue_pos,
                        wait_time=wait_time,
                        passengers=[p.get("passenger_name") for p in selected],
                    )

                # A negative wait time without an order ID does not establish
                # whether the server created a pending order.
                if wait_time in (-4, -100):
                    abnormal += 1
                    pending = self._pending_state()
                    logger.info(f"排队核对 #{abnormal}：waitTime={wait_time}，{pending}")
                    if wait_time != -4 or wait_result.get("status") is not True or (
                        str(data.get("waitCount")) != "0" or data.get("msg")
                        or data.get("queryOrderWaitTimeStatus") is False
                        or wait_result.get("messages") or data.get("orderId") not in (None, "", "0", 0)
                    ):
                        rejected = False
                    if pending == "无法核实未完成订单":
                        rejected_checks = 0
                        if abnormal < 3:
                            continue
                    if pending == "暂未查到未完成订单":
                        # Retry only on an explicit inventory rejection, never on a code alone.
                        if rejected:
                            rejected_checks += 1
                            if rejected_checks == 2:
                                logger.info("明确拒单，连续两次未发现订单或排队记录，恢复任务")
                                return OrderResult(
                                    success=False, train_number=ticket.train_code,
                                    seat_type=seat_type, error_message=queue_issue,
                                )
                        else:
                            rejected = False
                            rejected_checks = 0
                        if abnormal < 3:
                            continue
                    return OrderResult(
                        success=False, train_number=ticket.train_code, seat_type=seat_type,
                        error_message=(queue_issue or "订单排队结果未确认")
                        + f"，{pending}，请在 12306 官网查看未完成订单",
                        uncertain=True,
                    )
                abnormal = rejected_checks = 0
                rejected = False

            except Exception as e:
                rejected = False
                poll_failures += 1
                logger.warning(f"Queue wait poll failed: {type(e).__name__} ({poll_failures}/3)")
                if poll_failures >= 3:
                    return OrderResult(
                        success=False,
                        train_number=ticket.train_code,
                        seat_type=seat_type,
                        error_message=(queue_issue or "排队状态连续查询失败")
                        + "，未取得订单号，请在 12306 官网查看未完成订单",
                        uncertain=True,
                    )

        logger.warning("Order wait polling exhausted without confirmation")
        return OrderResult(
            success=False,
            train_number=ticket.train_code,
            seat_type=seat_type,
            error_message=(queue_issue or "订单等待超时")
            + "，未取得订单号，请检查未完成订单",
            uncertain=True,
        )

    def _build_passenger_ticket_str(self, passenger: dict, seat_code: str) -> str:
        """Build the passengerTicketStr for a passenger.

        Format: seat_type,seat_detail,passenger_type,name,id_type,id_no,mobile,N,allEncStr
        """
        name = passenger.get("passenger_name", "")
        id_type = passenger.get("passenger_id_type_code", "1")
        id_no = passenger.get("passenger_id_no", "")
        mobile = passenger.get("mobile_no", "")
        passenger_type = passenger.get("passenger_type", "1")

        parts = [
            seat_code,              # seat_type
            "0",                     # seat_detail_type
            passenger_type,          # passenger_type
            name,                    # name
            id_type,                 # id_type
            id_no,                   # id_no
            mobile,                  # mobile
            "N",                     # save_flag (N = normal)
            passenger.get("allEncStr", ""),  # encrypted identity from 12306
        ]
        return ",".join(parts)

    def _build_old_passenger_str(self, passenger: dict) -> str:
        """Build the oldPassengerStr.

        Format: name,id_type,id_no,passenger_type
        """
        return ",".join([
            passenger.get("passenger_name", ""),
            passenger.get("passenger_id_type_code", "1"),
            passenger.get("passenger_id_no", ""),
            passenger.get("passenger_type", "1"),
        ])
