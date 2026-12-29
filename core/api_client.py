"""12306 API Client — thin wrapper around all REST endpoints.

Every method performs exactly one HTTP call. No business logic here.
Business logic lives in the booking/* engines.
"""

import io
import json
import re
import time
from typing import Optional
from urllib.parse import urlencode, unquote, urlsplit

import requests
from loguru import logger
from PIL import Image, UnidentifiedImageError

from core.session_manager import SessionManager
from utils.retry import retry


class APIError(Exception):
    """Base exception for 12306 API errors."""
    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


class AuthError(APIError):
    """Authentication-related errors."""
    pass


class LoginFailedError(AuthError):
    """Login failed due to wrong credentials."""
    pass


class SessionExpiredError(AuthError):
    """Session token expired, needs re-login."""
    pass


class RateLimitError(APIError):
    """Rate limited by 12306."""
    pass


class CaptchaError(APIError):
    """Captcha verification failed."""
    pass


class BusinessError(APIError):
    """Server-side business logic rejection."""
    pass


BASE_URL = "https://kyfw.12306.cn"


class APIClient:
    """Wraps every 12306 REST endpoint. Thin — no business logic."""

    def __init__(self, session_manager: SessionManager):
        self._sm = session_manager
        self._base = BASE_URL

    @property
    def session(self) -> requests.Session:
        return self._sm.session

    def _url(self, path: str) -> str:
        return f"{self._base}{path}"

    def _headers(self, referer: str = None, extra: dict = None) -> dict:
        return self._sm.get_headers(referer, extra)

    @staticmethod
    def _order_json(resp: requests.Response) -> dict:
        """Decode an order response without exposing private HTML or form data."""
        path = urlsplit(getattr(resp, "url", "")).path
        if path.startswith(("/otn/passport", "/otn/resources/login", "/otn/login")):
            raise SessionExpiredError("12306 登录状态已失效，请重新登录")
        try:
            return resp.json()
        except ValueError as exc:
            headers = getattr(resp, "headers", {})
            content_type = headers.get("Content-Type", "未知")
            status = getattr(resp, "status_code", "未知")
            raise APIError(
                f"12306 订单接口返回非 JSON 内容（HTTP {status}，{content_type}），请检查登录状态"
            ) from exc

    def _check_response(self, resp: requests.Response) -> dict:
        """Check response for common 12306 error patterns.

        Returns parsed JSON or raises appropriate exception.
        """
        try:
            data = resp.json()
        except json.JSONDecodeError:
            raise APIError(f"Invalid JSON response: {resp.text[:200]}")

        # 12306 often returns result_code or status fields
        status = data.get("status", True)
        result_code = data.get("result_code", "0")
        result_msg = data.get("result_message", data.get("message", ""))

        if not status or result_code not in ("0", "00", "4"):
            # Various error codes
            err_map = {
                "1": "系统繁忙，请稍后重试",
                "2": "系统错误",
                "5": "验证码校验失败",
            }
            if result_code == "5":
                raise CaptchaError(result_msg or err_map.get(result_code, f"Captcha error: {result_code}"))
            elif result_code == "3":
                raise LoginFailedError(result_msg or "登录失败，用户名或密码错误")
            else:
                raise APIError(result_msg or err_map.get(result_code, f"API error: {result_code}"), result_code)

        return data

    # ==================== AUTH GROUP ====================

    def get_captcha_image(self) -> bytes:
        """Download the login captcha image.

        GET /passport/captcha/captcha-image?login_site=E&module=login&rand=sjrand

        Returns:
            Raw image bytes (JPEG).
        """
        url = f"{self._url('/passport/captcha/captcha-image')}?login_site=E&module=login&rand=sjrand&{int(time.time() * 1000)}"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        if not resp.content:
            raise APIError("12306 的图形验证码接口没有返回图片；当前项目的登录方式可能已失效。请使用 12306 官方网站或 App。")
        try:
            with Image.open(io.BytesIO(resp.content)) as image:
                image.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise APIError("12306 的图形验证码接口返回了非图片内容；当前项目的登录方式可能已失效。请使用 12306 官方网站或 App。") from exc
        self._sm.update_referer(url)
        return resp.content

    def check_captcha(self, answer: str) -> bool:
        """Verify captcha answer.

        POST /passport/captcha/captcha-check

        Args:
            answer: Coordinate string like "x1,y1,x2,y2".

        Returns:
            True if captcha passed.
        """
        url = self._url("/passport/captcha/captcha-check")
        data = {
            "answer": answer,
            "login_site": "E",
            "rand": "sjrand",
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)

        result = resp.json()
        return result.get("result_code") == "4"

    def get_public_key(self) -> tuple[str, str]:
        """Get RSA public key for password encryption.

        GET /otn/HttpSecurity/GetPublicKey

        Returns:
            (modulus_hex, exponent_hex) tuple.
        """
        url = self._url("/otn/HttpSecurity/GetPublicKey")
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()

        data = resp.json()
        if data.get("result_code") != "0":
            raise APIError(f"Failed to get public key: {data.get('result_message', '')}")

        return data["data"]["modulus"], data["data"]["exponent"]

    def login(self, username: str, encrypted_password: str) -> dict:
        """Login with encrypted password.

        POST /passport/web/login

        Args:
            username: 12306 username or phone number.
            encrypted_password: RSA-OAEP encrypted password (base64).

        Returns:
            Login response data dict.
        """
        url = self._url("/passport/web/login")
        data = {
            "username": username,
            "password": encrypted_password,
            "appid": "otn",
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=15)
        resp.raise_for_status()
        self._sm.update_referer(url)

        result = resp.json()
        if result.get("result_code") == 0:
            self._sm.mark_logged_in()
            logger.info(f"Login successful for {username}")
        else:
            msg = result.get("result_message", "Unknown error")
            logger.error(f"Login failed: {msg} (code={result.get('result_code')})")
            raise LoginFailedError(msg, str(result.get("result_code")))

        return result

    def complete_login(self) -> str:
        """Complete the 3-step login authentication flow.

        Step 1: POST /otn/login/userLogin
        Step 2: POST /passport/web/auth/uamtk
        Step 3: POST /otn/uamauthclient

        Returns:
            newapptk token string.
        """
        # Step 1: userLogin
        url1 = self._url("/otn/login/userLogin")
        headers = self._headers(extra={"Content-Type": "application/x-www-form-urlencoded"})
        resp1 = self.session.post(url1, data={"_json_att": ""}, headers=headers, timeout=10)
        self._sm.update_referer(url1)

        # Step 2: uamtk — get tk
        url2 = self._url("/passport/web/auth/uamtk")
        resp2 = self.session.post(url2, data={"appid": "otn"}, headers=headers, timeout=10)
        data2 = resp2.json()
        tk = data2.get("newapptk", "")
        if not tk:
            raise AuthError("Failed to get uamtk token")

        self._sm.update_referer(url2)

        # Step 3: uamauthclient
        url3 = self._url("/otn/uamauthclient")
        resp3 = self.session.post(url3, data={"tk": tk}, headers=headers, timeout=10)
        data3 = resp3.json()
        newapptk = data3.get("newapptk", "")

        self._sm.update_referer(url3)

        if newapptk:
            self._sm.mark_logged_in()
            logger.info("Login flow completed successfully")
        else:
            raise AuthError("Failed to complete login: no newapptk returned")

        return newapptk

    def verify_login(self) -> dict:
        """Verify current login status.

        GET /otn/login/conf

        Returns:
            User info dict.
        """
        url = self._url("/otn/login/conf")
        resp = self.session.post(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        is_login = data.get("data", {}).get("is_login") == "Y"

        if is_login:
            self._sm.mark_logged_in()
            return data["data"]
        else:
            self._sm.mark_logged_out()
            raise SessionExpiredError("Login expired")

    # ==================== QUERY GROUP ====================

    def query_tickets(
        self,
        train_date: str,
        from_station: str,
        to_station: str,
        purpose_codes: str = "ADULT",
    ) -> dict:
        """Query available tickets.

        GET /otn/leftTicket/queryZ

        Args:
            train_date: YYYY-MM-DD format.
            from_station: Station telegraph code (e.g. 'BJP' for 北京).
            to_station: Station telegraph code.
            purpose_codes: 'ADULT' or 'STUDENT'.

        Returns:
            Full JSON response dict.
        """
        url = self._url("/otn/leftTicket/queryZ")
        params = {
            "leftTicketDTO.train_date": train_date,
            "leftTicketDTO.from_station": from_station,
            "leftTicketDTO.to_station": to_station,
            "purpose_codes": purpose_codes,
        }
        headers = self._headers(referer="https://kyfw.12306.cn/otn/leftTicket/init")
        resp = self.session.get(url, params=params, headers=headers, timeout=15)
        if resp.status_code == 429:
            raise RateLimitError("12306 查询频率受限，请稍后重试")
        resp.raise_for_status()
        self._sm.update_referer(url)
        result = resp.json()
        if not isinstance(result, dict):
            raise APIError("12306 查票响应格式异常")
        if result.get("status") is False:
            messages = result.get("messages") or result.get("message") or ""
            message = messages[0] if isinstance(messages, list) and messages else messages
            message = str(message or "12306 拒绝了查票请求")
            if "频" in message or "过快" in message:
                raise RateLimitError(message)
            raise APIError(message)
        return result

    def query_tickets_by_train_no(
        self,
        train_no: str,
        from_station: str,
        to_station: str,
        depart_date: str,
    ) -> dict:
        """Query station-to-station info for a specific train.

        GET /otn/czxx/queryByTrainNo

        Args:
            train_no: Full train number, e.g. 'G101'.
            from_station: Station code.
            to_station: Station code.
            depart_date: YYYY-MM-DD.

        Returns:
            Station list and timing info.
        """
        url = self._url("/otn/czxx/queryByTrainNo")
        params = {
            "train_no": train_no,
            "from_station_telecode": from_station,
            "to_station_telecode": to_station,
            "depart_date": depart_date,
        }
        resp = self.session.get(url, params=params, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)
        return resp.json()

    # ==================== BOOKING GROUP ====================

    def submit_order_request(self, secret_str: str, train_date: str,
                             back_train_date: str = "",
                             tour_flag: str = "dc",
                             purpose_codes: str = "ADULT",
                             query_from_station: str = "",
                             query_to_station: str = "") -> dict:
        """Step 1: Submit order request to enter the booking flow.

        POST /otn/leftTicket/submitOrderRequest

        Args:
            secret_str: The secretStr from the ticket query result (base64).
            train_date: YYYY-MM-DD.
            back_train_date: For round-trip tickets (usually empty).
            tour_flag: 'dc' for one-way.
            purpose_codes: 'ADULT' or 'STUDENT'.

        Returns:
            Response dict with status.
        """
        url = self._url("/otn/leftTicket/submitOrderRequest")
        data = {
            "secretStr": unquote(secret_str),
            "train_date": train_date,
            "back_train_date": back_train_date,
            "tour_flag": tour_flag,
            "purpose_codes": purpose_codes,
            "query_from_station_name": query_from_station,
            "query_to_station_name": query_to_station,
            "undefined": "",
        }
        headers = self._headers(referer="https://kyfw.12306.cn/otn/leftTicket/init", extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=15)
        resp.raise_for_status()
        self._sm.update_referer(url)

        result = self._order_json(resp)
        if not result.get("status", False):
            messages = result.get("messages") or []
            message = result.get("message") or (
                messages[0] if isinstance(messages, list) and messages else ""
            )
            if not message and isinstance(result.get("data"), dict):
                message = result["data"].get("errMsg", "")
            raise BusinessError(
                message or "12306 拒绝了订单请求（未返回具体原因）",
                str(result.get("httpstatus", ""))
            )
        return result

    def init_order_context(self) -> dict:
        """Read the order page's one-time token and train confirmation fields."""
        url = self._url("/otn/confirmPassenger/initDc")
        headers = self._headers(referer="https://kyfw.12306.cn/otn/leftTicket/init")
        resp = self.session.post(url, data={"_json_att": ""}, headers=headers, timeout=15)
        resp.raise_for_status()
        self._sm.update_referer(url)

        html = resp.text
        token_match = re.search(r"globalRepeatSubmitToken\s*=\s*['\"]([^'\"]+)['\"]", html)

        def field(name: str) -> str:
            match = re.search(r"['\"]" + re.escape(name) + r"['\"]\s*:\s*['\"]([^'\"]*)['\"]", html)
            return match.group(1) if match else ""

        context = {
            "repeat_submit_token": token_match.group(1) if token_match else "",
            "key_check_isChange": field("key_check_isChange"),
            "left_ticket_str": field("leftTicketStr"),
            "train_location_code": field("train_location"),
        }
        missing = [name for name, value in context.items() if not value]
        if missing:
            logger.warning(f"12306 initDc missing fields: {', '.join(missing)}")
            raise BusinessError(
                f"12306 订单页面缺少提交信息（{', '.join(missing)}）；"
                "请在官网检查登录状态及未完成订单"
            )
        return context

    def get_passenger_list(self, repeat_submit_token: str = "") -> list[dict]:
        """Get the list of saved passengers for the logged-in user.

        POST /otn/confirmPassenger/getPassengerDTOs

        Returns:
            List of passenger dicts.
        """
        url = self._url("/otn/confirmPassenger/getPassengerDTOs")
        data = {"_json_att": "", "REPEAT_SUBMIT_TOKEN": repeat_submit_token}
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)

        result = resp.json()
        if not result.get("status", False):
            messages = result.get("messages") or []
            detail = messages[0] if isinstance(messages, list) and messages else "请重新登录后重试"
            raise APIError(f"获取乘客列表失败：{detail}")
        data = result.get("data") or {}
        if not isinstance(data, dict):
            raise APIError("获取乘客列表失败：12306 返回的数据格式异常")
        return data.get("normal_passengers") or []

    def check_order_info(
        self,
        passenger_ticket_str: str,
        old_passenger_str: str,
        cancel_flag: str = "2",
        bed_level_order_num: str = "000000000000000000000000000000",
        passenger_id_type_code: str = "1",
        passenger_id_no: str = "",
        passenger_name: str = "",
        repeat_submit_token: str = "",
    ) -> dict:
        """Step 3: Check order info before final confirmation.

        POST /otn/confirmPassenger/checkOrderInfo

        Extracts: repeat_submit_token, key_check_isChange from the response HTML.

        Returns:
            Dict with tokens needed for the next step.
        """
        url = self._url("/otn/confirmPassenger/checkOrderInfo")
        data = {
            "cancel_flag": cancel_flag,
            "bed_level_order_num": bed_level_order_num,
            "passengerTicketStr": passenger_ticket_str,
            "oldPassengerStr": old_passenger_str,
            "tour_flag": "dc",
            "randCode": "",
            "whatsSelect": "1",
            "sessionId": "",
            "sig": "",
            "scene": "nc_login",
            "_json_att": "",
            "REPEAT_SUBMIT_TOKEN": repeat_submit_token,
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)

        result = resp.json()
        if not result.get("status", False):
            messages = result.get("messages") or []
            error_msg = messages[0] if isinstance(messages, list) and messages else "订单校验失败"
            raise BusinessError(error_msg)

        inner_data = result.get("data", {})
        if inner_data.get("ifShowPassCode") == "Y":
            raise BusinessError("12306 要求订单验证码，请在官网完成购票")
        if not inner_data.get("submitStatus", False):
            raise BusinessError(inner_data.get("errMsg") or "12306 未通过订单校验")
        return inner_data

    def confirm_single_for_queue(
        self,
        passenger_ticket_str: str,
        old_passenger_str: str,
        key_check_isChange: str = "",
        left_ticket_str: str = "",
        train_location_code: str = "",
        seat_type: str = "",
        choose_seats: str = "",
        dw_choose_seats: str = "",
        repeat_submit_token: str = "",
    ) -> dict:
        """Step 4: Confirm and join the order queue.

        POST /otn/confirmPassenger/confirmSingleForQueue

        Returns:
            Dict with submitStatus.
        """
        url = self._url("/otn/confirmPassenger/confirmSingleForQueue")
        data = {
            "passengerTicketStr": passenger_ticket_str,
            "oldPassengerStr": old_passenger_str,
            "randCode": "",
            "purpose_codes": "00",
            "key_check_isChange": key_check_isChange,
            "leftTicketStr": unquote(left_ticket_str),
            "train_location": train_location_code,
            "choose_seats": choose_seats,
            "seatDetailType": "000",
            "whatsSelect": "1",
            "roomType": "00",
            "dwAll": "N",
            "_json_att": "",
            "REPEAT_SUBMIT_TOKEN": repeat_submit_token,
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=15)
        resp.raise_for_status()
        self._sm.update_referer(url)

        return resp.json()

    def confirm_order_result(self, order_id: str, repeat_submit_token: str) -> bool:
        """Check whether 12306 finalized an order found in the queue."""
        url = self._url("/otn/confirmPassenger/resultOrderForDcQueue")
        data = {
            "orderSequence_no": order_id,
            "_json_att": "",
            "REPEAT_SUBMIT_TOKEN": repeat_submit_token,
        }
        headers = self._headers(referer="https://kyfw.12306.cn/otn/confirmPassenger/initDc")
        resp = self.session.post(url, data=data, headers=headers, timeout=15)
        resp.raise_for_status()
        self._sm.update_referer(url)
        result = resp.json()
        if not result.get("status") or not (result.get("data") or {}).get("submitStatus"):
            messages = result.get("messages") or []
            detail = messages[0] if isinstance(messages, list) and messages else "12306 未确认订单"
            raise BusinessError(detail)
        return True

    def query_order_wait_time(self, repeat_submit_token: str = "") -> dict:
        """Step 5: Poll for order queue wait time / result.

        GET /otn/confirmPassenger/queryOrderWaitTime?random={timestamp}&
            tourFlag=dc&_json_att=&REPEAT_SUBMIT_TOKEN={token}

        Returns:
            Dict with waitTime, orderId, waitCount, etc.
        """
        random_ts = int(time.time() * 1000)
        params = {
            "random": str(random_ts),
            "tourFlag": "dc",
            "_json_att": "",
        }
        if repeat_submit_token:
            params["REPEAT_SUBMIT_TOKEN"] = repeat_submit_token

        url = self._url("/otn/confirmPassenger/queryOrderWaitTime")
        headers = self._headers(referer="https://kyfw.12306.cn/otn/confirmPassenger/initDc")
        resp = self.session.get(url, params=params, headers=headers, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)

        return resp.json()

    def get_order_list(self, query_start_date: str = "",
                       query_end_date: str = "",
                       page_index: int = 0, page_size: int = 10) -> dict:
        """Get the order history list.

        POST /otn/queryOrder/queryMyOrderNoComplete

        Returns:
            Order list dict.
        """
        url = self._url("/otn/queryOrder/queryMyOrderNoComplete")
        data = {
            "queryStartDate": query_start_date,
            "queryEndDate": query_end_date,
            "page_index": str(page_index),
            "page_size": str(page_size),
            "come_from_flag": "my_order",
            "queryType": "1",
            "_json_att": "",
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)
        return self._order_json(resp)

    def cancel_order(self, sequence_no: str, order_date: str = "",
                     cancel_flag: str = "1") -> bool:
        """Cancel an unpaid order.

        POST /otn/queryOrder/cancelNoCompleteMyOrder

        Returns:
            True if cancelled successfully.
        """
        url = self._url("/otn/queryOrder/cancelNoCompleteMyOrder")
        data = {
            "sequence_no": sequence_no,
            "cancel_flag": cancel_flag,
            "order_date": order_date,
            "_json_att": "",
        }
        headers = self._headers(extra={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        })
        resp = self.session.post(url, data=data, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json().get("status", False)

    # ==================== UTILITY ====================

    def get_user_info(self) -> dict:
        """Get logged-in user information.

        Returns:
            User info dict from 12306.
        """
        url = self._url("/otn/login/userLogin")
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        self._sm.update_referer(url)

        # Parse user info from the page
        from lxml import html as lxml_html
        tree = lxml_html.fromstring(resp.text)
        user_name_el = tree.xpath('//div[@class="header-acc"]//span[@class="name"]/text()')
        username = user_name_el[0].strip() if user_name_el else ""

        return {"username": username, "is_logged_in": bool(username)}

    def test_connection(self) -> bool:
        """Test basic connectivity to 12306.

        Returns:
            True if connection is working.
        """
        try:
            resp = self.session.get(self._url("/otn/"), timeout=10)
            return resp.status_code == 200
        except Exception:
            return False
