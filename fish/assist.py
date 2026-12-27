"""Local setup records. Nothing here grants access to an external account."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal
import unicodedata

from fastapi import APIRouter, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from . import advice, db, duty_stock

router = APIRouter(prefix="/assist")

# These are investigation notes, never a source of executable permissions.
CAPABILITIES = {
    "products": ("商品与规格", "需核实可读取的商品范围和规格标识"),
    "orders": ("订单与付款", "需核实订单来源、实付金额和付款状态"),
    "refunds": ("退款与售后", "需独立查询退款、关闭及争议状态"),
    "inbox": ("接收私信", "订单通知不能代替买家私信授权"),
    "reply": ("发送回复", "需确认自动回复许可、人工接管与消息回执"),
    "price": ("订单改价", "需确认待付款改价、运费和结果查询权限"),
    "delivery": ("内容交付", "需核实类目资格、交付渠道及交付凭据"),
    "shipping": ("登记发货", "需确认适用物流方式和平台发货结果"),
}

# Separate file and lifecycle: simulation restore/reset must never grant access,
# replace the operator's records, or clear the emergency stop.
SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE controls (
    id INTEGER PRIMARY KEY CHECK (id=1),
    paused INTEGER NOT NULL CHECK (paused IN (0,1))
);
INSERT INTO controls VALUES (1,0);
CREATE TABLE accounts (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    checks TEXT NOT NULL,
    scope TEXT NOT NULL,
    edition TEXT NOT NULL,
    reference TEXT NOT NULL,
    expires TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE products (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    delivery TEXT NOT NULL,
    name TEXT NOT NULL,
    variant TEXT NOT NULL,
    price INTEGER NOT NULL,
    floor INTEGER,
    shipping INTEGER NOT NULL,
    stock INTEGER NOT NULL,
    faq TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(account_id,name,variant)
);
PRAGMA user_version=1;
COMMIT;
"""


def start(root: Path):
    with closing(sqlite3.connect(root / "assist.db")) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            conn.executescript(SCHEMA)
        elif version != 1:
            raise RuntimeError("本地辅助数据版本不兼容，请使用匹配的程序。")


@contextmanager
def _tx(write=False):
    with closing(sqlite3.connect(db.directory / "assist.db", timeout=12)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
        if conn.total_changes:
            db.serial += 1


def _paused(conn):
    return bool(conn.execute("SELECT paused FROM controls WHERE id=1").fetchone()[0])


def is_paused():
    with _tx() as conn:
        return _paused(conn)


def save_pause(paused: bool):
    with _tx(write=True) as conn:
        conn.execute("UPDATE controls SET paused=? WHERE id=1", (paused,))


_SENSITIVE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f]|(?:\d[-_.]?){11}"
    r"|https?://|www\.|[\w.+-]+@[\w.-]+\.[\w-]+|(?:token|password|secret|api[_-]?key)[:=]\S"
    r"|(?:身份证|验证码|卡号|收件人|收货地址|详细地址|appsecret|access[_-]?token|"
    r"refresh[_-]?token|sessionid|_m_h5_tk|cookie|卡密|密码|口令)['\"]?\s*[:=]\s*\S"
    r"|(?:^|;\s*)[\w-]+=[^;\s]+;\s*[\w-]+="
    r"|(?:验证码|动态码)\s*(?:是|为)?\s*\d{4,8}|-----BEGIN .*PRIVATE KEY",
    re.I,
)


def _check_text(value):
    normalized = unicodedata.normalize("NFKC", value)
    compact = re.sub(r"\s+", "", normalized)
    if (any(unicodedata.category(c) == "Cf" for c in normalized) or _SENSITIVE.search(compact)
            or _SENSITIVE.search(normalized) or db.scrub(normalized) != normalized):
        db.problem("请先移除联系方式、凭据、链接或其他隐私内容。", 422)
    return value


Id = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Version = Annotated[int, Field(ge=1, le=2_147_483_647)]
Price = Annotated[int, Field(ge=1, le=100_000_000)]
Name = Annotated[str, Field(min_length=1, max_length=40), AfterValidator(_check_text)]
Check = Literal["pending", "requested", "unavailable", "documented"]


class Payload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Record(Payload):
    id: Id | None = None
    version: Version | None = None

    @model_validator(mode="after")
    def check_version(self):
        if (self.id is None) != (self.version is None):
            raise ValueError("编辑记录需要同时提供编号和版本")
        return self


class Account(Record):
    name: Name
    channel: Literal["local", "official", "partner"]
    checks: dict[str, Check] = Field(default_factory=dict)
    scope: Annotated[str, Field(max_length=80), AfterValidator(_check_text)] = ""
    edition: Annotated[str, Field(max_length=24), AfterValidator(_check_text)] = ""
    reference: Annotated[str, Field(max_length=24, pattern=r"^[\w.\-]*$"), AfterValidator(_check_text)] = ""
    expires: str = Field(default="", max_length=10)

    @field_validator("checks")
    @classmethod
    def known_capabilities(cls, value):
        if value.keys() - CAPABILITIES.keys():
            raise ValueError("未知核验项")
        return value

    @field_validator("expires")
    @classmethod
    def valid_date(cls, value):
        if value and date.fromisoformat(value).isoformat() != value:
            raise ValueError("请使用年-月-日格式")
        return value


class Product(Record):
    account_id: Id
    delivery: Literal["text", "card", "api", "parcel", "service"]
    name: Annotated[str, Field(min_length=1, max_length=80), AfterValidator(_check_text)]
    variant: Name
    price: Price
    floor: Price | None = None
    shipping: int = Field(ge=0, le=100_000_000)
    stock: int = Field(ge=0, le=1_000_000)
    faq: Annotated[str, Field(max_length=500), AfterValidator(_check_text)] = ""

    @model_validator(mode="after")
    def check_price(self):
        if self.floor is not None and self.floor > self.price:
            db.problem("底价不能高于商品售价。", 422)
        return self


class Change(Payload):
    version: Version


class Risk(Change):
    blocked: bool


class Pause(Payload):
    paused: bool


class ProductChange(Change):
    account_id: Id


class Preview(ProductChange):
    product_id: Id
    qty: int = Field(ge=1, le=100)


class SentContext(Preview):
    """Untrusted, non-persistent summary from the seller's current tab."""
    account_version: Version
    topic: Literal["price", "delivery", "product"]
    total: int | None = Field(ge=1, le=10_100_000_000)


class Draft(Preview):
    text: Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_check_text)]
    sent: SentContext | None = None


def _account(row):
    row["blocked"] = bool(row["blocked"])
    today = datetime.now(timezone(timedelta(hours=8))).date()
    days = (date.fromisoformat(row["expires"]) - today).days if row["expires"] else None
    row["expired"] = days is not None and days < 0
    row["renew_soon"] = days is not None and 0 <= days <= 7
    row["checks"] = dict.fromkeys(CAPABILITIES, "pending") | json.loads(row["checks"])
    return row


def _require(row, version):
    if row is None:
        db.problem("未找到对应的本地档案或商品。", 404)
    if version is not None and row["version"] != version:
        db.problem("记录已更新，请刷新后重新核对。", 409)
    return row


def _get_account(conn, key, version=None):
    return _account(_require(db.one(conn, "SELECT * FROM accounts WHERE id=?", (key,)), version))


def _get_product(conn, account_id, key, version=None):
    return _require(db.one(conn, "SELECT * FROM products WHERE account_id=? AND id=?",
                           (account_id, key)), version)


@router.get("")
def overview():
    with _tx() as conn:
        return {
            "paused": _paused(conn),
            "live_enabled": False,
            "capabilities": [
                {"key": key, "label": label, "reason": reason, "enabled": False}
                for key, (label, reason) in CAPABILITIES.items()
            ],
            "accounts": [_account(row) for row in db.rows(conn, "SELECT * FROM accounts ORDER BY rowid")],
            "products": db.rows(conn, "SELECT * FROM products ORDER BY rowid"),
        }


@router.post("/accounts")
def save_account(data: Account):
    with _tx(write=True) as conn:
        fields = data.model_dump()
        fields.update(checks=json.dumps(data.checks), updated_at=db.now())
        if data.id:
            _get_account(conn, data.id, data.version)
            conn.execute("""UPDATE accounts SET name=:name,channel=:channel,checks=:checks,
                            scope=:scope,edition=:edition,reference=:reference,
                            expires=:expires,updated_at=:updated_at,version=version+1 WHERE id=:id""", fields)
        else:
            fields["id"] = db.uid()
            conn.execute("""INSERT INTO accounts(id,name,channel,checks,scope,edition,reference,expires,updated_at)
                            VALUES(:id,:name,:channel,:checks,:scope,:edition,:reference,:expires,:updated_at)""", fields)
        return _get_account(conn, fields["id"])


@router.post("/accounts/{key}/risk")
def mark_risk(key: Id, data: Risk):
    with _tx(write=True) as conn:
        _get_account(conn, key, data.version)
        conn.execute("UPDATE accounts SET blocked=?,updated_at=?,version=version+1 WHERE id=?",
                     (data.blocked, db.now(), key))
    return {"ok": True}


@router.post("/accounts/{key}/remove")
def remove_account(key: Id, data: Change):
    with _tx(write=True) as conn:
        _get_account(conn, key, data.version)
        conn.execute("DELETE FROM accounts WHERE id=?", (key,))
    return {"ok": True}


@router.post("/pause")
def pause(data: Pause, request: Request):
    from . import safety
    safety.set_pause(data.paused)
    if data.paused:
        request.app.state.reader.revoke()
    return {"ok": True}


@router.post("/products")
def save_product(data: Product):
    with _tx(write=True) as conn:
        fields = data.model_dump()
        if data.id:
            before = _get_product(conn, data.account_id, data.id, data.version)
            if (any(before[key] != fields[key] for key in ("name", "variant", "delivery"))
                    and duty_stock.has_data(conn, data.id)):
                db.problem("已有值守交付资料，不能更换商品、规格或发货类型。请另建规格。", 409)
            conn.execute("""UPDATE products SET delivery=:delivery,name=:name,variant=:variant,
                            price=:price,floor=:floor,shipping=:shipping,stock=:stock,faq=:faq,
                            version=version+1 WHERE account_id=:account_id AND id=:id""", fields)
        else:
            _get_account(conn, data.account_id)
            fields["id"] = db.uid()
            conn.execute("""INSERT INTO products(id,account_id,delivery,name,variant,price,floor,shipping,stock,faq)
                            VALUES(:id,:account_id,:delivery,:name,:variant,:price,:floor,:shipping,:stock,:faq)""",
                         fields)
        return _get_product(conn, data.account_id, fields["id"])


@router.post("/products/{key}/remove")
def remove_product(key: Id, data: ProductChange):
    with _tx(write=True) as conn:
        _get_product(conn, data.account_id, key, data.version)
        conn.execute("DELETE FROM products WHERE account_id=? AND id=?", (data.account_id, key))
    return {"ok": True}


def _usable_product(conn, data, account_version=None):
    account = _get_account(conn, data.account_id, account_version)
    if _paused(conn) or account["blocked"] or account["expired"]:
        db.problem("辅助已暂停或档案已过期，请先核对档案和授权状态。", 409)
    return _get_product(conn, data.account_id, data.product_id, data.version)


@router.post("/draft")
def draft(data: Draft):
    with _tx() as conn:
        sent = data.sent
        product = _usable_product(conn, data, sent.account_version if sent else None)
        if not sent:
            return advice.suggest(product, data.text, data.qty)
        if (sent.account_id, sent.product_id, sent.version, sent.qty) != (
                data.account_id, data.product_id, data.version, data.qty):
            db.problem("店铺、规格或数量已变更，请结束上一次会话。", 409)
        return advice.suggest(product, data.text, data.qty, sent_total=sent.total, topic=sent.topic)


@router.post("/rehearse")
def rehearse(data: Preview):
    with _tx() as conn:
        return advice.rehearse(_usable_product(conn, data), data.qty)
