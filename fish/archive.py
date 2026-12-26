"""Portable logical backup. Import data only, never SQL, passwords or unsent jobs."""
import hashlib
import json
import sqlite3
from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from . import db as store
from .db import tx, rows, now, audit, problem

router = APIRouter()
FORMAT = "fish/1"
LIMIT = 64 * 1024 * 1024


def definitions(db):
    internal = {'meta', 'alembic_version'}
    names = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    return {name: [row[1] for row in db.execute(f'PRAGMA table_info("{name}")')]
            for name, in names if name not in internal}


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()


def archive_bytes():
    # Snapshot opens a consistent point in time without holding a production write lock.
    copy = sqlite3.connect(':memory:')
    try:
        with tx(False) as db:
            db.backup(copy)
        data = {"format":FORMAT,"created":now(),"tables":{}}
        for name in definitions(copy):
            if name != 'outbox':
                data['tables'][name] = copy.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
        data['sha256'] = hashlib.sha256(encode(data)).hexdigest()
        result = encode(data)
        if len(result)>LIMIT:
            problem('备份超过 64 MiB，请先归档或清理不必要的模拟数据',413)
        return result
    finally:
        copy.close()


@router.get('/backup')
def backup():
    return Response(archive_bytes(),media_type="application/json",
                    headers={"Content-Disposition":'attachment; filename="fish-backup.json"'})


def restore_tables(data, reset=False):
    from . import trade, chat
    with tx() as db:
        history = set() if reset else trade.delivery_history(db)
        schema = definitions(db)
        if not reset:
            # Older fish/1 exports predate the additive delivery replay guard.
            data['tables'].setdefault('delivery_guard', [])
            if set(data['tables']) != set(schema)-{'outbox'}:
                problem("备份表结构不匹配")
        db.execute("PRAGMA defer_foreign_keys=ON")
        for name in reversed(schema):
            db.execute(f'DELETE FROM "{name}"')
        if reset:
            db.execute("UPDATE meta SET value='0' WHERE key='frozen'")
            trade.seed(db)
            audit(db,'','模拟数据','已重置模拟环境')
            return
        db.execute("UPDATE meta SET value='1' WHERE key='frozen'")
        for name, columns in schema.items():
            if name == 'outbox':
                continue
            values = data['tables'][name]
            if not isinstance(values,list) or any(not isinstance(r,list) or len(r)!=len(columns) for r in values):
                problem("备份行数据不完整")
            params = ','.join('?' for _ in columns)
            db.executemany(f'INSERT INTO "{name}" VALUES({params})',values)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            problem("备份关联关系损坏")
        db.execute("UPDATE channels SET enabled=0")
        db.execute("UPDATE models SET enabled=0")
        trade.freeze(db, history)
        chat.recover(db)
        audit(db,'','恢复备份',f"快照 {data['created']} 恢复完成，快照之后的操作需人工核对。已暂停外发。",'','warn')


def restore_backup(payload):
    try:
        data = json.loads(payload)
        checksum = data.pop('sha256')
        if data['format']!=FORMAT or checksum!=hashlib.sha256(encode(data)).hexdigest():
            problem("校验失败或备份版本不兼容")
        # Retain one fallback for a mistaken import. Transactions also roll back corrupt rows.
        path = store.directory / "before-restore.json"
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(archive_bytes())
        temporary.replace(path)
        restore_tables(data)
    except (TypeError,ValueError,KeyError,IndexError,OverflowError,RecursionError,sqlite3.Error,AttributeError):
        problem("备份文件无效，当前数据未更改")
    return {"frozen":True}


@router.post('/restore')
async def restore(request: Request):
    content = bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>LIMIT:
            problem("文件过大",413)
        content.extend(chunk)
    return await run_in_threadpool(restore_backup,content)


@router.post('/unfreeze')
def unfreeze():
    with tx() as db:
        db.execute("UPDATE meta SET value='0' WHERE key='frozen'")
        audit(db,'','恢复运行','自动处理已恢复，历史暂停订单仍需人工核对')
    return {"frozen":False}


class Confirm(BaseModel):
    confirm: str


@router.post('/reset')
def reset(p: Confirm):
    if p.confirm!='RESET':
        problem('需要确认重置')
    restore_tables({},reset=True)
    return {"reset":True}
