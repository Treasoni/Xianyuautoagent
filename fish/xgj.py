"""Opt-in single-shop reads from the XianGuanJia self-developed ERP interface.

Protocol reference: https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/
doc-2686716, doc-2686717.md, api-93586388.md and api-93586385.md.
"""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
import re
import time

import httpx


_ORIGIN = "https://open.goofish.pro"
_SHOPS = "/api/open/user/authorize/list"
_DETAIL = "/api/open/order/detail"
_MAX_BYTES = 256 * 1024
_I32 = 2**31 - 1
_I64 = 2**63 - 1
_ORDER_STATES = {11, 12, 21, 22, 23, 24}
_REFUND_STATES = {0, 1, 2, 3, 4, 5, 6, 8}


class Unavailable(Exception):
    """Only fixed, display-safe messages may cross this boundary."""


@dataclass(frozen=True, repr=False)
class Application:
    """Entered at the local console. Never part of a web request or archive."""
    appid: str
    secret: str

    def __post_init__(self):
        if (not re.fullmatch("[1-9][0-9]{0,18}", self.appid) or int(self.appid) > _I64
                or not re.fullmatch("[!-~]{16,128}", self.secret) or "," in self.secret):
            raise Unavailable("应用信息格式不正确，请核对进销存应用的编号与密钥。")


@dataclass(frozen=True, repr=False)
class _Config(Application):
    authorize_id: int
    seller_eid: str


def _config(account_id: str) -> _Config:
    env = os.environ
    appid = env.get("FISH_XGJ_APP_KEY", "")
    secret = env.get("FISH_XGJ_APP_SECRET", "")
    store = env.get("FISH_XGJ_AUTHORIZE_ID", "")
    eid = env.get("FISH_XGJ_SELLER_EID", "")
    if (env.get("FISH_XGJ_READ_ONLY") != "1"
            or not isinstance(account_id, str) or not re.fullmatch("[0-9a-f]{32}", account_id)
            or env.get("FISH_XGJ_PROFILE") != account_id
            or not re.fullmatch("[1-9][0-9]{0,18}", store) or int(store) > _I64
            or not re.fullmatch("[a-zA-Z0-9+/_-]{1,128}={0,2}", eid)):
        raise Unavailable("当前档案未配置有效的单店只读连接。")
    return _Config(appid, secret, int(store), eid)


def configured(account_id: str) -> bool:
    try:
        _config(account_id)
    except Unavailable:
        return False
    return True


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def _fetch(config: Application, path: str, payload: dict) -> dict:
    # Self-developed ERP signing uses the exact compact bytes of the request.
    if path not in (_SHOPS, _DETAIL):
        raise Unavailable("只允许查询店铺授权和单笔订单。")
    try:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        stamp = str(int(time.time()))
        digest = hashlib.md5(body).hexdigest()
        signature = hashlib.md5(
            f"{config.appid},{digest},{stamp},{config.secret}".encode("ascii")
        ).hexdigest()
        request = httpx.Request(
            "POST", _ORIGIN + path, content=body,
            params={"appid": config.appid, "timestamp": stamp, "sign": signature},
            headers={"Accept": "application/json", "Content-Type": "application/json",
                     "Accept-Encoding": "identity"},
            extensions={"timeout": httpx.Timeout(5.0, connect=3.0).as_dict()},
        )
        # A single transport call avoids client-level URL logging, redirects
        # and cookie persistence. Never attach the query URL to an error.
        deadline = time.monotonic() + 10
        with httpx.HTTPTransport(trust_env=False, retries=0) as transport:
            with closing(transport.handle_request(request)) as response:
                headers = response.headers
                if (response.status_code != 200
                        or headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
                        or headers.get("content-encoding", "identity").lower() != "identity"
                        or not 0 <= int(headers.get("content-length", "0")) <= _MAX_BYTES):
                    raise ValueError()
                buf = bytearray()
                for chunk in response.iter_raw():
                    if time.monotonic() > deadline or len(buf) + len(chunk) > _MAX_BYTES:
                        raise ValueError()
                    buf.extend(chunk)
        result = json.loads(buf.decode("utf-8"), object_pairs_hook=_unique)
        if (isinstance(result, dict) and type(result.get("code")) is int and result["code"] == 0
                and isinstance(result.get("data"), dict)):
            return result["data"]
    except (OSError, httpx.HTTPError, ValueError, RuntimeError, RecursionError):
        pass
    raise Unavailable("只读请求未成功或响应格式异常，请核对授权后再试。")


def _integer(row: dict, name: str, minimum=0, maximum=_I64) -> int:
    value = row.get(name)
    if type(value) is not int or not minimum <= value <= maximum:
        raise Unavailable("返回的数据缺少必要字段或字段格式异常。")
    return value


def discover(app: Application) -> tuple[_Config, int, str]:
    """Identify the only authorized seller. Drop all names except a masked hint."""
    stores = _fetch(app, _SHOPS, {}).get("list")
    if not isinstance(stores, list) or len(stores) != 1 or not isinstance(stores[0], dict):
        raise Unavailable("请使用仅授权一家店铺的专用应用。")
    store = stores[0]
    eid = store.get("user_identity")
    if (not isinstance(eid, str) or not re.fullmatch("[a-zA-Z0-9+/_-]{1,128}={0,2}", eid)
            or store.get("is_valid") is not True):
        raise Unavailable("店铺身份不匹配或订购已失效，请重新核对。")
    expires = min(_integer(store, "authorize_expires", 1, _I32),
                  _integer(store, "valid_end_time", 1, _I32))
    if expires <= time.time():
        raise Unavailable("店铺授权或订购已到期，请先在服务商侧核对。")
    config = _Config(app.appid, app.secret, _integer(store, "authorize_id", 1), eid)
    nick = store.get("user_nick")
    hint = "已隐藏"
    if isinstance(nick, str) and re.fullmatch(r"[\w·-]{3,64}", nick):
        hint = nick[0] + "•••" + nick[-1]
    return config, expires, hint


def authorize(account_id: str, approved: _Config | None = None) -> int:
    config = approved or _config(account_id)
    verified, expires, _ = discover(config)
    if verified != config:
        raise Unavailable("店铺身份不匹配或订购已失效，请重新核对。")
    return expires


def order(account_id: str, order_no: str, approved: _Config | None = None) -> dict[str, int]:
    """The caller must check authorization before and after this single read."""
    config = approved or _config(account_id)
    if not isinstance(order_no, str) or not re.fullmatch("[0-9]{10,32}", order_no):
        raise Unavailable("请核实订单号格式。")
    data = _fetch(config, _DETAIL, {"order_no": order_no})
    if data.get("order_no") != order_no or data.get("seller_eid") != config.seller_eid:
        raise Unavailable("订单号或店铺身份不匹配，已拒绝此次查询结果。")
    goods = data.get("goods")
    if (not isinstance(goods, dict) or _integer(data, "order_status") not in _ORDER_STATES
            or _integer(data, "refund_status") not in _REFUND_STATES):
        raise Unavailable("无法确认商品、订单或退款状态，请人工核对。")
    return {
        "order_status": data["order_status"],
        "total_amount": _integer(data, "total_amount"),
        "pay_amount": _integer(data, "pay_amount"),
        "pay_time": _integer(data, "pay_time", 0, _I32),
        "refund_status": data["refund_status"],
        "refund_amount": _integer(data, "refund_amount"),
        "update_time": _integer(data, "update_time", 1, _I32),
        "product_id": _integer(goods, "product_id", 1),
        "item_id": _integer(goods, "item_id", 1),
        "sku_id": _integer(goods, "sku_id", 1),
        "quantity": _integer(goods, "quantity", 1, _I32),
        "price": _integer(goods, "price"),
    }
