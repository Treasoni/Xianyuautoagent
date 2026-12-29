"""Local integration for separately authorized message and fulfilment adapters.

The GUI cannot submit live events. An adapter gets an action at most once, then
must acknowledge it. A lost response is *not* permission to send another copy.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field, TypeAdapter

from . import assist, db, duty_match, duty_rules, duty_stock, fulfillment, live_reply, readonly

router = APIRouter()
SCHEMA = """
CREATE TABLE IF NOT EXISTS duty_shared (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    account_version INTEGER NOT NULL, revision INTEGER NOT NULL, keywords TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS duty_rules (
    product_id TEXT PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    account_version INTEGER NOT NULL, version INTEGER NOT NULL, revision INTEGER NOT NULL,
    sku TEXT, binding TEXT NOT NULL UNIQUE, enabled INTEGER NOT NULL, auto_delivery INTEGER NOT NULL,
    policy TEXT NOT NULL, UNIQUE(account_id,sku)
);
CREATE TABLE IF NOT EXISTS duty_threads (
    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    thread_key TEXT NOT NULL, product_id TEXT NOT NULL, binding TEXT NOT NULL, qty INTEGER NOT NULL,
    history TEXT, confirmed_at INTEGER, quoted_at INTEGER, turns INTEGER NOT NULL DEFAULT 0,
    human INTEGER NOT NULL DEFAULT 0, pending_id TEXT, reason TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(account_id,thread_key)
);
CREATE TABLE IF NOT EXISTS duty_messages (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES duty_threads(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL, next_history TEXT,
    is_quote INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS duty_pause AFTER UPDATE OF paused ON controls WHEN NEW.paused=1
BEGIN
    UPDATE duty_rules SET enabled=0,auto_delivery=0,revision=revision+1
        WHERE enabled=1 OR auto_delivery=1;
END;
"""
# Opaque external references only, supplied by the trusted local adapter.
Ref = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")]
Sku = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
Question = Annotated[str, Field(min_length=1, max_length=500)]
Revision = Annotated[int, Field(ge=0, le=2**53 - 1)]
_KEYWORDS = TypeAdapter(duty_rules.KeywordList)
SESSION_SECONDS = 30 * 60


def init(root: Path):
    with closing(sqlite3.connect(root / "assist.db")) as conn:
        conn.executescript(SCHEMA + "\n" + duty_stock.SCHEMA + "\n" + fulfillment.SCHEMA)


def _env(account_id, payment):
    return ("FISH_PAY_" if payment else "FISH_DUTY_") + account_id.upper()


def _credential(account_id, payment):
    name = _env(account_id, payment)
    value = os.environ.get(name, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", value):
        return ""
    # A connector must not inherit another store's or another role's rights.
    if any(k != name and k.startswith(("FISH_PAY_", "FISH_DUTY_")) and v == value
           for k, v in os.environ.items()):
        return ""
    return value


def authenticate(request: Request):
    """Authenticate before parsing the request. Browser sessions never qualify."""
    path = re.fullmatch(r"/api/bridge/([a-f0-9]{32})/(messages|reply-ack|takeover|orders|delivery-ack|catalog|"
                        r"trade-catalog|trade-check|trade-status|trade-ack)", request.url.path)
    if (not path or request.method != "POST" or not request.client
            or request.client.host not in {"127.0.0.1", "::1"}
            or any(h in request.headers for h in ("origin", "cookie", "sec-fetch-site", "forwarded", "x-forwarded-for"))
            or request.url.query or len(request.headers.getlist("authorization")) != 1):
        return False
    account_id, operation = path.groups()
    for payment in (False, True):
        pay_only = operation in ("orders", "delivery-ack") or operation.startswith("trade-")
        if operation != "catalog" and payment != pay_only:
            continue
        key = _credential(account_id, payment)
        supplied = request.headers["authorization"]
        if key and supplied.isascii() and secrets.compare_digest("Bearer " + key, supplied):
            request.state.payment_scope = payment
            return True
    return False


class Shared(readonly.Profile):
    revision: Revision
    keywords: duty_rules.KeywordList


class Rule(readonly.Item):
    revision: Revision
    shared_revision: Revision | None = None
    sku: str = Field(pattern=r"^[a-zA-Z0-9_-]{0,48}$")
    enabled: bool
    auto_delivery: bool
    policy: duty_rules.Policy
    delivery_text: str = Field(default="", max_length=500)
    codes: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=200)


class Prior(assist.Payload):
    rounds: int = Field(ge=0, le=6)
    total: readonly.CENT | None
    welcome_sent: bool


class Preview(readonly.Item):
    policy: duty_rules.Policy
    shared_revision: Revision | None = None
    qty: int = Field(ge=1, le=100)
    messages: list[Question] = Field(min_length=1, max_length=20)
    prior: Prior | None = None


class Handoff(readonly.Profile):
    id: assist.Id
    updated_at: str = Field(min_length=1, max_length=50)
    human: bool


def shared_keywords(conn, account_id, account_version) -> tuple[int, list[duty_rules.Keyword]]:
    row = db.one(conn, """SELECT s.revision,s.keywords FROM duty_shared s
        JOIN accounts a ON a.id=s.account_id AND a.version=s.account_version
        WHERE s.account_id=? AND s.account_version=?""", (account_id, account_version))
    return (row["revision"], _KEYWORDS.validate_json(row["keywords"])) if row else (0, [])


def _reviewed(conn, data, *, enable=False):
    revision, keywords = shared_keywords(conn, data.account_id, data.account_version)
    if ((data.shared_revision is not None and data.shared_revision != revision)
            or (enable and keywords and data.shared_revision is None)):
        db.problem("通用关键词已变化，请刷新并核对后重试。", 409)
    return revision, keywords


@router.post("/duty/shared")
def save_shared(data: Shared):
    for keyword in data.keywords:
        if not live_reply.safe_text(keyword.word) or (keyword.reply and not live_reply._public(keyword.reply)):
            db.problem("通用关键词只可填写公开内容，请移除隐私信息、价格和交易承诺。", 422)
    contents = _KEYWORDS.dump_json(data.keywords).decode()
    with assist._tx(write=True) as conn:
        readonly._target(conn, data)
        old = db.one(conn, "SELECT * FROM duty_shared WHERE account_id=?", (data.account_id,))
        if data.revision != (old["revision"] if old else 0):
            db.problem("通用关键词已更新，请刷新后重新核对。", 409)
        if (not old and not data.keywords) or (old and old["account_version"] == data.account_version
                                               and old["keywords"] == contents):
            return {"ok": True}
        # Keep the revision even after clearing the list so a stale tab cannot
        # silently overwrite a newer library. Delivery permissions are separate.
        conn.execute("""INSERT INTO duty_shared(account_id,account_version,revision,keywords)
                     VALUES (?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
                     account_version=excluded.account_version, revision=excluded.revision,
                     keywords=excluded.keywords""", (data.account_id, data.account_version,
                     data.revision + 1, contents))
        conn.execute("""UPDATE duty_rules SET enabled=0,revision=revision+1
                     WHERE account_id=? AND enabled=1""", (data.account_id,))
    return {"ok": True}


@router.get("/duty/{account_id}")
def overview(account_id: assist.Id):
    with assist._tx() as conn:
        account = assist._get_account(conn, account_id)
        saved = db.one(conn, "SELECT * FROM duty_shared WHERE account_id=?", (account_id,))
        shared = dict(revision=0, keywords=[], stale=False)
        if saved:
            shared.update(revision=saved["revision"], keywords=json.loads(saved["keywords"]),
                          stale=saved["account_version"] != account["version"])
        rules = db.rows(conn, """SELECT r.product_id,r.sku,r.revision,r.enabled,r.auto_delivery,r.policy,
                         (r.account_version<>? OR r.version<>p.version) AS stale
                         FROM duty_rules r JOIN products p ON p.id=r.product_id WHERE r.account_id=?""",
                        (account["version"], account_id))
        for rule in rules:
            rule["policy"] = json.loads(rule["policy"])
            rule["sku"] = rule["sku"] or ""
            for flag in ("enabled", "auto_delivery", "stale"):
                rule[flag] = bool(rule[flag])
            rule.update(duty_stock.summary(conn, rule["product_id"]))
        sessions = db.rows(conn, """SELECT id,product_id,human,turns,pending_id IS NOT NULL AS pending,reason,updated_at
                         FROM duty_threads WHERE account_id=? ORDER BY human DESC,pending DESC,updated_at DESC LIMIT 50""", (account_id,))
        for session in sessions:
            for flag in ("human", "pending"):
                session[flag] = bool(session[flag])
        return dict(ready=bool(_credential(account_id, False)), env=_env(account_id, False),
                    delivery_ready=bool(_credential(account_id, True)), delivery_env=_env(account_id, True),
                    shared=shared, rules=rules, sessions=sessions, deliveries=duty_stock.recent(conn, account_id))


@router.post("/duty/rules")
def save_rule(data: Rule):
    _check_model(data.policy)
    with assist._tx(write=True) as conn:
        account, product = readonly._target(conn, data)
        _reviewed(conn, data, enable=data.enabled)
        old = db.one(conn, "SELECT revision,sku FROM duty_rules WHERE product_id=?", (data.product_id,))
        if data.revision != (old["revision"] if old else 0):
            db.problem("规则已更新，请刷新后再保存。", 409)
        if (data.enabled or data.auto_delivery) and not data.sku:
            db.problem("请先绑定接入程序使用的唯一规格代号。", 422)
        if (data.enabled and not _credential(account["id"], False)
                or data.auto_delivery and not _credential(account["id"], True)):
            db.problem("请为当前档案配置独立的接入密钥。", 409)
        if data.sku:
            assist._check_text(data.sku)
        if old and old["sku"] and old["sku"] != data.sku and duty_stock.has_data(conn, data.product_id):
            db.problem("已有交付资料，不能更换规格代号。请为新商品单独建规格。", 409)
        duty_stock.save(conn, product, data.delivery_text, data.codes, data.auto_delivery)
        conn.execute("""INSERT INTO duty_rules VALUES (?,?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(product_id) DO UPDATE SET account_version=excluded.account_version,
                      version=excluded.version,revision=excluded.revision,sku=excluded.sku,
                      binding=excluded.binding,enabled=excluded.enabled,auto_delivery=excluded.auto_delivery,
                      policy=excluded.policy""",
                     (data.product_id, data.account_id, data.account_version, data.version,
                      data.revision + 1, data.sku or None, db.uid(), data.enabled, data.auto_delivery,
                      data.policy.model_dump_json()))
    return {"ok": True}


def _check_model(policy):
    if policy.model and not duty_match.valid_model(policy.model):
        db.problem("请填写有效的本机模型名，留空可关闭语义匹配。", 422)


def _decide(product, policy, text, qty, history):
    if policy._shared and live_reply.risky_question(text):
        return duty_rules._result(history or dict(rounds=0, total=None, welcome_sent=False),
                                  "handoff", "风险核对", "请人工核实消息和商品说明。")
    result = duty_rules.decide(product, policy, text, qty, history)
    # Only ambiguous, otherwise safe enquiries reach a model. It can never set
    # a price, compose output text, unmute a keyword or trigger a delivery.
    if policy.model and policy.keywords and result["intent"] in ("欢迎语", "未匹配"):
        index = duty_match.select_keyword(policy.model, text, [k.word for k in policy.keywords])
        if index is not None:
            reply = policy.keywords[index].reply
            result.update(action="reply" if reply else "silent", reply=reply,
                          intent="语义匹配", reason="本机模型匹配了已有关键词。",
                          history=history or dict(rounds=0, total=None, welcome_sent=False))
    return result


@router.post("/duty/preview")
def preview(data: Preview):
    _check_model(data.policy)
    with assist._tx() as conn:
        _, product = readonly._target(conn, data)
        revision, data.policy._shared = _reviewed(conn, data)
    # Client-supplied history is used exclusively for stateless previews.
    history = data.prior.model_dump() if data.prior else None
    messages = data.messages[-1:] if history else data.messages
    if data.policy.model and len(messages) > 1:
        db.problem("启用本机模型时请逐条试聊。", 422)
    for text in messages:
        result = _decide(product, data.policy, text, data.qty, history)
        if result["action"] == "handoff":
            break
        if result["action"] == "reply":
            history = result["history"]
    with assist._tx() as conn:
        readonly._target(conn, data)
        if shared_keywords(conn, data.account_id, data.account_version)[0] != revision:
            db.problem("通用关键词已更新，请重置试聊。", 409)
    return result


def _active(conn, account_id):
    account = assist._get_account(conn, account_id)
    if account["expired"] or account["blocked"] or assist._paused(conn):
        db.problem("档案或值守不可用。", 409)
    return account


@router.post("/bridge/{account_id}/catalog")
def catalog(account_id: assist.Id, request: Request):
    """Issue current bindings only for rules enabled for this adapter."""
    with assist._tx() as conn:
        account = _active(conn, account_id)
        return db.rows(conn, """SELECT r.sku,r.binding FROM duty_rules r JOIN products p ON p.id=r.product_id
            WHERE r.account_id=? AND r.account_version=? AND r.version=p.version AND
            CASE WHEN ? THEN r.auto_delivery ELSE r.enabled END=1 ORDER BY r.sku""",
                       (account_id, account["version"], request.state.payment_scope))


class Thread(assist.Payload):
    thread: Ref


class Event(Thread):
    sku: Sku
    binding: assist.Id
    qty: int = Field(ge=1, le=100)


class Message(Event):
    event_id: Ref
    text: Question
    sent_at: int


class Receipt(assist.Payload):
    id: assist.Id
    ok: bool


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()


def _resolve(conn, account_id, data, *, payment=False):
    account = _active(conn, account_id)
    rule = db.one(conn, "SELECT * FROM duty_rules WHERE account_id=? AND sku=? AND binding=?",
                  (account_id, data.sku, data.binding))
    if (not rule or rule["account_version"] != account["version"]
            or not rule["auto_delivery" if payment else "enabled"]):
        db.problem("规则停用或绑定已变更，请核对当前规格。", 409)
    product = assist._get_product(conn, account_id, rule["product_id"], rule["version"])
    session = db.one(conn, "SELECT * FROM duty_threads WHERE account_id=? AND thread_key=?",
                     (account_id, _key(data.thread)))
    return rule, product, session


def _history(session, event, now):
    if (session and session["binding"] == event.binding and session["qty"] == event.qty
            and session["confirmed_at"] and 0 <= now - session["confirmed_at"] <= SESSION_SECONDS):
        state = json.loads(session["history"])
        if not session["quoted_at"] or not 0 <= now - session["quoted_at"] <= SESSION_SECONDS:
            state.update(total=None, rounds=0)
        return state
    return None


def _duplicate(conn, event):
    row = db.one(conn, "SELECT id,status FROM duty_messages WHERE event_key=?", (event,))
    return dict(action="duplicate", **row) if row else None


@router.post("/bridge/{account_id}/messages")
def message(account_id: assist.Id, data: Message):
    event = _key(account_id, data.thread, data.event_id)
    with assist._tx() as conn:
        rule, product, session = _resolve(conn, account_id, data)
        revision, shared = shared_keywords(conn, account_id, rule["account_version"])
        if previous := _duplicate(conn, event):
            return previous
        now = int(time.time())
        if not -10 <= now - data.sent_at <= 300:
            db.problem("咨询已过期或设备时间异常，请人工核对。", 409)
        if session and session["pending_id"]:
            # No new proposal while the last one's effect is unknown.
            db.problem("上一条回复尚无回执，暂不能继续。", 409)
    history = _history(session, data, now)
    if session and session["human"]:
        result = dict(action="handoff", reason="会话已由人工接管。")
    else:
        policy = duty_rules.Policy.model_validate_json(rule["policy"])
        policy._shared = shared
        result = _decide(product, policy, data.text, data.qty, history)
    with assist._tx(write=True) as conn:
        _, _, current = _resolve(conn, account_id, data)
        if shared_keywords(conn, account_id, rule["account_version"])[0] != revision:
            db.problem("通用关键词已更新，请重新核对消息。", 409)
        if previous := _duplicate(conn, event):
            return previous
        if current != session or _history(current, data, int(time.time())) != history:
            db.problem("会话已变化，请重新核对咨询。", 409)
        action = result["action"]
        ticket = db.uid()
        thread_id = session["id"] if session else db.uid()
        pending = action == "reply"
        # Never move an old quote onto another SKU or basket size.
        conn.execute("""INSERT INTO duty_threads
            (id,account_id,thread_key,product_id,binding,qty,history,confirmed_at,turns,human,pending_id,reason,updated_at)
            VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            product_id=excluded.product_id,binding=excluded.binding,qty=excluded.qty,history=excluded.history,
            confirmed_at=excluded.confirmed_at,turns=turns+1,human=excluded.human,pending_id=excluded.pending_id,
            reason=excluded.reason,updated_at=excluded.updated_at""",
            (thread_id, account_id, _key(data.thread), product["id"], data.binding, data.qty,
             json.dumps(history) if history else None, session["confirmed_at"] if history else None,
             action == "handoff", ticket if pending else None,
             "已生成回复，等待渠道回执。" if pending else result["reason"], db.now()))
        conn.execute("INSERT INTO duty_messages VALUES (?,?,?,?,?,?,?)",
                     (ticket, thread_id, event, "pending" if pending else action,
                      json.dumps(result["history"]) if pending else None, result.get("total") is not None, now))
        response = dict(action=action, id=ticket)
        if pending:
            response.update(reply=result["reply"], total=result["total"])
        return response


@router.post("/bridge/{account_id}/reply-ack")
def reply_ack(account_id: assist.Id, data: Receipt):
    with assist._tx(write=True) as conn:
        row = db.one(conn, """SELECT m.*,t.pending_id,t.human FROM duty_messages m
                      JOIN duty_threads t ON t.id=m.thread_id WHERE t.account_id=? AND m.id=?""",
                     (account_id, data.id))
        if not row:
            db.problem("未找到本次回复。", 404)
        status = "sent" if data.ok else "failed"
        if row["status"] == status:
            return {"ok": True}
        if row["status"] != "pending" or row["pending_id"] != data.id:
            db.problem("回执与已确认结果冲突。", 409)
        human = not data.ok or row["human"]
        detail = ("发送失败，请人工核对。" if not data.ok else
                  "已接管，上一条回复已送达。" if human else "渠道已确认回复。")
        when = int(time.time())
        conn.execute("""UPDATE duty_threads SET history=?,confirmed_at=?,pending_id=NULL,
                      quoted_at=CASE WHEN ? THEN ? ELSE quoted_at END,
                      human=?,reason=?,updated_at=? WHERE id=?""",
                     (row["next_history"] if data.ok else None, when if data.ok else None,
                      row["is_quote"], when if data.ok else None,
                      human, detail, db.now(), row["thread_id"]))
        conn.execute("UPDATE duty_messages SET status=?,next_history=NULL WHERE id=?", (status, data.id))
    return {"ok": True}


def _switch(conn, row, human):
    if not row:
        db.problem("未找到该会话。", 404)
    if row["pending_id"] and not human:
        db.problem("请先核对渠道回执。", 409)
    reason = "已转人工，暂停此会话自动回复和交付。" if human else "已恢复，下次咨询重新报价。"
    conn.execute("""UPDATE duty_threads SET human=?,history=NULL,confirmed_at=NULL,quoted_at=NULL,reason=?,updated_at=?
                  WHERE id=?""", (human, reason, db.now(), row["id"]))
    return {"ok": True}


@router.post("/duty/handoff")
def handoff(data: Handoff):
    with assist._tx(write=True) as conn:
        readonly._target(conn, data)
        row = db.one(conn, "SELECT * FROM duty_threads WHERE account_id=? AND id=?",
                     (data.account_id, data.id))
        if row and not data.human and data.updated_at != row["updated_at"]:
            db.problem("会话已变化，请刷新后重新核对。", 409)
        return _switch(conn, row, data.human)


@router.post("/bridge/{account_id}/takeover")
def takeover(account_id: assist.Id, data: Thread):
    """Manual replies reported by a connector must also silence new threads."""
    with assist._tx(write=True) as conn:
        _active(conn, account_id)
        key = _key(data.thread)
        conn.execute("""INSERT INTO duty_threads
            (id,account_id,thread_key,product_id,binding,qty,human,reason,updated_at)
            VALUES (?,?,?,'','',1,1,'',?) ON CONFLICT(account_id,thread_key) DO NOTHING""",
            (db.uid(), account_id, key, db.now()))
        row = db.one(conn, "SELECT * FROM duty_threads WHERE account_id=? AND thread_key=?", (account_id, key))
        return _switch(conn, row, True)


class Order(Event):
    # Only the separate order adapter can attest to a fresh authoritative lookup.
    order_ref: Ref
    checked_at: int
    paid_at: int
    status: Literal["awaiting_dispatch", "unpaid", "closed", "shipped", "unknown"]
    paid: readonly.CENT
    shipping: readonly.CENT
    refund: Literal["none", "pending", "done", "unknown"]
    refunded: readonly.CENT
    single_sku: bool


def _review_order(product, data, session, now):
    if not data.single_sku:
        return "多规格订单需要人工核对。"
    if (data.status != "awaiting_dispatch" or not 0 < data.paid_at <= data.checked_at
            or data.paid <= 0 or data.refund != "none" or data.refunded):
        return "付款、待发货或售后状态未通过核对。"
    if session and (session["human"] or session["pending_id"]):
        return "会话已由人工接管或回复回执未明。"
    history = _history(session, data, now)
    if session and (session["binding"] != data.binding or session["qty"] != data.qty):
        return "会话中的规格、数量或规则已变化。"
    quote = history.get("total") if history else None
    if quote and session["quoted_at"] > data.paid_at:
        return "报价晚于付款，请人工核对。"
    expected = quote or product["price"] * data.qty + product["shipping"]
    if (data.shipping != product["shipping"] or expected != data.paid
            or data.paid - data.shipping < (product["floor"] or product["price"]) * data.qty):
        return "实付、报价或运费不一致。"
    return ""


@router.post("/bridge/{account_id}/orders")
def order(account_id: assist.Id, data: Order):
    with assist._tx(write=True) as conn:
        _, product, session = _resolve(conn, account_id, data, payment=True)
        if db.one(conn, "SELECT 1 FROM fulfillment_tasks WHERE order_key=?", (_key(data.order_ref),)):
            db.problem("该订单已进入分件流程，请查询原指令。", 409)
        now = int(time.time())
        if not -10 <= now - data.checked_at <= 60:
            db.problem("请由订单接入程序重新查询最新状态。", 409)
        if data.status == "unpaid" and data.refund == "none" and not data.refunded and not data.paid:
            return {"action": "wait"}
        reason = _review_order(product, data, session, now)
        # Adapter supplies a stable, globally unique order reference independent
        # of editable shop aliases, rule versions, delivery type and local IDs.
        return duty_stock.reserve(conn, product, _key(data.order_ref), data.qty, reason)


@router.post("/bridge/{account_id}/delivery-ack")
def delivery_ack(account_id: assist.Id, data: Receipt):
    with assist._tx(write=True) as conn:
        if db.one(conn, "SELECT 1 FROM fulfillment_tasks WHERE account_id=? AND delivery_id=?",
                  (account_id, data.id)):
            db.problem("请逐件核实交易回执。", 409)
        return duty_stock.ack(conn, account_id, data.id, data.ok)


class TradeCheck(Order):
    account_id: assist.Id
    product_id: assist.Id
    permit: assist.Id
    provider_item: readonly.ChannelId
    provider_product: readonly.ChannelId
    provider_sku: readonly.ChannelId
    operation: Literal["price", "delivery"]
    capability: Literal["reprice", "text", "card", "api", "parcel", "service"]
    due: readonly.CENT


class TradeQuery(assist.Payload):
    order_ref: Ref


class TradeAck(TradeQuery):
    id: assist.Id
    checked_at: int
    outcome: Literal["done", "failed", "unknown"]
    result_total: readonly.CENT | None = None
    reconciled: bool = False


@router.get("/duty/fulfillment/{account_id}/{product_id}")
def trade_panel(account_id: assist.Id, product_id: assist.Id):
    with assist._tx() as conn:
        return fulfillment.panel(conn, account_id, product_id)


@router.post("/duty/fulfillment/settings")
def trade_settings(data: fulfillment.Settings):
    with assist._tx(write=True) as conn:
        return fulfillment.configure(conn, data, bool(_credential(data.account_id, True)))


@router.post("/duty/fulfillment/decision")
def trade_decision(data: fulfillment.Decision):
    with assist._tx(write=True) as conn:
        return fulfillment.decide(conn, data)


@router.post("/bridge/{account_id}/trade-catalog")
def trade_catalog(account_id: assist.Id):
    with assist._tx() as conn:
        _active(conn, account_id)
        return fulfillment.catalog(conn, account_id)


@router.post("/bridge/{account_id}/trade-check")
def trade_check(account_id: assist.Id, data: TradeCheck):
    with assist._tx(write=True) as conn:
        _active(conn, account_id)
        thread = _key(data.thread)
        session = db.one(conn, "SELECT * FROM duty_threads WHERE account_id=? AND thread_key=?",
                         (account_id, thread))
        history = _history(session, data, int(time.time()))
        quote = history.get("total") if history else None
        return fulfillment.inspect_order(conn, account_id, data, _key(data.order_ref), thread, session, quote)


@router.post("/bridge/{account_id}/trade-status")
def trade_status(account_id: assist.Id, data: TradeQuery):
    with assist._tx() as conn:
        assist._get_account(conn, account_id)
        return fulfillment.query(conn, account_id, _key(data.order_ref))


@router.post("/bridge/{account_id}/trade-ack")
def trade_ack(account_id: assist.Id, data: TradeAck):
    with assist._tx(write=True) as conn:
        assist._get_account(conn, account_id)
        return fulfillment.acknowledge(conn, account_id, _key(data.order_ref), data)
