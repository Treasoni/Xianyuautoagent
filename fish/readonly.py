"""Single-order comparison. Never create a trade, message, notification or archive."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from threading import Lock
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Request, HTTPException
from pydantic import Field

from . import assist, db, identity, xgj

router = APIRouter(prefix="/readonly")
CENT = Annotated[int, Field(ge=0, le=20_000_000_000)]
ChannelId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]


class Profile(assist.Payload):
    account_id: assist.Id
    account_version: assist.Version


class Item(Profile):
    product_id: assist.Id
    version: assist.Version


class Manual(Item):
    qty: int = Field(ge=1, le=100)
    expected: CENT
    paid: CENT
    payment: Literal["unknown", "unpaid", "paid", "closed"]
    refund: Literal["unknown", "none", "pending", "done"]
    refunded: CENT


class Lookup(Item):
    order_no: str = Field(pattern=r"^[0-9]{10,32}$")
    provider_product: ChannelId
    provider_item: ChannelId
    provider_sku: ChannelId


@dataclass(frozen=True)
class Connection:
    account_id: str
    version: int
    checked_at: int
    expires: int


class Reader:
    """Process-local approval. Never hold a transaction or a state lock across I/O."""
    def __init__(self):
        self.lock = Lock()
        self.busy = Lock()
        self.epoch = 0
        self.current: Connection | None = None

    def revoke(self):
        with self.lock:
            self.epoch += 1
            self.current = None

    def get(self, account):
        with self.lock:
            grant = self.current
            if grant and grant.account_id == account["id"]:
                if grant.version == account["version"] and grant.expires > time.time():
                    return grant
            return None

    def begin(self):
        with self.lock:
            return self.epoch

    def check(self, epoch, grant=None):
        with self.lock:
            if self.epoch != epoch:
                db.problem("本地连接已断开，已丢弃查询结果。", 409)
            if grant:
                self.current = grant


def _snapshot(data):
    with assist._tx() as conn:
        account = assist._get_account(conn, data.account_id, data.account_version)
        product = (assist._get_product(conn, data.account_id, data.product_id, data.version)
                   if isinstance(data, Item) else None)
        if account["expired"] or account["blocked"] or assist._paused(conn):
            db.problem("店铺或工作台暂停、记录过期，暂不能核对。", 409)
    return account, product


def _status(reader, account):
    reasons = []
    configured = xgj.configured(account["id"])
    if account["channel"] != "partner":
        reasons.append("在店铺接入中选择授权服务商。本版仅适配闲管家自研通道。")
    if not account["scope"] or not account["reference"] or not account["expires"]:
        reasons.append("核实许可范围，补全适用类目、材料代号和有效期。")
    if any(account["checks"][k] != "documented" for k in ("products", "orders", "refunds")):
        reasons.append("商品、订单与付款、退款与售后三项均需取得对应材料。")
    if not configured:
        reasons.append("本机未为此档案配置专用的单店只读通道。")
    if assist.is_paused() or account["expired"] or account["blocked"]:
        reasons.append("店铺或工作台已暂停，或档案已过期。")
    with db.tx(False) as conn:
        if db.frozen(conn):
            reasons.append("模拟数据恢复后处于冻结状态，请先核对。")
    grant = reader.get(account) if not reasons else None
    return dict(configured=configured, ready=not reasons, connected=bool(grant),
                reasons=reasons, checked_at=grant.checked_at if grant else 0,
                expires=grant.expires if grant else 0)


@router.get("/{account_id}")
def status(account_id: assist.Id, request: Request):
    with assist._tx() as conn:
        account = assist._get_account(conn, account_id)
    return _status(request.app.state.reader, account)


@router.post("/disconnect")
def disconnect(data: Profile, request: Request):
    # Always permit stopping, even when the account is stale or frozen.
    request.app.state.reader.revoke()
    return status(data.account_id, request)


def _guard(request, data, epoch):
    reader = request.app.state.reader
    if not identity.authenticated(request):
        db.problem("登录已失效，请重新登录。", 401)
    account, product = _snapshot(data)
    state = _status(reader, account)
    if not state["ready"]:
        db.problem("暂不能联网核验，请检查档案与只读配置。", 409)
    if isinstance(data, Lookup) and not state["connected"]:
        db.problem("请先核验该店铺的只读授权。", 409)
    reader.check(epoch)
    return account, product


def _expiry(account_id):
    expires = xgj.authorize(account_id)
    if type(expires) is not int or expires <= time.time():
        db.problem("服务商授权已过期或无效，请重新核实。", 409)
    return expires


def _remote(request, data):
    reader = request.app.state.reader
    if not reader.busy.acquire(blocking=False):
        db.problem("正在核验另一笔请求，请稍后再试。", 409)
    try:
        epoch = reader.begin()
        _guard(request, data, epoch)
        expiry = _expiry(data.account_id)
        account, product = _guard(request, data, epoch)
        if not isinstance(data, Lookup):
            now = int(time.time())
            end = datetime.combine(date.fromisoformat(account["expires"]), datetime.max.time(),
                                   tzinfo=timezone(timedelta(hours=8)))
            limit = min(now + 900, expiry, int(end.timestamp()) + 1)
            reader.check(epoch, Connection(account["id"], account["version"], now, limit))
            return _status(reader, account)
        result = xgj.order(data.account_id, data.order_no)
        _guard(request, data, epoch)
        _expiry(data.account_id)
        _, product = _guard(request, data, epoch)
        report = _channel_report(product, data, result)
        reader.check(epoch)
        return report
    except xgj.Unavailable as exc:
        reader.revoke()
        db.problem(str(exc), 502)
    except HTTPException:
        reader.revoke()
        raise
    except Exception:
        # Malformed provider results and transport exceptions must not reach logs.
        reader.revoke()
        db.problem("查询未完成，已断开本地连接，请重新核对。", 502)
    finally:
        reader.busy.release()


@router.post("/connect")
def connect(data: Profile, request: Request):
    return _remote(request, data)


@router.post("/lookup")
def lookup(data: Lookup, request: Request):
    return _remote(request, data)


def _report(product, source, qty, expected, paid, payment, refund, refunded, issues):
    baseline = product["price"] * qty + product["shipping"]
    if baseline != expected:
        issues.append("应付与本地标价合计不符，核对数量、优惠和整单运费。")
    if paid != expected:
        issues.append("实付与应付不一致，请核实差额。")
    if refunded:
        issues.append("存在退款金额，请核对售后记录。")
    if refunded > paid:
        issues.append("退款金额超过实付，请核实金额口径。")
    return dict(source=source, matched=not issues, qty=qty, baseline=baseline, expected=expected,
                paid=paid, payment=payment, refund=refund, refunded=refunded,
                issues=issues, checked_at=int(time.time()))


@router.post("/compare")
def compare(data: Manual):
    _, product = _snapshot(data)
    payment = {"unknown": "待核实", "unpaid": "待付款", "paid": "已付款", "closed": "已关闭"}
    refund = {"unknown": "待核实", "none": "未申请", "pending": "处理中", "done": "已退款"}
    issues = []
    if data.payment != "paid" or not data.paid:
        issues.append("未确认有效付款，请在闲鱼 App 查看实际支付状态。")
    if data.refund != "none":
        issues.append("售后未确认或已有退款申请，请人工复核。")
    return _report(product, "manual", data.qty, data.expected, data.paid, payment[data.payment],
                   refund[data.refund], data.refunded, issues)


# XianGuanJia ERP order/detail codes only. Never reuse for other providers.
ORDERS = {11: "待付款", 12: "待发货", 21: "已发货", 22: "已完成", 23: "已退款", 24: "已关闭"}
REFUNDS = {0: "未申请", 1: "待商家处理", 2: "待买家退货", 3: "待商家收货",
           4: "退款关闭", 5: "退款成功", 6: "已拒绝", 8: "待确认退货地址"}


def _channel_report(product, data, row):
    if not 1 <= row["quantity"] <= 100 or any(
        not 0 <= row[k] <= 20_000_000_000 for k in ("total_amount", "pay_amount", "refund_amount", "price")
    ):
        db.problem("数量或金额超出核对范围，请人工确认。", 409)
    actual = (row["product_id"], row["item_id"], row["sku_id"])
    if actual != tuple(map(int, (data.provider_product, data.provider_item, data.provider_sku))):
        db.problem("商品或规格编号不匹配，已停止展示本次查询。", 409)
    issues = []
    order, refund = row["order_status"], row["refund_status"]
    if order not in (12, 21, 22) or not row["pay_amount"] or not 0 < row["pay_time"] <= time.time():
        issues.append("订单状态或付款时间无法确认有效支付。")
    if refund != 0:
        issues.append("存在售后记录或状态未知，请核实最近一次退款进度。")
    if row["price"] != product["price"]:
        issues.append("渠道商品单价与所选规格不同。")
    if row["update_time"] < row["pay_time"] or row["update_time"] > time.time():
        issues.append("渠道更新时间异常，请人工核对。")
    return _report(product, "xgj", row["quantity"], row["total_amount"], row["pay_amount"],
                   ORDERS.get(order, "未知订单状态"), REFUNDS.get(refund, "未知售后状态"),
                   row["refund_amount"], issues)
