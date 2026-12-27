"""Opt-in, redacted notifications. Delivery never executes a trade."""
import json
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from urllib.parse import urlsplit
from typing import Literal

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import assist
from .db import tx, one, rows, uid, now, frozen, audit, problem

router = APIRouter()
HOSTS = {"wecom": "qyapi.weixin.qq.com", "feishu": "open.feishu.cn", "dingtalk": "oapi.dingtalk.com"}


class Channel(BaseModel):
    id: str = ""
    kind: Literal['email', 'wecom', 'feishu', 'dingtalk', 'webhook']
    shop_id: str = ""
    target_env: str = Field(pattern=r'^FISH_NOTIFY_[A-Z0-9_]{1,60}$')
    events: str = 'warn,critical'
    enabled: bool = False


class Preview(BaseModel):
    send: bool = False


@router.post('/channels')
def configure(c: Channel):
    if not set(c.events.split(',')) <= {'info', 'warn', 'critical'}:
        problem('请选择有效事件')
    if c.enabled and not os.getenv(c.target_env):
        problem('请先在运行环境中配置通知目标，再启用')
    with tx() as db:
        if c.enabled and assist.is_paused():
            problem('已暂停，暂不能启用外发',409)
        if c.shop_id not in ('','*') and not one(db, "SELECT 1 FROM shops WHERE id=?", (c.shop_id,)):
            problem('店铺不存在')
        if c.id and not one(db,"SELECT 1 FROM channels WHERE id=?", (c.id,)):
            problem('通知配置不存在',404)
        key = c.id or uid()
        if one(db,"SELECT 1 FROM channels WHERE shop_id=? AND kind=? AND target_env=? AND id<>?",
               (c.shop_id,c.kind,c.target_env,key)):
            problem('该店铺已配置此目标')
        db.execute("DELETE FROM outbox WHERE channel_id=? AND status='pending'", (key,))
        db.execute("""INSERT INTO channels VALUES(?,?,?,?,?,?)
                      ON CONFLICT(id) DO UPDATE SET shop_id=excluded.shop_id,kind=excluded.kind,
                      target_env=excluded.target_env,events=excluded.events,enabled=excluded.enabled""",
                   (key, c.shop_id, c.kind, c.target_env, c.events, int(c.enabled)))
        audit(db,'','通知配置', f"{c.kind} 已{'启用' if c.enabled else '停用'}")
        return one(db,"SELECT * FROM channels WHERE id=?", (key,))


@router.post('/notices/{notice_id}/resolve')
def resolve(notice_id: str):
    with tx() as db:
        r = db.execute("UPDATE notices SET resolved=1,updated_at=? WHERE id=? AND resolved=0",
                       (now(), notice_id))
        if r.rowcount:
            audit(db,'','提醒归档','提醒已读，订单状态未改变')
    return {"resolved": True}


@router.post('/channels/{channel_id}/test')
def preview(channel_id: str, p: Preview):
    with tx(False) as db:
        c = one(db,"SELECT * FROM channels WHERE id=?", (channel_id,))
    if not c:
        problem('通知渠道不存在',404)
    text = '【鱼伴 · 模拟交易】测试通知，订单尾号 0821，发货回执待核实。请前往工作台查看。'
    if p.send:
        if assist.is_paused():
            problem('已暂停，暂不能测试外发',409)
        if not c['enabled']:
            problem('请先启用渠道')
        try:
            send(c, text)
        except Exception:
            problem('测试发送失败，请核对通知目标、网络和渠道授权',502)
    return {"preview":text, "message":text,"sent":p.send}


def send(channel, text):
    # Targets are operator-provisioned environment values, never sourced from a message.
    dest = os.environ[channel['target_env']]
    kind = channel['kind']
    if kind == 'email':
        conf = json.loads(dest)
        mail = EmailMessage()
        mail['From'], mail['To'] = conf['from'], conf['to']
        mail['Subject'] = '鱼伴 · 模拟交易提醒'
        mail.set_content(text)
        with smtplib.SMTP_SSL(conf['host'], int(conf.get('port',465)), timeout=8,
                              context=ssl.create_default_context()) as smtp:
            smtp.login(conf.get('user',conf['from']),conf['password'])
            smtp.send_message(mail)
        return
    u = urlsplit(dest)
    if u.scheme != 'https' or not u.hostname or u.username or u.fragment:
        raise ValueError('需要 HTTPS 目标')
    if kind in HOSTS and u.hostname != HOSTS[kind]:
        raise ValueError('渠道目标错误')
    payload = {
        'feishu': {'msg_type':'text','content':{'text':text}},
        'dingtalk': {'msgtype':'text','text':{'content':text}},
        'wecom': {'msgtype':'text','text':{'content':text}},
        'webhook': {'simulation':True,'text':text}
    }[kind]
    with httpx.Client(trust_env=False,timeout=8,follow_redirects=False) as client:
        r = client.post(dest,json=payload)
        r.raise_for_status()
        if kind in HOSTS:
            data = r.json()
            if data.get('errcode',data.get('code',data.get('StatusCode'))) != 0:
                raise RuntimeError('渠道拒绝')


def dispatch():
    """Claim one task, close DB transaction before I/O. Never replay ambiguous sends."""
    with tx() as db:
        if frozen(db) or assist.is_paused():
            return
        work = one(db, """SELECT o.id,o.attempts,c.kind,c.target_env,a.level,a.order_id,a.shop_id
              FROM outbox o JOIN channels c ON o.channel_id=c.id JOIN audit_events a ON a.id=o.event_id
              WHERE c.enabled=1 AND o.status='pending' AND o.next_at<=?
              ORDER BY o.rowid LIMIT 1""", (int(time.time()),))
        if not work:
            return
        db.execute("UPDATE outbox SET status='running',attempts=attempts+1 WHERE id=?", (work['id'],))
        db.execute("""UPDATE outbox SET next_at=? WHERE status='pending' AND channel_id IN
                      (SELECT id FROM channels WHERE target_env=?) AND next_at<?""",
                   (int(time.time())+4,work['target_env'],int(time.time())+4))
    severity = {'info':'普通','warn':'提醒','critical':'紧急'}.get(work['level'],'待处理')
    text = f"【鱼伴 · 模拟交易】{severity} · 店铺尾号 {work['shop_id'][-4:]} · 订单尾号 {work['order_id'][-4:] or '—'}。请在工作台核对。"
    status = 'sent'
    try:
        with tx(False) as db:
            if assist.is_paused() or not one(db, """SELECT 1 FROM outbox o
                    JOIN channels c ON c.id=o.channel_id
                    WHERE o.id=? AND o.status='running' AND c.enabled=1""", (work["id"],)):
                return
        send(work,text)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        status = 'pending' if work['attempts'] < 2 else 'failed'
    except Exception:
        status = 'failed'
    with tx() as db:
        changed = db.execute("UPDATE outbox SET status=?,next_at=? WHERE id=? AND status='running'",
                             (status,int(time.time())+30*(1+work['attempts']),work['id']))
        if not changed.rowcount:
            return
        audit(db,'','通知投递',f"{work['kind']} · {status}",work['order_id'],
              'warn' if status=='failed' else 'info')
