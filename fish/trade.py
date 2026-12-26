"""Local-only order simulator. Never call a delivery provider from a transaction."""

import sqlite3
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .db import audit, now, one, problem, rows, scrub, tx, uid

router = APIRouter()

_GUARD_SCHEMA = """
CREATE TABLE IF NOT EXISTS delivery_guard (
    fingerprint TEXT PRIMARY KEY NOT NULL
);
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS pools (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY NOT NULL,
    request_id TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL,
    shop_id TEXT NOT NULL REFERENCES shops(id),
    sku_id TEXT NOT NULL REFERENCES skus(id),
    sku_version INTEGER NOT NULL,
    buyer TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    amount INTEGER NOT NULL CHECK(amount > 0),
    proposed INTEGER NOT NULL DEFAULT 0,
    quote_id TEXT NOT NULL DEFAULT '',
    payment TEXT NOT NULL DEFAULT 'unpaid'
        CHECK(payment IN ('unpaid','paid','refunding','refunded','closed')),
    paid_amount INTEGER NOT NULL DEFAULT 0,
    delivery TEXT NOT NULL,
    template TEXT NOT NULL,
    pool_id TEXT NOT NULL,
    requirements TEXT NOT NULL DEFAULT '',
    tracking TEXT NOT NULL DEFAULT '',
    carrier TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','approval','held','fulfilled','uncertain','service','shipped','completed')),
    reason TEXT NOT NULL DEFAULT '',
    hold TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS orders_once_per_quote ON orders(quote_id) WHERE quote_id <> '';
CREATE INDEX IF NOT EXISTS orders_buyer ON orders(shop_id,sku_id,buyer);
CREATE INDEX IF NOT EXISTS orders_retry ON orders(hold,pool_id,payment);
CREATE TABLE IF NOT EXISTS units (
    id TEXT PRIMARY KEY NOT NULL,
    pool_id TEXT NOT NULL,
    order_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('available','reserved','used')),
    content TEXT NOT NULL,
    receipt TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK ((status='available') = (order_id=''))
);
CREATE INDEX IF NOT EXISTS units_count ON units(pool_id,status);
CREATE INDEX IF NOT EXISTS units_order ON units(order_id);
CREATE UNIQUE INDEX IF NOT EXISTS unique_stock_code ON units(content) WHERE pool_id <> '';
CREATE TABLE IF NOT EXISTS trade_events (
    id TEXT PRIMARY KEY NOT NULL,
    order_id TEXT NOT NULL REFERENCES orders(id),
    fingerprint TEXT NOT NULL,
    type TEXT NOT NULL,
    created_at TEXT NOT NULL
);
""" + _GUARD_SCHEMA

Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Money = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Shop(Payload):
    id: str | None = None
    name: Key
    enabled: bool = True


class Sku(Payload):
    id: str | None = None
    shop_id: Key
    product: Key
    name: Key
    price: Money
    floor: Money
    strategy: Literal["fixed", "steps", "ai"] = "fixed"
    steps: str = Field("", max_length=512)
    rounds: int = Field(3, ge=0, le=100, strict=True)
    ttl: int = Field(30, ge=1, le=43200, strict=True)
    discount: int = Field(0, ge=0, le=100, strict=True)
    bulk_qty: int = Field(0, ge=0, le=10000, strict=True)
    bulk_off: Money = 0
    free_shipping: bool = False
    approval: Literal["auto", "manual"] = "auto"
    delivery: Literal["text", "card", "api", "parcel", "service"]
    content: str = Field("", max_length=4000)
    pool_id: str = ""
    script: str = Field("", max_length=4000)
    version: int | None = None


class Pool(Payload):
    name: Key


class Stock(Payload):
    codes: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                max_length=1000)]] | None = Field(None, max_length=5000)
    qty: int | None = Field(None, ge=1, le=5000, strict=True)


class OrderRequest(Payload):
    sku_id: Key
    buyer: Key
    qty: int = Field(1, ge=1, le=100, strict=True)
    quote_id: str | None = None
    request_id: Key
    requirements: str = Field("", max_length=2000)


class Event(Payload):
    order_id: Key
    event_id: Key
    type: Literal["pay", "timeout", "refund", "close", "ship", "complete"]
    amount: Money | None = None
    tracking: str = Field("", max_length=80)
    carrier: str = Field("", max_length=80)


class Approval(Payload):
    version: int
    approve: bool


class Review(Payload):
    version: int
    action: Literal["pause", "resume", "confirm_delivered", "check", "refund", "complete",
                    "change", "reject_refund"]
    reason: str = Field("", max_length=1000)
    sku_id: str = ""


def _require(record, label):
    if not record:
        problem(f"{label}不存在", 404)
    return record


def _shop(db, shop_id):
    return _require(one(db, "SELECT * FROM shops WHERE id=?", (shop_id,)), "店铺")


def _sku(db, sku_id):
    return _require(one(db, "SELECT * FROM skus WHERE id=?", (sku_id,)), "商品规格")


def _order(db, order_id, version=None):
    order = _require(one(db, "SELECT * FROM orders WHERE id=?", (order_id,)), "订单")
    if version is not None and order["version"] != version:
        problem("订单已变更，请刷新后核对", 409)
    return order


def _public(order):
    # Delivery payloads belong to the authenticated detail page only.
    return {k: v for k, v in order.items() if k not in ("template", "fingerprint", "requirements")}


def available(db, pool_id):
    return one(db, "SELECT COUNT(*) AS n FROM units WHERE pool_id=? AND status='available'",
               (pool_id,))["n"]


def _stock_alerts(db, pool_id):
    """One outstanding warning per affected shop, including shared pools."""
    if not pool_id:
        return
    remaining = available(db, pool_id)
    prefix = f"low-stock:{pool_id}:"
    live = set()
    if remaining <= 2:
        name = scrub(_pool(db, pool_id)["name"])
        for shop, in db.execute("SELECT DISTINCT shop_id FROM skus WHERE pool_id=?", (pool_id,)):
            marker = prefix + shop
            live.add(marker)
            message = f"库存池「{name}」仅剩 {remaining} 件，请补货"
            current = one(db, "SELECT detail FROM notices WHERE fingerprint=? AND resolved=0", (marker,))
            if not current or current["detail"] != message:
                audit(db, shop, "低库存", message, level="warn", group=marker)
    for row in rows(db, "SELECT id,fingerprint FROM notices WHERE resolved=0 AND kind='低库存' "
                        "AND instr(fingerprint,?)=1", (prefix,)):
        if row["fingerprint"] not in live:
            db.execute("UPDATE notices SET resolved=1,updated_at=? WHERE id=?", (now(), row["id"]))


POOL_QUERY = """
    SELECT p.id, p.name, COUNT(CASE WHEN u.status='available' THEN 1 END) AS available,
           COUNT(CASE WHEN u.status='reserved' THEN 1 END) AS reserved,
           COUNT(CASE WHEN u.status='used' THEN 1 END) AS used
    FROM pools p LEFT JOIN units u ON u.pool_id=p.id
"""


def _pool(db, pool_id):
    return _require(one(db, POOL_QUERY + " WHERE p.id=? GROUP BY p.id", (pool_id,)), "库存池")


def snapshot(db):
    return {
        "shops": rows(db, "SELECT * FROM shops ORDER BY rowid"),
        "skus": rows(db, "SELECT * FROM skus ORDER BY rowid"),
        "pools": rows(db, POOL_QUERY + " GROUP BY p.id ORDER BY p.rowid"),
        "orders": [_public(o) for o in rows(db, "SELECT * FROM orders ORDER BY rowid DESC")],
    }


@router.post("/shops")
def save_shop(payload: Shop):
    with tx() as db:
        shop_id = payload.id or uid()
        if one(db, "SELECT id FROM shops WHERE name=? AND id<>?", (payload.name, shop_id)):
            problem("店铺名称已存在", 409)
        if payload.id:
            _shop(db, shop_id)
            db.execute("UPDATE shops SET name=?,enabled=? WHERE id=?",
                       (payload.name, payload.enabled, shop_id))
        else:
            db.execute("INSERT INTO shops(id,name,enabled) VALUES(?,?,?)",
                       (shop_id, payload.name, payload.enabled))
        audit(db, shop_id, "店铺", "已保存店铺配置" if payload.enabled else "已暂停店铺")
        return _shop(db, shop_id)


def _save_sku(db, payload, *, seed_id=None):
    _shop(db, payload.shop_id)
    if not 0 < payload.floor <= payload.price:
        problem("底价必须大于零且不超过售价")
    if payload.bulk_off and not payload.bulk_qty:
        problem("请设置满减所需的件数")
    if payload.strategy == "steps":
        values = payload.steps.split(",")
        if not all(s.strip().isascii() and s.strip().isdigit() for s in values):
            problem("阶梯优惠请填写以逗号分隔的整数分")
        reductions = list(map(int, values))
        if reductions != sorted(reductions) or reductions[-1] > payload.price:
            problem("每轮累计优惠需递增且不能超过售价")
    if payload.delivery == "card" and not payload.pool_id:
        problem("卡密商品必须关联库存池")
    if payload.delivery == "text" and not payload.content:
        problem("请填写固定交付内容")
    if payload.pool_id:
        _pool(db, payload.pool_id)
    sku_id = payload.id or seed_id or uid()
    if one(db, "SELECT id FROM skus WHERE shop_id=? AND product=? AND name=? AND id<>?",
           (payload.shop_id, payload.product, payload.name, sku_id)):
        problem("同一店铺的商品规格不能重名", 409)
    data = payload.model_dump(exclude={"id", "version"})
    # Column names come from the closed Sku schema, never user-supplied keys.
    if payload.id:
        original = _sku(db, sku_id)
        if original["shop_id"] != payload.shop_id:
            problem("规格不可转移到其他店铺")
        if payload.version is not None and payload.version != original["version"]:
            problem("规格已更新，请刷新后再提交", 409)
        assignments = ",".join(f"{key}=?" for key in data)
        db.execute(f"UPDATE skus SET {assignments},version=version+1 WHERE id=?",
                   (*data.values(), sku_id))
    else:
        columns = ",".join(data)
        marks = ",".join("?" for _ in data)
        db.execute(f"INSERT INTO skus(id,{columns},version) VALUES(?,{marks},1)",
                   (sku_id, *data.values()))
    return _sku(db, sku_id)


@router.post("/skus")
def save_sku(payload: Sku):
    with tx() as db:
        old_pool = _sku(db, payload.id)["pool_id"] if payload.id else ""
        result = _save_sku(db, payload)
        for key in {old_pool, result["pool_id"]}:
            _stock_alerts(db, key)
        audit(db, payload.shop_id, "商品", f"已保存商品规格，第 {result['version']} 版")
        return result


@router.post("/pools")
def create_pool(payload: Pool):
    with tx() as db:
        if one(db, "SELECT id FROM pools WHERE name=?", (payload.name,)):
            problem("库存池名称已存在", 409)
        pool_id = uid()
        db.execute("INSERT INTO pools(id,name) VALUES(?,?)", (pool_id, payload.name))
        audit(db, "", "库存", "已创建库存池")
        return _pool(db, pool_id)


def _add_stock(db, pool_id, codes):
    timestamp = now()
    if _has_guarded_codes(db, codes):
        problem("库存编码在历史交付中已使用或结果不明，整批未导入", 409)
    try:
        db.executemany("INSERT INTO units(id,pool_id,content,status,created_at) "
                       "VALUES(?,?,?,'available',?)",
                       ((uid(), pool_id, code, timestamp) for code in codes))
    except sqlite3.IntegrityError:
        problem("库存编码重复，整批未导入", 409)


@router.post("/pools/{pool_id}/stock")
def add_stock(pool_id: str, payload: Stock):
    if (payload.qty is None) == (payload.codes is None) or payload.codes == []:
        problem("请提供库存数量或一批非空卡密，二选一")
    with tx() as db:
        _pool(db, pool_id)
        codes = payload.codes or ["SIM-" + uid() for _ in range(payload.qty)]
        _add_stock(db, pool_id, codes)
        audit(db, "", "库存", f"已增加 {len(codes)} 件库存")
        _retry_stock(db, pool_id)
        _stock_alerts(db, pool_id)
        return _pool(db, pool_id)


def seed(db):
    db.executemany("INSERT INTO shops(id,name,enabled) VALUES(?,?,1)",
                   [("shop-a", "小鱼数字铺"), ("shop-b", "海风工作室")])
    for pool_id, name, qty in [("pool-month", "月卡 · 两店共享", 8),
                               ("pool-year", "年卡 · 独立", 3),
                               ("pool-parcel", "实物 · 独立", 5)]:
        db.execute("INSERT INTO pools(id,name) VALUES(?,?)", (pool_id, name))
        _add_stock(db, pool_id, [f"SIM-{pool_id[5:].upper()}-{i+1:03}" for i in range(qty)])
    fixtures = [
        ("month", "a", "设计素材会员", "月卡", 2900, 2400, "steps", "card", "pool-month", ""),
        ("year", "a", "设计素材会员", "年卡", 19900, 17000, "ai", "card", "pool-year", ""),
        ("text", "a", "摄影入门讲义", "电子版", 990, 990, "fixed", "text", "", "模拟讲义 · 第一课：构图"),
        ("api", "a", "云端渲染", "10 小时", 3900, 3300, "ai", "api", "", "模拟增加 10 小时渲染额度"),
        ("parcel", "a", "手账本", "海蓝色", 3600, 3000, "steps", "parcel", "pool-parcel", ""),
        ("service", "a", "头像定制", "单人", 8800, 7600, "ai", "service", "", "请描述风格与用途"),
        ("team", "b", "设计素材会员", "月卡", 2900, 2400, "fixed", "card", "pool-month", ""),
    ]
    for suffix, shop, product, name, price, floor, strategy, delivery, pool, content in fixtures:
        _save_sku(db, Sku(
            shop_id="shop-" + shop, product=product, name=name, price=price, floor=floor,
            strategy=strategy, steps="100,200,300" if strategy == "steps" else "",
            discount=15 if strategy != "fixed" else 0, bulk_qty=2 if suffix == "month" else 0,
            bulk_off=200 if suffix == "month" else 0, free_shipping=delivery == "parcel",
            approval="manual" if suffix == "year" else "auto", delivery=delivery, content=content,
            pool_id=pool, script=f"{product}（{name}），欢迎咨询细节。",
        ), seed_id="sku-" + suffix)


def _fingerprint(payload):
    return sha256(payload.model_dump_json().encode()).hexdigest()


def _update(db, order, **fields):
    # Only private callers supply column names. A version guards delayed UI actions.
    fields["version"] = order["version"] + 1
    fields["updated_at"] = now()
    assignments = ",".join(f"{key}=?" for key in fields)
    saved = db.execute(f"UPDATE orders SET {assignments} WHERE id=? AND version=?",
                       (*fields.values(), order["id"], order["version"]))
    if not saved.rowcount:
        problem("订单已变更，请刷新后核对", 409)
    if fields.get("status") and (fields["status"] != order["status"] or
                                 fields.get("hold", order["hold"]) != order["hold"]):
        _resolve(db, order)
    order.update(fields)


def _resolve(db, order):
    db.execute("UPDATE notices SET resolved=1,updated_at=? WHERE order_id=? AND resolved=0 "
               "AND kind IN ('改价审批','订单暂停','交付异常','服务待办','寄件待办','退款申请')",
               (now(), order["id"]))


def _log(db, order, kind, message, level="info"):
    audit(db, order["shop_id"], kind, message, order["id"], level)


def _hold(db, order, code, reason, level="warn"):
    _update(db, order, status="held", hold=code, reason=reason)
    # Operator notes may contain credentials or card codes. Don't forward them.
    _log(db, order, "订单暂停", "订单已暂停，需人工核对" if code == "manual" else reason, level)


@router.get("/orders/{order_id}")
def order_details(order_id: str):
    with tx(False) as db:
        order = _order(db, order_id)
        units = rows(db, "SELECT id,status,COALESCE(NULLIF(receipt,''),content) AS content "
                     "FROM units WHERE order_id=? ORDER BY rowid",
                     (order_id,))
        return {"order": {**_public(order), "requirements": order["requirements"]}, "units": units}


@router.post("/sim/orders")
def create_order(payload: OrderRequest):
    with tx() as db:
        previous = one(db, "SELECT * FROM orders WHERE request_id=?", (payload.request_id,))
        if previous:
            if previous["fingerprint"] != _fingerprint(payload):
                problem("下单请求编号已用于其他内容", 409)
            return _public(previous)
        if (_guarded(db, "request", payload.request_id) or
                (payload.quote_id and _guarded(db, "quote", payload.quote_id))):
            problem("历史订单可能已交付，拒绝重放旧请求或报价", 409)
        sku = _sku(db, payload.sku_id)
        if not _shop(db, sku["shop_id"])["enabled"]:
            problem("该店铺已暂停接单", 409)
        original = sku["price"] * payload.qty
        quoted = original
        if payload.quote_id:
            from .chat import validate_quote

            if one(db, "SELECT id FROM orders WHERE quote_id=?", (payload.quote_id,)):
                problem("报价已用于其他订单", 409)
            quoted = validate_quote(db, payload.quote_id, sku, payload.buyer, payload.qty)
        pending = quoted != original and sku["approval"] == "manual"
        order_id, timestamp = uid(), now()
        db.execute(
            """INSERT INTO orders(
                id,request_id,fingerprint,shop_id,sku_id,sku_version,buyer,qty,amount,
                proposed,quote_id,delivery,template,pool_id,requirements,status,reason,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (order_id, payload.request_id, _fingerprint(payload), sku["shop_id"], sku["id"],
             sku["version"], payload.buyer, payload.qty, original if pending else quoted,
             quoted if pending else 0, payload.quote_id or "", sku["delivery"], sku["content"],
             sku["pool_id"], payload.requirements, "approval" if pending else "pending",
             "改价待卖家审批" if pending else "等待付款", timestamp, timestamp),
        )
        order = _order(db, order_id)
        _log(db, order, "订单", f"已创建模拟订单，共 {payload.qty} 件")
        if pending:
            _log(db, order, "改价审批", "待卖家审批订单改价", "warn")
        elif quoted != original:
            _log(db, order, "改价", f"已按有效报价改为 {quoted} 分")
        return _public(order)


@router.post("/orders/{order_id}/quote-approval")
def quote_approval(order_id: str, payload: Approval):
    from .chat import validate_quote

    with tx() as db:
        order = _order(db, order_id, payload.version)
        if order["payment"] != "unpaid" or order["status"] != "approval":
            problem("只有待审批且尚未付款的订单可以处理改价", 409)
        price = order["amount"]
        if payload.approve:
            if not _shop(db, order["shop_id"])["enabled"]:
                problem("店铺已暂停，无法审批改价", 409)
            price = validate_quote(db, order["quote_id"], _sku(db, order["sku_id"]),
                                   order["buyer"], order["qty"])
            if price != order["proposed"]:
                problem("报价发生变化，请重新下单", 409)
        _update(db, order, proposed=0, amount=price, status="pending", reason="等待付款")
        _log(db, order, "改价", f"已批准改为 {price} 分" if payload.approve else "已拒绝改价，保留原价")
        return _public(order)


def _reserve(db, order):
    """Reserve all or none inside the same BEGIN IMMEDIATE as payment handling."""
    pool_id, qty, order_id = order["pool_id"], order["qty"], order["id"]
    existing = one(db, "SELECT COUNT(*) AS n FROM units WHERE order_id=?", (order_id,))["n"]
    if existing:
        # A paused parcel/service may already have all of its units reserved.
        intact = one(db, "SELECT COUNT(*) AS n FROM units WHERE order_id=? AND pool_id=? "
                         "AND status='reserved'", (order_id, pool_id))["n"]
        if intact != qty or existing != qty:
            _hold(db, order, "conflict", "已有出库记录与订单不一致，需人工核对", "critical")
            return False
        return True
    if pool_id:
        if available(db, pool_id) < qty:
            if order["hold"] != "stock":
                _hold(db, order, "stock", "库存不足，补货后自动复核")
            return False
        changed = db.execute(
            """UPDATE units SET order_id=?,status='reserved' WHERE status='available' AND id IN (
               SELECT id FROM units WHERE pool_id=? AND status='available' ORDER BY rowid LIMIT ?
            )""", (order_id, pool_id, qty),
        )
        if changed.rowcount != qty:
            problem("库存已变动，请重新核对", 409)
        _log(db, order, "库存", f"已锁定 {qty} 件")
        _stock_alerts(db, pool_id)
    else:
        db.executemany(
            "INSERT INTO units(id,pool_id,order_id,content,status,created_at) "
            "VALUES(?,'',?,?,'reserved',?)",
            ((uid(), order_id, "", now()) for _ in range(qty)),
        )
    return True


def _use_units(db, order, content=None):
    if content is None:
        changed = db.execute("UPDATE units SET status='used' WHERE order_id=? AND status='reserved'",
                             (order["id"],))
    else:
        changed = db.execute("UPDATE units SET status='used',receipt=? "
                             "WHERE order_id=? AND status='reserved'", (content, order["id"]))
    if changed.rowcount != order["qty"]:
        problem("交付记录不完整，操作已撤销", 409)
    if order["pool_id"]:
        _log(db, order, "库存", f"已核销 {order['qty']} 件库存")


def _digital_content(order):
    if order["delivery"] == "api":
        return f"模拟接口回执 · {order['id']} · {order['template']}"
    if order["delivery"] == "text":
        return order["template"]
    return None


def _dispatch(db, order, timeout=False, reviewed=False):
    """Fulfil from the immutable order snapshot, never today's template or another SKU."""
    if order["payment"] != "paid" or order["status"] not in ("pending", "held"):
        problem("当前订单无法进入交付流程", 409)
    if not _shop(db, order["shop_id"])["enabled"]:
        _hold(db, order, "shop", "店铺已暂停，请在恢复营业后核对")
        return
    sku = _sku(db, order["sku_id"])
    if not reviewed and (sku["shop_id"] != order["shop_id"] or
                         sku["version"] != order["sku_version"]):
        _hold(db, order, "sku", "下单后规格发生变化，请人工核对原订单", "critical")
        return
    if not _reserve(db, order):
        return
    delivery = order["delivery"]
    if delivery == "service":
        _update(db, order, status="service", hold="", reason="请核对需求并人工完成服务")
        _log(db, order, "服务待办", "定制需求待人工处理，尚未发货", "warn")
    elif delivery == "parcel":
        _update(db, order, status="pending", hold="", reason="等待模拟寄件")
        _log(db, order, "寄件待办", "已备货，等待模拟寄件", "warn")
    elif timeout:
        _update(db, order, status="uncertain", hold="receipt", reason="交付回执超时，库存已锁定，禁止重复发送")
        _log(db, order, "交付异常", order["reason"], "critical")
    else:
        _use_units(db, order, _digital_content(order))
        _update(db, order, status="fulfilled", hold="", reason="模拟交付成功")
        label = {"api": "模拟接口", "text": "固定内容", "card": "独立卡密"}[delivery]
        _log(db, order, "发货", f"{label}已交付，共 {order['qty']} 件")


def _retry_stock(db, pool_id=None):
    sql = "SELECT * FROM orders WHERE payment='paid' AND status='held' AND hold='stock'"
    args = ()
    if pool_id:
        sql += " AND pool_id=?"
        args = (pool_id,)
    for order in rows(db, sql + " ORDER BY rowid", args):
        if order["amount"] != order["paid_amount"] or order["proposed"]:
            _hold(db, order, "amount", "付款记录与订单金额冲突，需人工核对", "critical")
        elif available(db, order["pool_id"]) >= order["qty"]:
            _dispatch(db, order)


def recover(db):
    # Committed pending deliveries are either waiting for a human or for stock.
    # A receipt timeout is never evidence that the first dispatch failed.
    db.execute(_GUARD_SCHEMA)  # Also upgrade stores created before restore guards.
    _retry_stock(db)


def _digest(kind, key):
    # Namespacing keeps request, coupon and stock identities independent.
    return sha256(f"{kind}:{key}".encode()).hexdigest()


def _ensure_guard(db):
    # A pre-guard database first opened in frozen mode skips startup recovery.
    db.execute(_GUARD_SCHEMA)


def _has_guarded_codes(db, codes):
    _ensure_guard(db)
    for start in range(0, len(codes), 500):
        digests = [_digest("stock", code) for code in codes[start:start + 500]]
        marks = ",".join("?" for _ in digests)
        if one(db, f"SELECT 1 FROM delivery_guard WHERE fingerprint IN ({marks})", digests):
            return True
    return False


def _guarded(db, kind, key):
    _ensure_guard(db)
    return one(db, "SELECT 1 FROM delivery_guard WHERE fingerprint=?", (_digest(kind, key),))


def delivery_history(db):
    """Capture local evidence before restoring a possibly older, portable snapshot."""
    db.execute(_GUARD_SCHEMA)
    history = {row[0] for row in db.execute("SELECT fingerprint FROM delivery_guard")}
    for request, quote, pool, code in db.execute(
        """SELECT o.request_id, o.quote_id, u.pool_id, u.content
           FROM units u JOIN orders o ON u.order_id=o.id
           WHERE u.status='used' OR o.status='uncertain'"""
    ):
        history.add(_digest("request", request))
        if quote:
            history.add(_digest("quote", quote))
        if pool:
            history.add(_digest("stock", code))
    return history


def freeze(db, previous=()):
    # A rollback cannot make an exposed code safe. Keep hashes even when its
    # originating shop, order or pool did not exist at the snapshot timestamp.
    db.executemany("INSERT OR IGNORE INTO delivery_guard(fingerprint) VALUES(?)",
                   ((digest,) for digest in previous))
    history = {row[0] for row in db.execute("SELECT fingerprint FROM delivery_guard")}
    retired = 0
    for unit in rows(db, """SELECT u.id,u.content,u.order_id,o.request_id FROM units u
                          LEFT JOIN orders o ON u.order_id=o.id
                          WHERE u.pool_id<>'' AND u.status<>'used'
                          AND (o.status IS NULL OR o.status<>'uncertain')"""):
        if _digest("stock", unit["content"]) not in history:
            continue
        db.execute("UPDATE units SET status='used',order_id=? WHERE id=?",
                   (unit["order_id"] or "historical", unit["id"]))
        if unit["request_id"]:
            db.execute("INSERT OR IGNORE INTO delivery_guard(fingerprint) VALUES(?)",
                       (_digest("request", unit["request_id"]),))
        retired += 1
    if retired:
        audit(db, "", "库存核对", f"恢复时已隔离历史交付涉及的 {retired} 件库存", level="critical")
    for order in rows(db, "SELECT * FROM orders WHERE payment IN ('paid','unpaid') "
                          "AND status IN ('pending','approval','service','held')"):
        if _guarded(db, "request", order["request_id"]):
            _hold(db, order, "history", "历史记录显示可能已交付，禁止再次发货", "critical")
        elif order["status"] != "held" or order["hold"] == "stock":
            _hold(db, order, "restore", "备份恢复后需人工核对交易状态", "critical")


def hold_for_buyer(db, shop_id, sku_id, buyer, reason):
    targets = rows(db, "SELECT * FROM orders WHERE shop_id=? AND sku_id=? AND buyer=? "
                       "AND payment IN ('unpaid','paid') AND "
                       "(status IN ('pending','approval','service') OR hold='stock')",
                   (shop_id, sku_id, buyer))
    for order in targets:
        _hold(db, order, "manual", reason or "会话存在争议，请人工确认")
    return len(targets)


def _pay(db, order, event):
    if order["payment"] == "paid":
        # Different providers may report the same payment with different event IDs.
        if event.amount is not None and event.amount != order["paid_amount"]:
            problem("已记录付款，新的付款金额不一致", 409)
        return
    if order["payment"] != "unpaid":
        problem("退款或关闭后的订单不能付款", 409)
    if event.type == "timeout" and order["delivery"] not in ("text", "card", "api"):
        problem("仅支持对自动交付订单模拟回执丢失")
    amount = order["amount"] if event.amount is None else event.amount
    _update(db, order, payment="paid", paid_amount=amount)
    _log(db, order, "付款", f"已收到模拟付款 {amount} 分")
    if order["proposed"] or amount != order["amount"]:
        _hold(db, order, "amount", "改价未完成或实付金额不符，需人工核对", "critical")
    elif order["status"] != "held":
        _dispatch(db, order, timeout=event.type == "timeout")


def _require_paid(order):
    if order["payment"] != "paid":
        problem("该操作要求订单已付款且无退款争议", 409)


def _ship(db, order, event):
    _require_paid(order)
    if order["delivery"] != "parcel" or order["status"] != "pending":
        problem("只能为待寄出的实物订单填写运单", 409)
    if not _shop(db, order["shop_id"])["enabled"]:
        problem("该店铺已暂停发货", 409)
    tracking = event.tracking or "SIM-" + uid()[:14].upper()
    carrier = event.carrier or "模拟快递"
    if one(db, "SELECT id FROM orders WHERE tracking=? AND carrier=?", (tracking, carrier)):
        problem("运单已关联其他订单", 409)
    _use_units(db, order, f"{carrier} · {tracking}")
    _update(db, order, status="shipped", carrier=carrier, tracking=tracking, reason="已模拟寄件")
    _log(db, order, "发货", "实物已模拟寄件，运单已记录")


def _complete(db, order, manual=False, reason=""):
    _require_paid(order)
    if order["status"] == "service" and manual:
        _use_units(db, order, reason or "卖家已确认服务完成")
        _log(db, order, "服务交付", "卖家确认定制服务已交付")
    elif order["status"] not in ("fulfilled", "shipped"):
        problem("仅允许完成已交付的订单，定制服务需人工确认", 409)
    _update(db, order, status="completed", reason="模拟交易已完成")
    _log(db, order, "订单", "模拟交易已完成")


def _request_refund(db, order):
    if order["payment"] in ("refunding", "refunded"):
        return
    if order["payment"] == "unpaid":
        # An out-of-order refund is not proof of payment. Hold the order before
        # any delayed payment can trigger automatic fulfilment.
        _resolve(db, order)
        _update(db, order, payment="refunding", status="held", hold="early_refund",
                reason="先收到退款申请，尚未确认付款。确认将关闭订单，拒绝后需核对。")
        _log(db, order, "退款申请", "退款先于付款到达，已拦截后续交付", "critical")
        return
    _require_paid(order)
    _resolve(db, order)
    # Preserve the delivery stage, particularly an uncertain receipt.
    _update(db, order, payment="refunding", reason="已暂停交付，等待人工处理退款")
    _log(db, order, "退款申请", "退款申请待处理，交付已暂停", "critical")


def _refund(db, order, reject):
    if order["payment"] != "refunding":
        problem("该订单没有待处理的退款申请", 409)
    _resolve(db, order)
    if order["hold"] == "early_refund":
        if reject:
            _update(db, order, payment="unpaid")
            _hold(db, order, "manual", "已拒绝提前退款，仍需核实付款情况", "critical")
        else:
            _update(db, order, payment="closed", status="completed", hold="", proposed=0,
                    reason="确认提前退款申请，关闭未付款订单")
            _log(db, order, "退款", "未付款订单已关闭，无模拟资金退还")
        return
    if reject:
        _update(db, order, payment="paid", reason="已拒绝模拟退款")
        _log(db, order, "退款", "已人工拒绝模拟退款")
        if order["status"] == "uncertain":
            _update(db, order, reason="交付回执仍未核实，禁止重复发送")
            _log(db, order, "交付异常", order["reason"], "critical")
        elif order["status"] in ("pending", "service", "held"):
            _hold(db, order, "manual", "退款争议已处理，请核对后手动恢复")
        return

    # Unacknowledged dispatches must never put an exposed code back into circulation.
    if order["status"] == "uncertain":
        _use_units(db, order)
    else:
        released = db.execute(
            "UPDATE units SET status='available',order_id='' WHERE order_id=? "
            "AND status='reserved' AND pool_id<>''", (order["id"],)
        )
        if released.rowcount:
            _log(db, order, "库存", f"已释放未交付库存 {released.rowcount} 件")
        db.execute("DELETE FROM units WHERE order_id=? AND pool_id='' AND status='reserved'",
                   (order["id"],))
    _update(db, order, payment="refunded", proposed=0, hold="", status="completed",
            reason="模拟退款已完成")
    _log(db, order, "退款", "模拟退款已完成，已交付及回执不明的库存不回库")
    if order["pool_id"]:
        _retry_stock(db, order["pool_id"])
        _stock_alerts(db, order["pool_id"])


@router.post("/sim/events")
def receive_event(payload: Event):
    with tx() as db:
        seen = one(db, "SELECT fingerprint FROM trade_events WHERE id=?", (payload.event_id,))
        digest = _fingerprint(payload)
        if seen:
            if seen["fingerprint"] != digest:
                problem("事件编号与已处理的内容不一致", 409)
            return _public(_order(db, payload.order_id))
        order = _order(db, payload.order_id)
        if payload.type in ("pay", "timeout"):
            _pay(db, order, payload)
        elif payload.type == "refund":
            _request_refund(db, order)
        elif payload.type == "close":
            if order["payment"] != "unpaid":
                problem("仅未付款订单可直接关闭", 409)
            _update(db, order, payment="closed", proposed=0, hold="", status="completed",
                    reason="已关闭未付款订单")
            _log(db, order, "订单", "已关闭未付款订单")
        elif payload.type == "ship":
            _ship(db, order, payload)
        elif payload.type == "complete":
            _complete(db, order)
        db.execute("INSERT INTO trade_events(id,order_id,fingerprint,type,created_at) VALUES(?,?,?,?,?)",
                   (payload.event_id, order["id"], digest, payload.type, now()))
        return _public(order)


def _resume(db, order):
    if order["status"] != "held":
        problem("只能恢复已暂停订单，未确认送达的订单禁止重发", 409)
    if _guarded(db, "request", order["request_id"]):
        problem("历史记录显示可能已交付，不能重复发货", 409)
    if not _shop(db, order["shop_id"])["enabled"]:
        problem("请先恢复店铺营业", 409)
    if order["payment"] == "paid":
        if order["paid_amount"] != order["amount"]:
            problem("实付金额与订单不符，请处理退款，不能直接交付", 409)
        if order["proposed"]:
            _update(db, order, proposed=0)
            _log(db, order, "改价", "已按原价付款，卖家核对后撤销改价")
        _dispatch(db, order, reviewed=True)
    elif order["payment"] == "unpaid":
        if order["proposed"]:
            _update(db, order, status="approval", hold="", reason="改价待卖家审批")
            _log(db, order, "改价审批", "待卖家审批订单改价", "warn")
        else:
            _update(db, order, status="pending", hold="", reason="等待付款")
    else:
        problem("退款或关闭的订单不能恢复", 409)
    _log(db, order, "订单复核", "卖家已核对订单并请求恢复")


def _change(db, order, payload):
    if order["payment"] != "unpaid":
        problem("付款后不可变更规格，请先处理原订单", 409)
    if _guarded(db, "request", order["request_id"]):
        problem("历史记录显示可能已交付，不能更换规格", 409)
    sku = _sku(db, payload.sku_id or order["sku_id"])
    if sku["shop_id"] != order["shop_id"]:
        problem("不能将订单转移至其他店铺", 409)
    # Keep quote_id as a spent reference. Never transfer that price to a new SKU.
    _update(db, order, sku_id=sku["id"], sku_version=sku["version"],
            amount=sku["price"] * order["qty"], proposed=0, template=sku["content"],
            pool_id=sku["pool_id"], delivery=sku["delivery"], requirements="")
    _hold(db, order, "change", "规格调整待人工核对，原报价已作废")


@router.post("/orders/{order_id}/review")
def review(order_id: str, payload: Review):
    with tx() as db:
        order = _order(db, order_id, payload.version)
        action = payload.action
        if action == "check":
            if order["status"] == "uncertain":
                _log(db, order, "交付核对", "仍缺少交付回执，等待人工确认，未重发")
            elif order["hold"] == "stock" and order["payment"] == "paid":
                _retry_stock(db, order["pool_id"])
                return _public(_order(db, order_id))
            else:
                _log(db, order, "交付核对", "已核对本地订单记录，未触发新交付")
        elif action in ("refund", "reject_refund"):
            _refund(db, order, action == "reject_refund")
        elif order["payment"] in ("closed", "refunded", "refunding"):
            problem("退款中或已结束的订单不可执行此操作", 409)
        elif action == "pause":
            if order["status"] not in ("pending", "approval", "service", "held"):
                problem("当前订单无法暂停", 409)
            _hold(db, order, "manual", scrub(payload.reason) or "已手动暂停，等待人工核对")
        elif action == "resume":
            _resume(db, order)
        elif action == "change":
            _change(db, order, payload)
        elif action == "confirm_delivered":
            _require_paid(order)
            if order["status"] != "uncertain":
                problem("该订单无需核对交付回执", 409)
            _use_units(db, order, _digital_content(order))
            _update(db, order, status="fulfilled", hold="", reason="人工核实已送达")
            _log(db, order, "发货", "卖家核实已送达，保留首次交付记录，未重复发送")
        elif action == "complete":
            _complete(db, order, manual=True, reason=payload.reason)
        return _public(order)
