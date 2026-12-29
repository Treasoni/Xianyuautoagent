"""Verified order instructions for an independently authorized, seller-scoped adapter.

The caller holds one assist transaction. No platform writes, external URLs, buyer
names, raw order references or chat contents are handled by this module.
"""
import time
from typing import Literal

from . import assist, db, duty_stock, readonly

SCHEMA = """
CREATE TABLE IF NOT EXISTS fulfillment_settings (
    product_id TEXT PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, binding TEXT NOT NULL,
    mapping_version INTEGER NOT NULL, permit TEXT UNIQUE NOT NULL,
    price_mode TEXT NOT NULL, delivery_mode TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS fulfillment_pause AFTER UPDATE OF paused ON controls WHEN NEW.paused=1
BEGIN
    UPDATE fulfillment_settings SET price_mode='off', delivery_mode='off', revision=revision+1
    WHERE price_mode<>'off' OR delivery_mode<>'off';
END;
-- Order and unit tombstones survive deleting/recreating products or accounts.
CREATE TABLE IF NOT EXISTS fulfillment_tasks (
    id TEXT PRIMARY KEY, order_key TEXT NOT NULL, operation TEXT NOT NULL,
    account_id TEXT NOT NULL, product_id TEXT NOT NULL, permit TEXT NOT NULL,
    thread_key TEXT NOT NULL, qty INTEGER NOT NULL, delivery TEXT NOT NULL,
    shipping INTEGER NOT NULL, due INTEGER NOT NULL, target INTEGER NOT NULL,
    checked_at INTEGER NOT NULL, approved_at INTEGER NOT NULL DEFAULT 0,
    issued_at INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL, reason TEXT NOT NULL, delivery_id TEXT UNIQUE,
    UNIQUE(order_key,operation)
);
CREATE INDEX IF NOT EXISTS fulfillment_by_product ON fulfillment_tasks(product_id,status);
CREATE TABLE IF NOT EXISTS fulfillment_quotes (
    message_id TEXT PRIMARY KEY NOT NULL, order_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS fulfillment_units (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES fulfillment_tasks(id),
    piece INTEGER NOT NULL, status TEXT NOT NULL, checked_at INTEGER NOT NULL,
    UNIQUE(task_id,piece)
);
"""
Mode = Literal["off", "approval", "auto"]
APPROVAL_SECONDS = 120
FRESH_SECONDS = 60

# Each profile owns a separate secret. A fresh permit is also required after
# changing the SKU, listing, rule, seller profile or either mode.
_SCOPE = """
 SELECT p.id AS product_id, p.delivery, r.sku, r.binding, f.permit,
        l.provider_item, l.provider_product, l.provider_sku, f.price_mode, f.delivery_mode
 FROM products p JOIN accounts a ON a.id=p.account_id
 JOIN listing_links l ON l.product_id=p.id AND l.version=p.version
 JOIN duty_rules r ON r.account_id=a.id AND r.product_id=p.id
      AND r.account_version=a.version AND r.version=p.version
 JOIN fulfillment_settings f ON f.product_id=p.id AND f.binding=r.binding
      AND f.mapping_version=l.mapping_version
 WHERE a.id=? AND r.sku IS NOT NULL AND r.auto_delivery=0
   AND l.provider_sku IS NOT NULL AND l.provider_product IS NOT NULL
   AND (f.price_mode<>'off' OR f.delivery_mode<>'off')
"""


class Settings(readonly.LinkedItem):
    revision: int
    rule_revision: int
    price_mode: Mode
    delivery_mode: Mode


class Decision(readonly.Item):
    id: assist.Id
    revision: int
    decision: Literal["approve", "reject"]
    target: readonly.CENT
    verified: bool


def catalog(conn, account_id):
    return db.rows(conn, _SCOPE + " ORDER BY r.sku", (account_id,))


def _settings(conn, product_id):
    return db.one(conn, "SELECT * FROM fulfillment_settings WHERE product_id=?", (product_id,))


def _mapping(conn, product_id):
    return db.one(conn, "SELECT * FROM listing_links WHERE product_id=?", (product_id,))


def _view(conn, task, *, operator=False):
    result = {key: task[key] for key in (
        "id", "operation", "status", "qty", "shipping", "due", "target", "delivery", "reason",
        "revision", "checked_at", "approved_at", "issued_at")}
    keys = "piece,status" if operator else "id,piece,status"
    result["units"] = db.rows(conn, f"SELECT {keys} FROM fulfillment_units WHERE task_id=? ORDER BY piece", (task["id"],))
    return result


def panel(conn, account_id, product_id):
    product = assist._get_product(conn, account_id, product_id)
    link = _mapping(conn, product_id)
    config = _settings(conn, product_id)
    scope = db.one(conn, _SCOPE + " AND p.id=?", (account_id, product_id))
    tasks = db.rows(conn, """SELECT * FROM fulfillment_tasks WHERE account_id=? AND product_id=?
        ORDER BY status='approval' DESC,status IN ('pending','unknown','approved') DESC,rowid DESC LIMIT 40""",
                    (account_id, product_id))
    valid = link and link["version"] == product["version"] and link["provider_sku"] and link["provider_product"]
    return dict(mapping=link if valid else None, revision=config["revision"] if config else 0,
                price_mode=scope["price_mode"] if scope else "off",
                delivery_mode=scope["delivery_mode"] if scope else "off",
                stale=bool(config and not scope and (config["price_mode"] != "off" or config["delivery_mode"] != "off")),
                tasks=[dict(_view(conn, t, operator=True), current=bool(scope and t["permit"] == scope["permit"]))
                       for t in tasks])


def configure(conn, data, ready):
    _, product = readonly._target(conn, data)
    previous = _settings(conn, data.product_id)
    if data.revision != (previous["revision"] if previous else 0):
        db.problem("交易设置已变化，请刷新。", 409)
    rule = db.one(conn, "SELECT * FROM duty_rules WHERE account_id=? AND product_id=?",
                  (data.account_id, data.product_id))
    enabled = data.price_mode != "off" or data.delivery_mode != "off"
    if enabled:
        if not ready:
            db.problem("请先为此档案配置独立的订单接入密钥。", 409)
        if (not rule or not rule["sku"] or rule["account_version"] != data.account_version
                or rule["version"] != data.version or rule["revision"] != data.rule_revision
                or rule["auto_delivery"]):
            db.problem("请先关闭旧版自动交付，并保存包含规格代号的最新值守规则。", 409)
        link = readonly._link(conn, data)
        if not link or link["version"] != data.version or not link["provider_sku"] or not link["provider_product"]:
            db.problem("请先核对商品关联，补齐平台商品、渠道商品和 SKU 编号。", 409)
        if data.price_mode != "off" and (not product["floor"] or product["floor"] >= product["price"]):
            db.problem("请先为规格设置低于售价的底价。", 409)
        if data.delivery_mode != "off":
            stock = duty_stock.summary(conn, product["id"])
            if (product["delivery"] == "text" and not stock["has_text"]
                    or product["delivery"] == "card" and not stock["available"]):
                db.problem("请先保存固定交付文字或导入可用卡密。", 409)
    conn.execute("""INSERT INTO fulfillment_settings VALUES(?,?,?,?,?,?,?) ON CONFLICT(product_id)
        DO UPDATE SET revision=excluded.revision,binding=excluded.binding,mapping_version=excluded.mapping_version,
        permit=excluded.permit,price_mode=excluded.price_mode,delivery_mode=excluded.delivery_mode""",
                 (data.product_id, data.revision + 1, rule["binding"] if rule else "", data.mapping_version,
                  db.uid(), data.price_mode, data.delivery_mode))
    return {"ok": True}


def _change(conn, task, status, reason, **changes):
    changes.update(status=status, reason=reason, revision=task["revision"] + 1)
    # Keys are internal column names only, never adapter input.
    conn.execute("UPDATE fulfillment_tasks SET " + ",".join(key+"=?" for key in changes) + " WHERE id=?",
                 (*changes.values(), task["id"]))
    task.update(changes)


def decide(conn, data):
    _, product = readonly._target(conn, data)
    task = db.one(conn, """SELECT * FROM fulfillment_tasks WHERE id=? AND account_id=? AND product_id=?""",
                  (data.id, data.account_id, data.product_id))
    if not task or task["status"] not in ("approval", "approved") or task["revision"] != data.revision:
        db.problem("审批记录已更新或指令已交给渠道，请刷新核对。", 409)
    if data.decision == "reject":
        _change(conn, task, "held", "卖家已停止处理，请在平台人工核对。")
        return {"ok": True}
    if not data.verified or task["status"] != "approval":
        db.problem("请在授权程序核对同一笔订单、买家、规格及金额。", 409)
    if not db.one(conn, _SCOPE+" AND f.permit=?", (data.account_id, task["permit"])):
        db.problem("关联或授权已变化，请转人工核对。", 409)
    if task["operation"] == "price":
        floor = (product["floor"] or product["price"]) * task["qty"] + product["shipping"]
        if not floor <= data.target < task["due"]:
            db.problem("审批总价须含运费、不低于底价且低于当前应付。", 422)
    if task["target"] and data.target != task["target"]:
        db.problem("金额与已确认的报价或付款不一致。", 409)
    _change(conn, task, "approved", "等待渠道重新核单。请勿手动重复操作。", target=data.target,
            approved_at=int(time.time()))
    return {"ok": True}


def _fresh(checked_at, now):
    if not 0 <= now - checked_at < FRESH_SECONDS:
        db.problem("请由订单接入程序重新查询最新状态。", 409)


def _review(data, product, session, quote, price, delivery):
    if not data.single_sku:
        return "多规格订单需要人工处理。"
    if data.refund != "none" or data.refunded or data.shipping != product["shipping"]:
        return "存在退款或运费不一致。"
    if session and (session["human"] or session["pending_id"] or session["qty"] != data.qty
                    or session["binding"] != data.binding):
        return "会话接管、回执未明或规格已变化。"
    retail = product["price"] * data.qty + data.shipping
    floor = (product["floor"] or product["price"]) * data.qty + data.shipping
    if data.operation == "price":
        if data.status != "unpaid" or data.paid or data.paid_at or delivery:
            return "仅未付款且尚未交付的订单允许改价。"
        if retail != data.due or floor >= retail:
            return "应付金额与原价不符或没有让价空间。"
        if quote and (not floor <= quote < retail or session["quoted_at"] > data.checked_at):
            return "确认报价不在允许范围内或晚于核查。"
    else:
        if data.status != "awaiting_dispatch" or not 0 < data.paid_at <= data.checked_at or data.paid != data.due:
            return "未核实已付、实付金额与待发货状态。"
        if price:
            if price["status"] != "done" or price["issued_at"] > data.paid_at:
                return "改价回执未确认或改价晚于付款。"
            expected = price["target"]
        else:
            if quote and session["quoted_at"] > data.paid_at:
                return "报价晚于付款。"
            expected = quote or retail
        if data.paid != expected or data.paid < floor:
            return "实付金额与报价、底价或标价不符。"
    return ""


def _state(task):
    # Never return a payload, even when the original response was interrupted.
    return dict(action="status", id=task["id"], status=task["status"], reason=task["reason"])


def _bind_quote(conn, session, quote, order_key):
    """One acknowledged offer can fund only one distinct basket, including concurrent lookups."""
    bound = db.one(conn, "SELECT message_id FROM fulfillment_quotes WHERE order_key=?", (order_key,))
    if not quote:
        return not bound
    offer = db.one(conn, """SELECT id FROM duty_messages WHERE thread_id=? AND status='sent' AND is_quote=1
                             ORDER BY rowid DESC LIMIT 1""", (session["id"],))
    if not offer:
        return False
    if bound:
        return bound["message_id"] == offer["id"]
    return conn.execute("INSERT OR IGNORE INTO fulfillment_quotes VALUES (?,?)",
                        (offer["id"], order_key)).rowcount == 1


def _issue(conn, task, product, now):
    if task["operation"] == "price":
        result = dict(action="reprice", total=task["target"])
        count, payload = 1, []
    else:
        allocation = duty_stock.reserve(conn, product, task["order_key"], task["qty"], "", channel=True)
        if allocation["action"] != "deliver":
            _change(conn, task, "held", allocation["reason"])
            return _state(task)
        task["delivery_id"] = allocation["id"]
        count, payload = task["qty"], allocation["contents"]
        result = dict(action="deliver", delivery=product["delivery"])
    instructions = []
    for index in range(count):
        unit = db.uid()
        conn.execute("INSERT INTO fulfillment_units VALUES (?,?,?,?,?)",
                     (unit, task["id"], index + 1, "pending", now))
        part = dict(id=unit, piece=index + 1)
        if payload:
            part["content"] = payload[index if product["delivery"] == "card" else 0]
        instructions.append(part)
    _change(conn, task, "pending", "指令已分配，等待渠道回执。", delivery_id=task["delivery_id"], issued_at=now,
            checked_at=task["checked_at"])
    deadline = task["checked_at"] + FRESH_SECONDS
    if task["approved_at"]:
        deadline = min(deadline, task["approved_at"] + APPROVAL_SECONDS)
    return dict(result, id=task["id"], units=instructions, expires_at=deadline)


def inspect_order(conn, account_id, data, order_key, thread_key, session, quote):
    now = int(time.time())
    _fresh(data.checked_at, now)
    grant = db.one(conn, _SCOPE + " AND f.permit=?", (account_id, data.permit))
    if (not grant or data.account_id != account_id or any(grant[k] != getattr(data, k) for k in
            ("sku", "binding", "product_id", "provider_item", "provider_product", "provider_sku"))):
        db.problem("店铺、商品或 SKU 与订单授权不一致。", 409)
    mode = grant[data.operation + "_mode"]
    expected_capability = "reprice" if data.operation == "price" else grant["delivery"]
    if mode == "off" or data.capability != expected_capability:
        db.problem("未启用当前操作或渠道不具备对应能力。", 409)
    product = assist._get_product(conn, account_id, data.product_id)
    previous = db.rows(conn, "SELECT * FROM fulfillment_tasks WHERE order_key=?", (order_key,))
    if any((t["account_id"], t["product_id"], t["permit"], t["thread_key"], t["qty"]) !=
           (account_id, data.product_id, data.permit, thread_key, data.qty) for t in previous):
        db.problem("该订单已有不同的关联，请人工核对。", 409)
    tasks = {t["operation"]: t for t in previous}
    task = tasks.get(data.operation)
    if task and task["status"] not in ("approval", "approved"):
        return _state(task)
    if db.one(conn, "SELECT 1 FROM duty_deliveries WHERE order_key=?", (order_key,)):
        db.problem("该订单已有交付记录，禁止重复操作。", 409)
    if task and data.checked_at < task["checked_at"]:
        db.problem("订单核验已更新，请重新查询。", 409)
    reason = _review(data, product, session, quote, tasks.get("price"), tasks.get("delivery"))
    if not reason and data.qty > duty_stock.remaining(conn, product):
        reason = "已扣除历史交付占用，商品剩余库存不足。"
    if (not reason and grant["delivery_mode"] != "off" and product["delivery"] == "card"
            and data.qty > duty_stock.summary(conn, product["id"])["available"]):
        reason = "可用兑换码不足。"
    target = (quote or 0) if data.operation == "price" else data.due
    if not task:
        key = db.uid()
        conn.execute("""INSERT INTO fulfillment_tasks
            (id,order_key,operation,account_id,product_id,permit,thread_key,qty,delivery,shipping,due,target,
             checked_at,status,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'approval','请在授权程序核对订单，再决定是否批准。')""",
                     (key, order_key, data.operation, account_id, product["id"], data.permit, thread_key,
                      data.qty, product["delivery"], data.shipping, data.due, target, data.checked_at))
        task = db.one(conn, "SELECT * FROM fulfillment_tasks WHERE id=?", (key,))
    elif task["due"] != data.due or target and target != task["target"]:
        reason = "金额或报价已变化，请转人工处理。"
    # After the repricing receipt, the revised order amount is authoritative.
    # Until then an approval is scoped to the exact, unexpired offer event.
    needs_quote = data.operation == "price" or (
        not tasks.get("price") and data.due < product["price"] * data.qty + data.shipping)
    if not reason and needs_quote and not _bind_quote(conn, session, quote, order_key):
        reason = "原报价已过期、变化或已绑定其他订单，请重新核对。"
    if reason:
        _change(conn, task, "held", reason)
        return _state(task)
    # Without a confirmed quote from this exact adapter thread, web-only
    # negotiations always need a seller to verify the buyer and enter a price.
    if task["status"] == "approved":
        if not 0 <= now - task["approved_at"] < APPROVAL_SECONDS:
            _change(conn, task, "approval", "审批已超时，请重新核对。", approved_at=0)
            return _state(task)
        if data.checked_at <= task["approved_at"]:
            db.problem("审批后须重新查单，请在下一秒重新查询。", 409)
    elif mode == "approval" or data.operation == "price" and not quote:
        return _state(task)
    task["checked_at"] = data.checked_at
    return _issue(conn, task, product, now)


def query(conn, account_id, order_key):
    rows = db.rows(conn, "SELECT * FROM fulfillment_tasks WHERE account_id=? AND order_key=? ORDER BY rowid",
                   (account_id, order_key))
    return [_view(conn, task) for task in rows]


def acknowledge(conn, account_id, order_key, data):
    task = db.one(conn, """SELECT t.* FROM fulfillment_tasks t JOIN fulfillment_units u
        ON u.task_id=t.id WHERE t.order_key=? AND t.account_id=? AND u.id=?""", (order_key, account_id, data.id))
    if not task:
        db.problem("未找到对应分件记录。", 404)
    unit = db.one(conn, "SELECT * FROM fulfillment_units WHERE id=?", (data.id,))
    if data.outcome == "done" and data.result_total != task["target"]:
        db.problem("渠道实查总额不符，请人工核对。", 409)
    if unit["status"] == data.outcome:
        if data.outcome == "unknown" and data.checked_at > unit["checked_at"]:
            _fresh(data.checked_at, int(time.time()))
            conn.execute("UPDATE fulfillment_units SET checked_at=? WHERE id=?", (data.checked_at, data.id))
        return _state(task)
    _fresh(data.checked_at, int(time.time()))
    if (unit["status"] not in ("pending", "unknown") or data.checked_at < unit["checked_at"]
            or unit["status"] == "unknown" and (not data.reconciled or data.checked_at <= unit["checked_at"])):
        db.problem("回执冲突或缺少平台复查，请人工核对。", 409)
    conn.execute("UPDATE fulfillment_units SET status=?,checked_at=? WHERE id=?",
                 (data.outcome, data.checked_at, data.id))
    statuses = {r[0] for r in conn.execute("SELECT status FROM fulfillment_units WHERE task_id=?", (task["id"],))}
    if statuses == {"done"}:
        status, reason = "done", "全部操作已获渠道成功回执。"
    elif "unknown" in statuses:
        status, reason = "unknown", "回执不明，只可查证，不可重新发出。"
    elif "pending" in statuses:
        status, reason = "pending", "仍有分件在等待回执。"
    else:
        status, reason = "failed", "存在失败记录，已保留占用，请人工核对。"
    _change(conn, task, status, reason)
    if task["delivery_id"] and status in ("done", "failed"):
        duty_stock.ack(conn, account_id, task["delivery_id"], status == "done")
    return _state(task)
