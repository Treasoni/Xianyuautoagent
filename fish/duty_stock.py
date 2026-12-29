"""Local fulfillment ledger. The caller holds assist._tx(write=True) for each change.

Only the first reservation returns the payload. Commit before handing it to the
authorized channel. A missing or negative receipt never makes it safe to resend.
"""
import hashlib
import re
import unicodedata

from . import db


SCHEMA = """
CREATE TABLE IF NOT EXISTS duty_texts (
    product_id TEXT PRIMARY KEY NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS duty_cards (
    digest TEXT PRIMARY KEY NOT NULL,
    product_id TEXT REFERENCES products(id) ON DELETE CASCADE,
    content TEXT,
    CHECK ((product_id IS NULL) = (content IS NULL))
);
CREATE INDEX IF NOT EXISTS duty_cards_product ON duty_cards(product_id);
-- No cascading foreign keys here. Deleting a profile must not unlock an order.
CREATE TABLE IF NOT EXISTS duty_deliveries (
    id TEXT PRIMARY KEY NOT NULL,
    order_key TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','sent','failed','review')),
    qty INTEGER NOT NULL CHECK (qty > 0),
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS duty_orders_account ON duty_deliveries(account_id);
CREATE INDEX IF NOT EXISTS duty_orders_product ON duty_deliveries(product_id);
"""

_CREDENTIAL = re.compile(
    r"-----BEGIN[^-]*PRIVATE KEY|(?:^|[^\w])(?:sk-|gh[pousr]_|github_pat_)|"
    r"bearer\s+\S|(?:cookie|authorization|token|api[_-]?key|secret|sessionid|_m_h5_tk|"
    r"password|密码|口令|验证码|密钥|访问令牌)['\"]?\s*[:=]\s*\S|"
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+", re.I
)


def _validate(value, limit, *, single_line=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        db.problem(f"交付内容不能为空，且每项不能超过 {limit} 字。", 422)
    if single_line and any(char in value for char in "\r\n\v\f\x85\u2028\u2029"):
        db.problem("每个兑换码只能占一行。", 422)
    normalized = unicodedata.normalize("NFKC", value)
    if (_CREDENTIAL.search(normalized) or any(
            unicodedata.category(c) in ("Cc", "Cf", "Cs") and c not in "\r\n\t"
            for c in normalized)):
        db.problem("交付内容中含有疑似凭据或不可见字符，请移除后重试。", 422)
    return value.strip()


def summary(conn, product_id: str) -> dict:
    has_text, count = conn.execute(
        """SELECT EXISTS(SELECT 1 FROM duty_texts WHERE product_id=?),
                  (SELECT COUNT(*) FROM duty_cards WHERE product_id=?)""",
        (product_id, product_id),
    ).fetchone()
    return {"has_text": bool(has_text), "available": count}


def has_data(conn, product_id):
    state = summary(conn, product_id)
    return state["has_text"] or state["available"] > 0


def save(conn, product: dict, delivery_text: str, codes: list[str], auto_delivery: bool) -> None:
    key, kind = product["id"], product["delivery"]
    if auto_delivery and kind not in ("text", "card"):
        db.problem("只有固定内容和兑换码规格支持自动交付。", 422)
    if (delivery_text and kind != "text") or (codes and kind != "card"):
        db.problem("交付内容与规格类型不一致。", 422)
    if len(codes) > 200:
        db.problem("一次最多导入 200 个兑换码。", 422)
    if delivery_text:
        content = _validate(delivery_text, 500)
        conn.execute("""INSERT INTO duty_texts(product_id,content) VALUES(?,?)
                        ON CONFLICT(product_id) DO UPDATE SET content=excluded.content""",
                     (key, content))
    if codes:
        cards = {}
        for raw in codes:
            code = _validate(raw, 120, single_line=True)
            digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
            if digest in cards or conn.execute(
                    "SELECT 1 FROM duty_cards WHERE digest=?", (digest,)).fetchone():
                db.problem("兑换码重复、已入库或曾经分配，请核对后重新导入。", 409)
            cards[digest] = code
        conn.executemany("INSERT INTO duty_cards(digest,product_id,content) VALUES(?,?,?)",
                         ((digest, key, code) for digest, code in cards.items()))
    if auto_delivery:
        stock = summary(conn, key)
        if kind == "text" and not stock["has_text"]:
            db.problem("请先设置固定交付内容。", 422)
        if kind == "card" and not stock["available"]:
            db.problem("请先导入可用兑换码。", 422)


def remaining(conn, product: dict) -> int:
    allocated = conn.execute("""SELECT COALESCE(SUM(qty),0) FROM duty_deliveries
                                WHERE product_id=? AND status<>'review'""", (product["id"],)).fetchone()[0]
    return max(0, product["stock"] - allocated)


def reserve(conn, product: dict, order_key: str, qty: int, reason: str, *, channel=False) -> dict:
    """Caller verifies the order and passes its stable, seller-scoped digest."""
    if not order_key or type(qty) is not int or qty < 1:
        db.problem("缺少有效的订单标识或数量。", 422)
    old = db.one(conn, "SELECT * FROM duty_deliveries WHERE order_key=?", (order_key,))
    if old:
        result = {"action": "duplicate", "reason": "该订单已有处理记录，禁止重复交付。"}
        if (old["account_id"] == product["account_id"] and old["product_id"] == product["id"]
                and old["qty"] == qty):
            result.update(id=old["id"], status=old["status"])
        return result

    key, kind = product["id"], product["delivery"]
    if not reason:
        if qty > remaining(conn, product):
            reason = "本地规格剩余数量不足，请人工核对。"
        elif kind == "text":
            row = conn.execute("SELECT content FROM duty_texts WHERE product_id=?", (key,)).fetchone()
            if row:
                contents = [row[0]]
            else:
                reason = "尚未设置固定交付内容，请人工核对。"
        elif kind == "card":
            cards = conn.execute("""SELECT digest,content FROM duty_cards
                                    WHERE product_id=? ORDER BY rowid LIMIT ?""", (key, qty)).fetchall()
            if len(cards) != qty:
                reason = "兑换码数量不足，未分配任何兑换码。"
            else:
                contents = [code for _, code in cards]
                # Detach spent fingerprints so deleting the SKU only removes unused cards.
                conn.executemany("UPDATE duty_cards SET product_id=NULL,content=NULL WHERE digest=?",
                                 ((digest,) for digest, _ in cards))
        elif channel and kind in ("parcel", "service", "api"):
            # The specialized adapter owns shipping, provider calls or work orders.
            contents = []
        else:
            reason = "该交付方式需人工处理。"

    receipt = db.uid()
    status = "review" if reason else "pending"
    detail = db.scrub(reason) if reason else "已分配，等待渠道回执，请勿重复发送。"
    conn.execute("""INSERT INTO duty_deliveries(id,order_key,account_id,product_id,status,qty,reason)
                    VALUES(?,?,?,?,?,?,?)""",
                 (receipt, order_key, product["account_id"], key, status, qty, detail))
    if reason:
        return {"action": "review", "reason": detail}
    return {"action": "deliver", "id": receipt, "delivery": kind, "contents": contents}


_PUBLIC = "id,product_id,status,qty,reason"


def ack(conn, account_id: str, key: str, ok: bool) -> dict:
    if type(ok) is not bool:
        db.problem("交付回执必须明确成功或失败。", 422)
    record = db.one(conn, f"SELECT {_PUBLIC} FROM duty_deliveries WHERE account_id=? AND id=?",
                    (account_id, key))
    if not record:
        db.problem("未找到对应交付记录。", 404)
    status = "sent" if ok else "failed"
    if record["status"] == status:
        return record
    if record["status"] != "pending":
        db.problem("回执与当前交付状态不符，请人工核对。", 409)
    reason = "渠道已确认交付。" if ok else "渠道报告交付失败，已保留占用，请人工核对。"
    conn.execute("UPDATE duty_deliveries SET status=?,reason=? WHERE account_id=? AND id=?",
                 (status, reason, account_id, key))
    return dict(record, status=status, reason=reason)


def recent(conn, account_id: str) -> list[dict]:
    return db.rows(conn, f"""SELECT {_PUBLIC} FROM duty_deliveries
                            WHERE account_id=? ORDER BY status='pending' DESC,rowid DESC LIMIT 30""", (account_id,))
