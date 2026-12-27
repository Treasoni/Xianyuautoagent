"""Conversation simulator. An intake transaction precedes any model I/O.

The final transaction verifies the conversation version again, so an operator can
take over while a provider is still computing a response.
"""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import assist, chat_models as models
from .chat_rules import dispatch_answer, intents, offer_quote, product_answer, validate_quote
from .db import audit, frozen, now, one, problem, rows, scrub, tx, uid

__all__ = ["SCHEMA", "router", "snapshot", "validate_quote", "recover", "retry_pending"]
router = APIRouter()
router.include_router(models.router)

SCHEMA = models.SCHEMA + """
CREATE TABLE conversations(
    id TEXT PRIMARY KEY, shop_id TEXT NOT NULL REFERENCES shops(id),
    sku_id TEXT NOT NULL REFERENCES skus(id), buyer TEXT NOT NULL,
    version INTEGER NOT NULL, human INTEGER NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(shop_id, sku_id, buyer)
);
CREATE TABLE quotes(
    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
    sku_id TEXT NOT NULL REFERENCES skus(id), sku_version INTEGER NOT NULL,
    qty INTEGER NOT NULL, price INTEGER NOT NULL, expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL, round_no INTEGER NOT NULL
);
CREATE INDEX quotes_conversation ON quotes(conversation_id, sku_version, qty);
CREATE TABLE messages(
    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL, content TEXT NOT NULL, experts TEXT NOT NULL, created_at TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX messages_conversation ON messages(conversation_id);
CREATE TABLE chat_receipts(
    id TEXT PRIMARY KEY, shop_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    conversation_id TEXT NOT NULL REFERENCES conversations(id), version INTEGER NOT NULL,
    sku_version INTEGER NOT NULL, qty INTEGER NOT NULL, experts TEXT NOT NULL,
    bindings TEXT NOT NULL, partial TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'running', next_at INTEGER NOT NULL DEFAULT 0,
    response TEXT NOT NULL DEFAULT '', UNIQUE(shop_id, request_id)
);
CREATE INDEX retries_due ON chat_receipts(status, next_at);
"""


def snapshot(db):
    data = {name: rows(db, f"SELECT * FROM {name} ORDER BY rowid DESC")
            for name in ("messages", "usage")}
    data["quotes"] = rows(db, """SELECT q.*, EXISTS (
        SELECT 1 FROM orders WHERE quote_id=q.id AND quote_id<>''
    ) AS used FROM quotes q ORDER BY q.rowid DESC""")
    data["models"] = rows(db, f"SELECT {models.PUBLIC_FIELDS} FROM models ORDER BY created_at DESC")
    data["conversations"] = rows(db, """SELECT c.* FROM conversations c ORDER BY
        (SELECT max(rowid) FROM messages WHERE conversation_id=c.id) DESC""")
    return data


Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=1500)


class Incoming(Reply):
    shop_id: Key
    sku_id: Key
    buyer: Key
    qty: int = Field(default=1, ge=1, le=100, strict=True)
    message_id: Key


class Handoff(BaseModel):
    human: bool


def _conversation(db, cid):
    conv = one(db, "SELECT * FROM conversations WHERE id=?", (cid,))
    if not conv:
        problem("会话不存在", 404)
    return conv


def _message(db, cid, role, text, experts="", source=""):
    key = uid()
    db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?)",
               (key, cid, role, text, experts, now(), source))
    return key


def _history(db, cid):
    return rows(db, """SELECT role,content,experts FROM messages
        WHERE conversation_id=? ORDER BY rowid DESC LIMIT 12""", (cid,))[::-1]


def _set_human(db, conv, human):
    db.execute("UPDATE conversations SET human=?,version=version+1 WHERE id=?",
               (int(human), conv["id"]))
    db.execute("""UPDATE chat_receipts SET status='cancelled',partial='{}'
        WHERE conversation_id=? AND status='retry'""", (conv["id"],))


@router.post("/conversations/{cid}/handoff")
def handoff(cid: str, data: Handoff):
    with tx() as db:
        conv = _conversation(db, cid)
        _set_human(db, conv, data.human)
        action = "人工接管" if data.human else "恢复自动回复"
        audit(db, conv["shop_id"], "会话切换", f"会话 {cid[-6:]} · {action} · 订单状态不变")
        return _conversation(db, cid)


@router.post("/conversations/{cid}/reply")
def human_reply(cid: str, data: Reply):
    with tx() as db:
        conv = _conversation(db, cid)
        if not conv["human"]:
            problem("请先接管会话", 409)
        key = _message(db, cid, "human", scrub(data.text), source="人工")
        audit(db, conv["shop_id"], "人工回复", f"会话 {cid[-6:]} · 已回复")
        return one(db, "SELECT * FROM messages WHERE id=?", (key,))


def _profiles(db, shop_id, experts):
    return {expert: models.selected(db, shop_id, expert) for expert in experts}


def _bindings(profiles):
    # A queued retry must not silently change providers after an operator edit.
    return json.dumps({key: (value["id"], value["created_at"]) if value else None
                       for key, value in profiles.items()}, sort_keys=True)


def _result(conv, **kwargs):
    return {"conversation_id": conv["id"], "human": conv["human"], "reply": "",
            "experts": "", "quote_id": "", "pending": False, **kwargs}


def _finish(db, key, result, status="done"):
    db.execute("UPDATE chat_receipts SET status=?,response=?,partial='{}' WHERE id=?",
               (status, json.dumps(result, ensure_ascii=False), key))
    return result


def _refer(db, conv, key, reason):
    _set_human(db, conv, True)
    audit(db, conv["shop_id"], "待人工处理", f"会话 {conv['id'][-6:]} · {reason}", level="warn")
    return _finish(db, key, _result(conv, human=1, reason=reason))


@router.post("/sim/messages")
def simulate(data: Incoming):
    from .trade import hold_for_buyer

    fingerprint = hashlib.sha256(data.model_dump_json().encode()).hexdigest()
    with tx() as db:
        duplicate = one(db, "SELECT * FROM chat_receipts WHERE shop_id=? AND request_id=?",
                        (data.shop_id, data.message_id))
        if duplicate:
            if duplicate["fingerprint"] != fingerprint:
                problem("该消息编号已用于其他内容", 409)
            if duplicate["response"]:
                return json.loads(duplicate["response"])
            return _result(_conversation(db, duplicate["conversation_id"]),
                           pending=duplicate["status"] in ("retry", "running"))
        sku = one(db, """SELECT k.* FROM skus k JOIN shops s ON k.shop_id=s.id
            WHERE k.id=? AND s.id=? AND s.enabled=1""", (data.sku_id, data.shop_id))
        if not sku:
            problem("商品不属于该店铺，或店铺已停用", 409)
        db.execute("""INSERT INTO conversations VALUES (?,?,?,?,1,0,?)
            ON CONFLICT(shop_id,sku_id,buyer) DO UPDATE SET version=version+1""",
                   (uid(), data.shop_id, data.sku_id, data.buyer, now()))
        conv = one(db, "SELECT * FROM conversations WHERE shop_id=? AND sku_id=? AND buyer=?",
                   (data.shop_id, data.sku_id, data.buyer))
        cid = conv["id"]
        text = scrub(data.text)
        experts, reason = intents(text, _history(db, cid))
        key = _message(db, cid, "buyer", text, source="模拟买家")
        bindings = _bindings(_profiles(db, data.shop_id, experts))
        db.execute("""INSERT INTO chat_receipts
            (id,shop_id,request_id,fingerprint,conversation_id,version,sku_version,qty,experts,bindings)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
                   (key, data.shop_id, data.message_id, fingerprint, cid, conv["version"],
                    sku["version"], data.qty, ",".join(experts), bindings))
        audit(db, data.shop_id, "收到消息", f"会话 {cid[-6:]} · 商品规格 {sku['id'][-6:]}")
        if reason:
            if reason in {"买家申请退款", "买家要求换规格"}:
                hold_for_buyer(db, data.shop_id, data.sku_id, data.buyer, reason)
            return _refer(db, conv, key, reason)
        if conv["human"]:
            return _finish(db, key, _result(conv))
    return _run(key)


def _context(db, conv, sku, qty):
    # Never provide buyer/account identifiers, SKU floor, internal rules or delivery contents.
    history = _history(db, conv["id"])
    return {
        "商品": scrub(sku["product"]), "规格": scrub(sku["name"]),
        "商品说明": scrub(sku["script"])[:500], "数量": qty, "标价分": sku["price"],
        "对话": [{"角色": item["role"], "内容": scrub(item["content"])[:500]} for item in history],
    }


def _current(db, job):
    conv = _conversation(db, job["conversation_id"])
    sku = one(db, """SELECT k.* FROM skus k JOIN shops s ON k.shop_id=s.id
        WHERE k.id=? AND s.id=? AND s.enabled=1""", (conv["sku_id"], conv["shop_id"]))
    profiles = _profiles(db, job["shop_id"], job["experts"].split(","))
    valid = (not frozen(db) and not assist.is_paused() and not conv["human"] and conv["version"] == job["version"]
             and sku and sku["version"] == job["sku_version"] and _bindings(profiles) == job["bindings"])
    return conv, sku, profiles, valid


def _run(key):
    with tx() as db:
        job = one(db, "SELECT * FROM chat_receipts WHERE id=? AND status='running'", (key,))
        if not job:
            return {"reply": "", "cancelled": True}
        conv, sku, profiles, valid = _current(db, job)
        if not valid:
            return _finish(db, key, _result(conv, cancelled=True), "cancelled")
        context = _context(db, conv, sku, job["qty"])
        previous = json.loads(job["partial"])
        calls = {k: p for k, p in profiles.items() if p and k not in previous}
        if not calls:
            return _deliver(db, job, conv, sku, profiles, previous)

    # Network I/O must not hold a write lock or block a handoff.
    with ThreadPoolExecutor(max_workers=len(calls), thread_name_prefix="expert") as workers:
        tasks = {k: workers.submit(models.invoke, p, k, context, receipt=key) for k, p in calls.items()}
        results = {k: task.result() for k, task in tasks.items()}
    with tx() as db:
        if not one(db, "SELECT 1 FROM chat_receipts WHERE id=? AND status='running'", (key,)):
            return _result(conv, cancelled=True)
        for expert, result in results.items():
            models.record(db, conv["shop_id"], expert, profiles[expert], result, conv["id"])
        conv, sku, profiles, valid = _current(db, job)
        if not valid:
            audit(db, conv["shop_id"], "回复取消", f"会话 {conv['id'][-6:]} · 接管或配置已变更")
            return _finish(db, key, _result(conv, cancelled=True), "cancelled")
        failures = [r for r in results.values() if r.error]
        for expert, result in results.items():
            if not result.error:
                previous[expert] = {"answer": result.answer, "cents": result.cents}
        if failures:
            reason = failures[0].error
            if not job["next_at"] and all(r.retry for r in failures):
                db.execute("UPDATE chat_receipts SET status='retry',next_at=?,partial=? WHERE id=?",
                           (int(time.time()) + 30, json.dumps(previous), key))
                audit(db, conv["shop_id"], "模型待重试", f"会话 {conv['id'][-6:]} · {reason}")
                return _result(conv, pending=True, reason=reason)
            return _refer(db, conv, key, reason)
        return _deliver(db, job, conv, sku, profiles, previous)


def _deliver(db, job, conv, sku, profiles, advice):
    cid, qty = conv["id"], job["qty"]
    text = one(db, "SELECT content FROM messages WHERE id=?", (job["id"],))["content"]
    parts, labels, sources = [], [], []
    quote = None
    for expert, profile in profiles.items():
        labels.append(models.EXPERTS[expert] + "专家")
        source = models.source(profile)
        sources.append(source)
        answer = advice.get(expert, {}).get("answer", "")
        if answer:
            parts.append(answer)
        if expert == "price":
            quote, description = offer_quote(db, conv, sku, qty, text, advice.get(expert, {}).get("cents"))
            parts.append(description)
        elif expert == "delivery":
            parts.append(dispatch_answer(db, conv, sku, qty, text))
        elif expert == "after" and not answer:
            parts.append("可以说明一下遇到的问题，卖家会根据对应订单为您核实。")
        elif expert == "risk" and not answer:
            parts.append("请通过平台完成交易，不要提供密码、验证码或私下转账。")
        elif not answer and expert in {"product", "service"}:
            parts.append(product_answer(sku, text))
        audit(db, conv["shop_id"], "专家处理", f"会话 {cid[-6:]} · {labels[-1]} · {source}")
    experts = "、".join(labels)
    source = "、".join(dict.fromkeys(sources))
    reply = " ".join(dict.fromkeys(parts))
    _message(db, cid, "assistant", reply, experts, source)
    audit(db, conv["shop_id"], "AI 回复", f"会话 {cid[-6:]} · {experts} · {source} · 已回复")
    result = _result(conv, reply=reply, experts=experts, source=source)
    if quote:
        result.update(quote_id=quote["id"], price=quote["price"], expires_at=quote["expires_at"])
    return _finish(db, job["id"], result)


def retry_pending():
    """Claim at most one due job. Recheck all preconditions before network I/O."""
    with tx() as db:
        if frozen(db) or assist.is_paused():
            return
        job = one(db, """SELECT id FROM chat_receipts WHERE status='retry' AND next_at<=?
            ORDER BY next_at LIMIT 1""", (int(time.time()),))
        if not job:
            return
        db.execute("UPDATE chat_receipts SET status='running' WHERE id=?", (job["id"],))
    _run(job["id"])


def recover(db):
    """Never replay a model request from another process or a restored backup."""
    for job in rows(db, "SELECT * FROM chat_receipts WHERE status IN ('running','retry')"):
        conv = _conversation(db, job["conversation_id"])
        if not conv["human"] and job["version"] == conv["version"]:
            _refer(db, conv, job["id"], "启动时发现未完成的回复，请核对后继续")
        else:
            _finish(db, job["id"], _result(conv, cancelled=True), "cancelled")
