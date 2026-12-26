"""Shared store. Each transaction has its own connection, including in worker threads."""
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import create_engine, Column, String
from sqlalchemy.pool import NullPool

REVISION = "0001_sim"
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);
INSERT INTO meta VALUES ('frozen', '0');
CREATE TABLE shops (id TEXT PRIMARY KEY NOT NULL,name TEXT NOT NULL,enabled INTEGER NOT NULL);
CREATE TABLE skus (
 id TEXT PRIMARY KEY NOT NULL, shop_id TEXT NOT NULL REFERENCES shops(id), product TEXT NOT NULL,
 name TEXT NOT NULL, price INTEGER NOT NULL, floor INTEGER NOT NULL, strategy TEXT NOT NULL,
 steps TEXT NOT NULL, rounds INTEGER NOT NULL, ttl INTEGER NOT NULL, discount INTEGER NOT NULL,
 bulk_qty INTEGER NOT NULL, bulk_off INTEGER NOT NULL, free_shipping INTEGER NOT NULL,
 approval TEXT NOT NULL, delivery TEXT NOT NULL, content TEXT NOT NULL, pool_id TEXT NOT NULL,
 script TEXT NOT NULL, version INTEGER NOT NULL
);
CREATE INDEX sku_shop ON skus(shop_id);
CREATE TABLE audit_events (
 id TEXT PRIMARY KEY NOT NULL, shop_id TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL,
 order_id TEXT NOT NULL, level TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX idx_audit_shop ON audit_events(shop_id,created_at);
CREATE INDEX idx_audit_order ON audit_events(order_id);
CREATE TABLE notices (
 id TEXT PRIMARY KEY NOT NULL,shop_id TEXT NOT NULL,order_id TEXT NOT NULL,level TEXT NOT NULL,
 kind TEXT NOT NULL,detail TEXT NOT NULL,count INTEGER NOT NULL,resolved INTEGER NOT NULL,
 created_at TEXT NOT NULL,updated_at TEXT NOT NULL, fingerprint TEXT NOT NULL
);
CREATE UNIQUE INDEX pending_issue ON notices(fingerprint) WHERE resolved=0;
CREATE TABLE channels (
 id TEXT PRIMARY KEY NOT NULL, shop_id TEXT NOT NULL, kind TEXT NOT NULL,
 target_env TEXT NOT NULL, events TEXT NOT NULL,enabled INTEGER NOT NULL,
 UNIQUE(shop_id,kind,target_env)
);
CREATE TABLE outbox (
 id TEXT PRIMARY KEY NOT NULL, channel_id TEXT NOT NULL, event_id TEXT NOT NULL,
 status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL DEFAULT 0,
 UNIQUE(channel_id,event_id)
);
"""
_engine = None
directory: Path
serial = 0


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex


def problem(msg, status=400):
    raise HTTPException(status, str(msg))


def one(db, sql, params=()):
    row = db.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params)]


# Never use the contents of chat messages or exception dumps as notification payloads.
_PRIVATE = re.compile(
    r"https?://[^\s，。；]+|[\w.+-]+@[\w.-]+\.[\w-]+|(?:\+?86[ -]?)?1[3-9](?:[ -]?\d){9}"
    r"|(?:Bearer\s+|sk-|ghp_|github_pat_)[^\s,，。]+"
    r"|(?:卡密|口令|密码|访问令牌|令牌|token|cookie|password|secret|authorization|api[_ -]?key)"
    r"['\"\s:：=]+[^\s,，。]+|(?<!\w)[a-z\d_-]{28,}(?!\w)", re.I
)


def scrub(text):
    return _PRIVATE.sub("[已隐藏]", str(text))[:1500]


def audit(db, shop_id, kind, detail, order_id='', level='info', *, group=''):
    shop_id, order_id = str(shop_id or ''), str(order_id or '')
    detail, kind = scrub(detail), scrub(kind)
    key, at = uid(), now()
    db.execute("INSERT INTO audit_events VALUES(?,?,?,?,?,?,?)",
               (key, shop_id, kind, detail, order_id, level, at))
    if level in ('critical', 'warn'):
        fingerprint = group or f"{shop_id}:{order_id}:{kind}:{level}"
        if not order_id and not group:
            fingerprint += ":" + detail
        old = one(db, "SELECT id FROM notices WHERE fingerprint=? AND resolved=0", (fingerprint,))
        if old:
            db.execute("UPDATE notices SET count=count+1,detail=?,updated_at=? WHERE id=?",
                       (detail, at, old['id']))
            return key
        db.execute("INSERT INTO notices VALUES(?,?,?,?,?,?,1,0,?,?,?)",
                   (uid(), shop_id, order_id, level, kind, detail, at, at, fingerprint))
    if shop_id and not frozen(db):
        for c in rows(db, "SELECT * FROM channels WHERE enabled=1 AND shop_id IN ('','*',?)", (shop_id,)):
            if level in c['events'].split(','):
                db.execute("INSERT INTO outbox(id,channel_id,event_id,status) VALUES(?,?,?,'pending')",
                           (uid(), c['id'], key))
    return key


def frozen(db):
    return db.execute("SELECT value FROM meta WHERE key='frozen'").fetchone()[0] == '1'


def start(path: Path, schema: str, seed):
    global _engine, directory
    directory = path
    path.mkdir(exist_ok=True, parents=True)
    target = path / "fish.sqlite3"

    def connect():
        con = sqlite3.connect(target, timeout=12, isolation_level=None, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('PRAGMA trusted_schema=OFF')
        return con

    _engine = create_engine('sqlite://', creator=connect, poolclass=NullPool)
    with _engine.connect() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        ctx = MigrationContext.configure(conn)
        version = ctx.get_current_revision()
        if not version:
            # Execute complete statements separately. executescript implicitly commits.
            statement = ''
            for ch in SCHEMA + '\n' + schema:
                statement += ch
                if ch == ';' and sqlite3.complete_statement(statement):
                    conn.exec_driver_sql(statement.strip())
                    statement = ''
            if statement.strip():
                conn.exec_driver_sql(statement)
            Operations(ctx).create_table('alembic_version',
                Column('version_num', String(32), primary_key=True))
            conn.exec_driver_sql("INSERT INTO alembic_version(version_num) VALUES (?)", (REVISION,))
            seed(conn.connection.driver_connection)
        elif version != REVISION:
            raise RuntimeError("数据版本不兼容，已停止启动，请使用匹配的程序恢复。")
        conn.commit()


def stop():
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


@contextmanager
def tx(write=True):
    global serial
    with _engine.connect() as conn:
        raw = conn.connection.driver_connection
        try:
            raw.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            before = raw.total_changes
            yield raw
            raw.commit()
            if raw.total_changes != before:
                serial += 1
        except BaseException:
            raw.rollback()
            raise
