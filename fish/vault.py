"""Logical copies of local shop templates. File encryption happens in the browser."""
from datetime import datetime
import json
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator

from . import assist, db

router = APIRouter(prefix="/assist/vault")
FORMAT = "yuban-assist/1"
# Leave room for the restore envelope under the server's 2 MiB upload limit.
LIMIT = 2 * 1024 * 1024 - 1024
PRODUCT_KEYS = {"delivery", "name", "variant", "price", "floor", "shipping", "stock", "faq"}


class Shop(assist.Payload):
    name: assist.Name
    products: list[dict] = Field(max_length=5000)

    @field_validator("products")
    @classmethod
    def templates_only(cls, products):
        seen = set()
        validated = []
        for row in products:
            # Never accept record IDs, versions, mappings or new, unreviewed fields.
            if row.keys() != PRODUCT_KEYS:
                raise ValueError()
            item = assist.Product(account_id="0" * 32, **row)
            key = item.name, item.variant
            if key in seen:
                raise ValueError()
            seen.add(key)
            validated.append(item.model_dump(include=PRODUCT_KEYS))
        return validated


class Snapshot(assist.Payload):
    format: Literal["yuban-assist/1"]
    created: str = Field(max_length=40)
    accounts: list[Shop] = Field(min_length=1, max_length=256)

    @field_validator("created")
    @classmethod
    def timestamp(cls, value):
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError()
        return value


class Restore(assist.Payload):
    confirm: Literal["copy"]
    prefix: str = Field(default="", max_length=8)
    snapshot: Snapshot


@router.get("")
def snapshot(request: Request):
    # Browser fetch only. Opening this endpoint as a link must not expose raw exports.
    if (request.headers.get("x-requested-with") != "fish" or
            request.headers.get("sec-fetch-site") == "cross-site"):
        db.problem("请从系统设置中导出加密备份。", 403)
    # Read the two lists in one transaction without exposing IDs to the file.
    with assist._tx() as conn:
        accounts = {row["id"]: {"name": row["name"], "products": []} for row in
                    conn.execute("SELECT id,name FROM accounts ORDER BY rowid LIMIT 257")}
        if not accounts:
            db.problem("还没有辅助档案，请先在店铺接入中创建。", 409)
        if len(accounts) > 256:
            db.problem("超过 256 个辅助档案，请停服后备份整个数据目录。", 413)
        total = 0
        for row in conn.execute("""SELECT account_id,delivery,name,variant,price,floor,shipping,stock,faq
                                   FROM products ORDER BY rowid"""):
            item = dict(row)
            items = accounts[item.pop("account_id")]["products"]
            total += len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode())
            if total > LIMIT or len(items) >= 5000:
                db.problem("辅助档案过大，请停服后备份整个数据目录。", 413)
            items.append(item)
    try:
        data = Snapshot(format=FORMAT, created=db.now(), accounts=list(accounts.values()))
        response = JSONResponse(data.model_dump())
    except ValueError:
        db.problem("档案内容或数量不符合备份要求，请先检查店铺和商品资料。", 422)
    if len(response.body) > LIMIT:
        db.problem("辅助档案过大，请停服后备份整个数据目录。", 413)
    return response


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def _copy(raw):
    try:
        data = Restore.model_validate(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
        names = [assist.Account(name=data.prefix + shop.name, channel="local").name
                 for shop in data.snapshot.accounts]
        if len(set(names)) != len(names):
            raise ValueError()
    except (ValueError, TypeError, RecursionError, OverflowError):
        db.problem("档案格式不正确、别名重复或加前缀后超过 40 字，请检查备份和前缀。", 422)

    # A failed batch must not leave partial shops behind. Never overwrite an existing one.
    with assist._tx(write=True) as conn:
        for name, shop in zip(names, data.snapshot.accounts):
            if db.one(conn, "SELECT 1 FROM accounts WHERE name=?", (name,)):
                db.problem("已有同名档案，未导入任何数据。请更改档案前缀后重试。", 409)
            key = db.uid()
            conn.execute("""INSERT INTO accounts
                            (id,name,channel,checks,scope,edition,reference,expires,blocked,updated_at)
                            VALUES(?,?,'local','{}','','','','',1,?)""", (key, name, db.now()))
            conn.executemany("""INSERT INTO products
                (id,account_id,delivery,name,variant,price,floor,shipping,stock,faq)
                VALUES(:id,:account_id,:delivery,:name,:variant,:price,:floor,:shipping,:stock,:faq)""",
                (dict(product, id=db.uid(), account_id=key) for product in shop.products))
    return {"accounts": len(names), "products": sum(len(shop.products) for shop in data.snapshot.accounts)}


@router.post("")
async def restore(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2 * 1024 * 1024:
            db.problem("辅助档案过大，请改用完整数据目录迁移。", 413)
        body.extend(chunk)
    return await run_in_threadpool(_copy, body)
