"""Local listing links and one-order checks. No order or message is ever stored."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Request, HTTPException
from pydantic import Field

from . import assist, db, identity, xgj

router = APIRouter(prefix="/readonly")
CENT = Annotated[int, Field(ge=0, le=20_000_000_000)]
ChannelId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]


def init(root: Path):
    # Additive only. A v0.3 installation can still read its original tables.
    with closing(sqlite3.connect(root / "assist.db")) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS listing_links (
            mapping_version INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL UNIQUE REFERENCES products(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            provider_item TEXT NOT NULL,
            provider_product TEXT,
            provider_sku TEXT,
            CHECK ((provider_product IS NULL) = (provider_sku IS NULL))
        )""")


class Profile(assist.Payload):
    account_id: assist.Id
    account_version: assist.Version


class Identify(Profile):
    confirm: bool


class Bind(Identify):
    ticket: assist.Id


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
    agreed_price: assist.Price | None = None
    discount: CENT = 0
    freight: CENT | None = None
    confirmed: bool = False


class LinkedItem(Item):
    mapping_version: int = Field(default=0, ge=0, le=2**53 - 1)


class Mapping(LinkedItem):
    provider_item: ChannelId
    provider_product: ChannelId | None = None
    provider_sku: ChannelId | None = None


class Lookup(LinkedItem):
    order_no: str = Field(pattern=r"^[0-9]{10,32}$")
    provider_product: ChannelId
    provider_item: ChannelId
    provider_sku: ChannelId


@dataclass(frozen=True, repr=False)
class Connection:
    account_id: str
    version: int
    checked_at: int
    expires: int
    approved: xgj._Config | None = None
    session: str = ""


@dataclass(frozen=True, repr=False)
class Pending:
    profile: Profile
    ticket: str
    session: str
    until: float
    approved: xgj._Config


class Reader:
    """Process-local approval. Never hold a transaction or a state lock across I/O."""
    def __init__(self, personal_app=None):
        self.app = personal_app
        self.pending: Pending | None = None
        self.pinned: str | None = None
        self.seller: tuple[int, str] | None = None
        self.lock = Lock()
        self.busy = Lock()
        self.epoch = 0
        self.current: Connection | None = None

    def revoke(self):
        with self.lock:
            self.epoch += 1
            self.current = None
            self.pending = None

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

    def check(self, epoch, grant=None, *, pending=None):
        with self.lock:
            if self.epoch != epoch:
                db.problem("本地连接已断开，已丢弃查询结果。", 409)
            if grant:
                self.current = grant
                if grant.approved:
                    self.pinned = grant.account_id
                    self.seller = grant.approved.authorize_id, grant.approved.seller_eid
                self.pending = None
            if pending:
                self.pending = pending
                self.current = None


def _target(conn, data):
    account = assist._get_account(conn, data.account_id, data.account_version)
    product = assist._get_product(conn, data.account_id, data.product_id, data.version) if isinstance(data, Item) else None
    if account["expired"] or account["blocked"] or assist._paused(conn):
        db.problem("店铺或工作台暂停、记录过期，暂不能核对。", 409)
    return account, product


def _link(conn, data):
    row = db.one(conn, "SELECT * FROM listing_links WHERE product_id=?", (data.product_id,))
    if (row["mapping_version"] if row else 0) != data.mapping_version:
        db.problem("商品关联已更新，请刷新关联后再试。", 409)
    return row


@router.get("/{account_id}/mappings")
def mappings(account_id: assist.Id):
    with assist._tx() as conn:
        assist._get_account(conn, account_id)
        return db.rows(conn, """SELECT l.* FROM listing_links l JOIN products p ON p.id=l.product_id
                              WHERE p.account_id=? ORDER BY l.mapping_version""", (account_id,))


@router.post("/mapping")
def save_mapping(data: Mapping):
    if (data.provider_product is None) != (data.provider_sku is None):
        db.problem("请同时填写闲管家商品和规格编号，或将两项都留空。", 422)
    with assist._tx(write=True) as conn:
        _target(conn, data)
        _link(conn, data)
        if data.provider_sku and db.one(conn, """
                SELECT l.product_id FROM listing_links l JOIN products p ON p.id=l.product_id
                WHERE p.account_id=? AND l.product_id<>? AND l.provider_item=? AND l.provider_sku=?""",
                (data.account_id, data.product_id, data.provider_item, data.provider_sku)):
            db.problem("该店铺已有其他规格关联这组商品和 SKU，请先检查原关联。", 409)
        # Allocate a fresh version even after removing and re-creating a link.
        conn.execute("""INSERT OR REPLACE INTO listing_links
            (product_id,version,provider_item,provider_product,provider_sku) VALUES (?,?,?,?,?)""",
            (data.product_id, data.version, data.provider_item, data.provider_product, data.provider_sku))
        return db.one(conn, "SELECT * FROM listing_links WHERE product_id=?", (data.product_id,))


@router.post("/mapping/remove")
def remove_mapping(data: LinkedItem):
    with assist._tx(write=True) as conn:
        _target(conn, data)
        if not _link(conn, data):
            db.problem("未找到该规格的关联。", 404)
        conn.execute("DELETE FROM listing_links WHERE product_id=?", (data.product_id,))
    return {"ok": True}


def _snapshot(data):
    with assist._tx() as conn:
        target = _target(conn, data)
        if isinstance(data, Lookup):
            row = _link(conn, data)
            if row and (row["version"] != data.version or any(
                    row[k] is not None and row[k] != getattr(data, k)
                    for k in ("provider_item", "provider_product", "provider_sku"))):
                db.problem("规格或编号与已存关联不一致，请重新核对关联。", 409)
        return target


def _status(reader, account, session=""):
    reasons = []
    guided = reader.app is not None
    configured = guided or xgj.configured(account["id"])
    if guided and reader.pinned not in (None, account["id"]):
        reasons.append("向导已绑定其他本地档案。切换前请停止鱼伴并重新启动向导。")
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
    identify = guided and not reasons and not grant
    if grant and grant.approved and grant.session != session:
        grant = None
        reasons.append("该店铺已在另一会话核验，请先断开连接。")
    if identify:
        reasons.append("请前往「店铺接入」识别并确认个人店铺。")
    return dict(configured=configured, ready=not reasons, connected=bool(grant),
                personal=guided, can_identify=identify,
                reasons=reasons, checked_at=grant.checked_at if grant else 0,
                expires=grant.expires if grant else 0)


@router.get("/{account_id}")
def status(account_id: assist.Id, request: Request):
    with assist._tx() as conn:
        account = assist._get_account(conn, account_id)
    return _status(request.app.state.reader, account, request.cookies.get("fish_session", ""))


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
    state = _status(reader, account, request.cookies.get("fish_session", ""))
    if isinstance(data, Identify):
        if not state["can_identify"] or not data.confirm:
            db.problem("请先核对单店向导、授权范围与档案状态。", 409)
    elif not state["ready"] or (reader.app and not isinstance(data, Lookup)):
        db.problem("暂不能联网核验，请检查档案与只读配置。", 409)
    if isinstance(data, Lookup) and not state["connected"]:
        db.problem("请先核验该店铺的只读授权。", 409)
    reader.check(epoch)
    return account, product


def _expiry(account_id, approved=None):
    expires = xgj.authorize(account_id, approved) if approved else xgj.authorize(account_id)
    if type(expires) is not int or expires <= time.time():
        db.problem("服务商授权已过期或无效，请重新核实。", 409)
    return expires


def _remote(request, data):
    reader = request.app.state.reader
    if not reader.busy.acquire(blocking=False):
        db.problem("正在核验另一笔请求，请稍后再试。", 409)
    try:
        epoch = reader.begin()
        account, _ = _guard(request, data, epoch)
        session = request.cookies.get("fish_session", "")
        approved = None
        pending = None
        if isinstance(data, Bind):
            pending = reader.pending
            if (not pending or pending.session != session or pending.ticket != data.ticket
                    or pending.profile.account_id != data.account_id
                    or pending.profile.account_version != data.account_version
                    or time.time() >= pending.until):
                db.problem("店铺确认已过期或与当前档案不一致，请重新识别。", 409)
            approved = pending.approved
        elif isinstance(data, Identify):
            candidate, expires, hint = xgj.discover(reader.app)
            _guard(request, data, epoch)
            if reader.seller not in (None, (candidate.authorize_id, candidate.seller_eid)):
                db.problem("应用对应的店铺已变化。请核实授权，使用独立档案重新启动。", 409)
            until = min(time.time() + 120, expires)
            ticket = secrets.token_hex(16)
            reader.check(epoch, pending=Pending(data, ticket, session, until, candidate))
            suffix = str(candidate.authorize_id)
            if len(suffix) <= 4 and hint == "已隐藏":
                db.problem("店铺识别信息不足，请在服务商处核对。", 409)
            return dict(ticket=ticket, nickname=hint, suffix=suffix[-4:] if len(suffix)>4 else "",
                        confirm_before=int(until), expires=expires)
        elif reader.app:
            grant = reader.get(account)
            if not grant or not grant.approved or grant.session != session:
                db.problem("当前连接已失效，请重新识别店铺。", 409)
            approved = grant.approved
        expiry = _expiry(data.account_id, approved)
        account, product = _guard(request, data, epoch)
        if not isinstance(data, Lookup):
            now = int(time.time())
            end = datetime.combine(date.fromisoformat(account["expires"]), datetime.max.time(),
                                   tzinfo=timezone(timedelta(hours=8)))
            limit = min(now + 900, expiry, int(end.timestamp()) + 1)
            if pending and time.time() >= pending.until:
                db.problem("确认已超时，请重新识别。", 409)
            reader.check(epoch, Connection(account["id"], account["version"], now, limit,
                                           approved, session if approved else ""))
            return _status(reader, account, session)
        result = (xgj.order(data.account_id, data.order_no, approved) if approved else
                  xgj.order(data.account_id, data.order_no))
        _guard(request, data, epoch)
        _expiry(data.account_id, approved)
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


@router.post("/identify")
def identify(data: Identify, request: Request):
    return _remote(request, data)


@router.post("/bind")
def bind(data: Bind, request: Request):
    return _remote(request, data)


@router.post("/connect")
def connect(data: Profile, request: Request):
    return _remote(request, data)


@router.post("/lookup")
def lookup(data: Lookup, request: Request):
    return _remote(request, data)


def _report(product, source, qty, expected, paid, payment, refund, refunded, issues, pricing=None):
    baseline = product["price"] * qty + product["shipping"]
    if pricing and pricing["calculated"] != expected:
        issues.append("订单应付与确认后的成交合计不符，请核对单价、整单优惠和运费。")
    elif not pricing and baseline != expected:
        issues.append("应付与本地标价合计不符，核对数量、优惠和整单运费。")
    if paid != expected:
        issues.append("实付与应付不一致，请核实差额。")
    if refunded:
        issues.append("存在退款金额，请核对售后记录。")
    if refunded > paid:
        issues.append("退款金额超过实付，请核实金额口径。")
    return dict(source=source, matched=not issues, qty=qty, baseline=baseline, expected=expected,
                paid=paid, payment=payment, refund=refund, refunded=refunded,
                issues=issues, checked_at=int(time.time()), pricing=pricing)


def _pricing(product, data, issues):
    if data.agreed_price is None and not data.discount and data.freight is None:
        return None
    if not data.confirmed:
        db.problem("请先确认本次成交单价、优惠和运费已与买家约定。", 422)
    unit = data.agreed_price if data.agreed_price is not None else product["price"]
    freight = data.freight if data.freight is not None else product["shipping"]
    goods = unit * data.qty - data.discount
    if goods < 0 or goods + freight > 20_000_000_000:
        db.problem("优惠不能超过商品合计，含运费的成交总额不能超过 2 亿元。", 422)
    # A shipping waiver comes out of the seller's margin. A higher shipping
    # charge never makes an otherwise underpriced item acceptable.
    net = goods - max(0, product["shipping"] - freight)
    if net < (product["floor"] or product["price"]) * data.qty:
        issues.append("优惠及运费减免后低于本地底价，未设底价时按标价保护，请人工复核。")
    if unit > product["price"]:
        issues.append("成交单价高于本地标价，请核对规格及金额。")
    return dict(unit=unit, freight=freight, discount=data.discount, calculated=goods + freight)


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
    pricing = _pricing(product, data, issues)
    return _report(product, "manual", data.qty, data.expected, data.paid, payment[data.payment],
                   refund[data.refund], data.refunded, issues, pricing)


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
