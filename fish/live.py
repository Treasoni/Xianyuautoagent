"""Up to three independent conversations per desktop login, held in memory."""
import asyncio
from contextlib import suppress
import hashlib
import math
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import Field

from . import assist, db, duty, duty_rules, live_page, live_reply, personal, personal_browser

router = APIRouter(prefix="/live")
POLL = 1.0
LIFETIME = 30 * 60
DRAFT_SECONDS = 120
MAX_EVENTS = 512
MAX_SENDS = 20
EXTERNAL = "此规格已启用外部消息回复，网页仅拟稿。请先停用外部回复再重新监听。"
UNKNOWN = "发送结果不明，已停止监听。请在官网核查，系统不会重发。"
LOST = "无法继续确认当前会话，请检查官网窗口和商品规则后重新监听。"
HIDDEN = "内容已隐藏，请在官网核对。"


class Action(assist.Payload):
    slot: int = Field(default=1, ge=1, le=3, strict=True)
    session: assist.Id
    account_version: assist.Version
    token: str = Field(pattern=r"^(?:[a-f0-9]{32})?$")
    rev: int = Field(ge=0, le=2**53 - 1)
    product_id: assist.Id | None = None
    version: assist.Version | None = None
    qty: int | None = Field(default=None, ge=1, le=100)
    delay_seconds: int = Field(default=0, ge=0, le=30, strict=True)


class Superseded(Exception):
    """A newer owner action invalidated the pending operation."""


async def _close(reader):
    with suppress(Exception):
        await asyncio.wait_for(reader.close(), 3)


def _idle(window, opened):
    hint = "请先登录并核对个人账号。"
    if window and window.status == "connected":
        hint = ("请在官网消息页选中要监听的会话，再核对对应的商品规格。"
                if opened else "请先打开当前消息标签页，在官网选中会话。")
    return dict(status="idle", hint=hint, token="", rev=0, product_id="", qty=1,
                records=[], received=0, sent=0, delay_seconds=0, wait_seconds=0, remaining_seconds=0,
                thread="", messages=[], draft="", unread=0, busy=False, can_auto=False)


def _result(window, slot):
    slots = []
    for number in (1, 2, 3):
        opened = window is not None and window.page(number) is not None
        watch = window.watches.get(number) if window else None
        view = watch.view() if watch else _idle(window, opened)
        # Only the selected tab may expose the conversation or its operation token.
        summary = {key: view[key] for key in ("status", "thread", "product_id", "qty", "busy", "received", "sent")}
        slots.append(dict(summary, slot=number, opened=opened))
        if number == slot:
            selected = view
    return dict(selected, slot=slot, slots=slots)


def _settings(window, product_id, version):
    window.validate()
    with assist._tx() as conn:
        window.check(conn)
        product = assist._get_product(conn, window.key, product_id, version)
        rule = db.one(conn, """SELECT revision,policy,enabled FROM duty_rules
            WHERE account_id=? AND account_version=? AND product_id=? AND version=?""",
                      (window.key, window.version, product_id, version))
        if rule:
            rule["shared_revision"], rule["shared"] = duty.shared_keywords(conn, window.key, window.version)
    if not rule:
        db.problem("请先为当前商品规格保存最新的值守规则。", 409)
    return product, rule


class Watch:
    def __init__(self, window, data, reader, product, rule):
        self.window, self.reader = window, reader
        self.slot = data.slot
        self.peer_key = ""
        self.product, self.rule, self.qty = product, rule, data.qty
        self.policy = duty_rules.Policy.model_validate_json(rule["policy"])
        self.policy._shared = rule["shared"]
        self.delay = data.delay_seconds
        self.send_after = 0
        self.records = []
        self.token = secrets.token_hex(16)
        self.rev = 1
        self.thread = self.cursor = ""
        self.seen = {}
        self.received = self.sent = self.unread = 0
        self.incoming = 0
        self.busy = self.sending = False
        self.deadline = time.monotonic() + LIFETIME
        self.messages, self.turns, self.pending = [], [], []
        self.history = self.proposal = None
        self.status, self.hint = "watching", "仅为监听开始后的新咨询拟稿，发送前请本人核对。"
        self.lock = asyncio.Lock()
        self.task = None
        self.cleanup = None

    def note(self, event, detail):
        # Use fixed UI descriptions only. No account labels, message bodies or model responses.
        self.records.insert(0, dict(at=int(time.time()), event=event, detail=detail))
        del self.records[30:]

    def view(self):
        active = self.status in ("watching", "auto", "human")
        external = self.rule["enabled"] and active
        now = time.monotonic()
        return dict(status=self.status, hint=EXTERNAL if external else self.hint,
                    records=self.records[:], received=self.incoming, sent=self.sent,
                    delay_seconds=self.delay, wait_seconds=max(0, math.ceil(self.send_after - now)),
                    remaining_seconds=max(0, math.ceil(self.deadline - now)) if active else 0,
                    token=self.token, rev=self.rev, product_id=self.product["id"], qty=self.qty,
                    thread=hashlib.sha256(self.thread.encode()).hexdigest()[:8] if self.thread else "",
                    messages=self.messages[-30:], draft=self.proposal["reply"] if self.proposal else "",
                    unread=self.unread, busy=self.busy or self.sending,
                    can_auto=active and not (self.rule["enabled"] or self.busy or self.sending))

    def reset(self, status, hint):
        self.rev += 1
        self.status, self.hint = status, hint
        self.send_after = 0
        self.note({"lost":"监听失效", "human":"人工接管", "watching":"恢复拟稿"}[status], hint)
        self.turns.clear()
        self.pending.clear()
        self.history = self.proposal = None

    def lose(self, hint=LOST):
        if self.status == "lost":
            return
        self.reset("lost", UNKNOWN if self.sending else hint)
        self.cleanup = asyncio.create_task(self.release(self.reader))
        self.reader = None
        self.messages.clear()
        self.seen.clear()
        self.thread = self.cursor = ""
        self.sending = self.busy = False
        self.unread = 0

    async def release(self, reader):
        # Let Reader.send finish clearing any prepared text before disposal.
        async with self.lock:
            await _close(reader)

    def stop(self):
        self.lose()
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()

    def takeover(self, hint="已由人工接管。再次启用自动回复时，只处理后续新消息。"):
        if self.sending:
            self.lose(UNKNOWN)
        elif self.status != "lost":
            self.reset("human", hint)

    def check(self, rev):
        if self.rev != rev or self.window.watches.get(self.slot) is not self or self.status == "lost":
            raise Superseded()
        if time.monotonic() >= self.deadline:
            self.lose("本次监听已满 30 分钟，请核对当前会话后重新监听。")
            raise Superseded()
        if (self.window.status != "connected" or self.window.page(self.slot) is None
                or getattr(self.reader, "peer_key", self.thread) != self.peer_key
                or personal_browser.debug_enabled()):
            raise ValueError
        _, rule = _settings(self.window, self.product["id"], self.product["version"])
        if rule != self.rule:
            raise ValueError

    def allowed(self, rev):
        try:
            self.check(rev)
            return (not self.rule["enabled"] and not self.busy and self.sent < MAX_SENDS
                    and self.status in ("watching", "auto") and self.proposal is not None
                    and time.monotonic() < self.expires)
        except Exception:
            return False

    async def snapshot(self):
        frame = await asyncio.wait_for(self.reader.snapshot(), 5)
        if not frame["thread"] or not isinstance(frame["thread"], str):
            raise ValueError
        if self.thread and self.thread != frame["thread"]:
            raise ValueError
        return frame

    def merge(self, frame, *, baseline=False, echo=None):
        """Require a continuous visible tail. Missing anchors never mean a new chat."""
        self.thread = frame["thread"]
        rows = frame["events"]
        ids = [e["id"] for e in rows]
        if not ids or len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError
        offset = ids.index(self.cursor) + 1 if self.cursor else 0
        stamps = {e["id"]: (e["role"], hashlib.sha256(e["text"].encode()).digest()) for e in rows}
        for key in ids[:offset]:
            if key in self.seen and self.seen[key] != stamps[key]:
                raise ValueError
        added = rows[offset:]
        if any(e["id"] in self.seen for e in added):
            raise ValueError
        self.seen.update((key, stamps[key]) for key in ids[offset:])
        self.cursor = ids[-1] if ids else ""
        self.unread, self.busy = frame["unread"], frame["busy"]
        if baseline:
            self.note("开始监听", "已跳过已有记录，仅为后续新咨询拟稿。")
            if self.busy:
                self.takeover("检测到输入框有内容，已切换到人工处理。")
            return
        self.received += len(added)
        count = sum(e["role"] == "buyer" for e in added)
        self.incoming += count
        if count:
            self.note("收到咨询", f"新增 {count} 条买家消息。")
        if self.received >= MAX_EVENTS:
            self.lose("已达到本轮消息数量上限，请在官网核对后重新监听。")
            return
        if echo is not None:
            reply = self.proposal["reply"]
            if (not added or added[0]["id"] != echo or added[0]["role"] != "seller"
                    or added[0]["text"] != reply):
                raise ValueError
            self.history = self.proposal["history"]
            self.remember(reply)
            self.sending = False
            self.sent += 1
            self.hint = "官网已显示本次回复。"
            self.note("网页回显", self.hint)
        if added:
            if self.proposal and echo is None:
                self.note("取消旧建议", "会话出现新消息，之前的建议不再发送。")
            self.send_after = 0
            self.rev += 1
            self.proposal = None
        if self.busy and self.status != "human":
            self.takeover("检测到本人正在输入，已停止拟稿和发送。")
        for event in added:
            role, text = event["role"], event["text"]
            safe = role in ("buyer", "seller") and live_reply.safe_text(text)
            self.messages.append(dict(role=role if role in ("buyer", "seller") else "other",
                                      text=text if safe else HIDDEN))
            if event["id"] == echo or self.status == "human":
                continue
            if role == "seller":
                self.takeover("检测到本人已在官网发言，后续由人工处理。")
            elif not safe:
                self.takeover("消息包含敏感或无法识别的内容，请在官网核对。")
            else:
                self.pending.append(text)
                self.hint = "正在核对最新咨询。"
        if self.pending and (len(self.pending) > 8 or not live_reply.safe_text("\n".join(self.pending))):
            # Details split between otherwise innocuous chat bubbles must stay private.
            for row in self.messages[-len(self.pending):]:
                row["text"] = HIDDEN
            self.takeover("连续消息较多或包含敏感内容，请在官网处理。")
        self.messages = self.messages[-30:]
        if self.sent >= MAX_SENDS:
            self.lose("已完成本轮 20 次发送，请核对后重新监听。")

    def remember(self, reply=""):
        self.turns.extend(dict(role="buyer", text=t) for t in self.pending)
        if reply:
            self.turns.append(dict(role="seller", text=reply))
        self.turns = self.turns[-8:]
        self.pending.clear()

    async def read(self, rev, echo=None):
        if self.rev != rev or self.window.watches.get(self.slot) is not self:
            raise Superseded()
        frame = await self.snapshot()
        self.check(rev)
        self.merge(frame, echo=echo)

    async def decide(self, rev):
        text = "\n".join(self.pending)
        try:
            result = await asyncio.wait_for(asyncio.to_thread(
                live_reply.decide, self.product, self.policy, text, self.qty,
                self.history, list(self.turns)), 10)
        except Exception:
            if self.rev == rev:
                self.takeover("无法及时生成建议，请在官网处理。")
            return
        # New input while the model was running supersedes this proposal.
        await self.read(rev)
        if self.rev != rev:
            return
        self.rev += 1
        intent = result.get("intent")
        reason = intent if intent in {"关键词", "通用关键词", "复述上文", "商品说明", "价格咨询",
                                      "语义匹配", "欢迎语", "发货咨询", "交付咨询"} else "本地规则"
        if result["action"] == "silent":
            self.remember()
            self.hint = "当前规则无需回复，继续监听。"
            self.note("静默", f"{reason}，本轮不回复。")
        elif result["action"] != "reply" or not live_reply.safe_text(result["reply"]):
            self.takeover("此次咨询需要人工核实，已停止自动回复。")
        else:
            self.proposal = result
            self.expires = time.monotonic() + DRAFT_SECONDS
            self.hint = "已为最新咨询拟稿，请核对后发送。"
            self.note("生成建议", reason)
            if self.status == "auto" and self.delay:
                self.send_after = time.monotonic() + self.delay
                self.hint = "正在等待自动回复。新消息会取消本次建议，接管可停止发送。"
                self.note("等待发送", f"{self.delay} 秒后重新核对会话。")
            elif self.status == "auto":
                await self.send(self.rev)

    async def send(self, rev):
        await self.window.request("verify")
        await self.read(rev)
        if self.rev != rev:
            return
        if not self.allowed(rev):
            self.takeover("建议已过期或不再适用，请在官网处理。")
            return
        self.sending = True
        self.send_after = 0
        self.hint = "正在核对官网回显，请勿重复发送。"
        self.note("尝试发送", "自动回复" if self.status == "auto" else "手动确认")
        echo = await asyncio.wait_for(self.reader.send(
            self.thread, self.cursor, self.proposal["reply"], lambda: self.allowed(rev)), 15)
        if not echo:
            raise ValueError
        await self.read(rev, echo)

    async def step(self, action=""):
        rev = self.rev
        try:
            self.check(rev)
            if self.proposal and time.monotonic() >= self.expires:
                self.takeover("回复建议已过期，请在官网处理。")
                return
            if action == "send":
                await self.send(rev)
                return
            if action in ("auto", "resume"):
                await self.window.request("verify")
            await self.read(rev)
            if action == "resume":
                if self.busy or self.rev != rev or self.status != "human":
                    self.takeover("会话已有变化，请核对后再恢复拟稿。")
                else:
                    self.reset("watching", "只为之后的新咨询拟稿，发送仍需单独确认。")
            elif action == "auto":
                if self.busy or self.rev != rev:
                    self.takeover("会话已有变化，请核对后再启用自动回复。")
                else:
                    self.pending.clear()
                    self.proposal = None
                    self.rev += 1
                    self.status, self.hint = "auto", "仅自动回复此后收到的新咨询。"
                    self.note("开启自动回复", self.hint)
            elif (self.rev == rev and self.status == "auto" and self.proposal
                  and self.send_after and time.monotonic() >= self.send_after):
                await self.send(rev)
            elif self.rev == rev and self.pending and not self.proposal:
                # Wait for one quiet poll to combine adjacent buyer messages.
                await self.decide(rev)
        except Superseded:
            pass
        except Exception:
            # Never expose browser/model exceptions or replay an uncertain click.
            self.lose()

    async def run(self):
        while self.status != "lost":
            await asyncio.sleep(POLL)
            async with self.lock:
                await self.step()


def _window(request, key, data=None):
    window, state = personal._context(request, key, data.account_version if data else None)
    if not window or state["status"] != "connected" or not state["bound"]:
        if data:
            db.problem("请先登录并核对个人账号。", 409)
        return None
    if data and (window.version != data.account_version or window.session != data.session):
        db.problem("登录窗口已变化，请刷新。", 409)
    return window


@router.get("/{account_id}")
async def status(account_id: assist.Id, request: Request, slot: int = Query(1, ge=1, le=3)):
    return _result(_window(request, account_id), slot)


@router.post("/{account_id}/{action}")
async def execute(account_id: assist.Id,
                  action: Literal["open", "watch", "auto", "resume", "takeover", "takeover_all", "stop", "send"],
                  data: Action, request: Request):
    window = _window(request, account_id, data)
    slot = data.slot
    current = window.watches.get(slot)
    stale = "监听状态已变化，请刷新后再操作。"
    if action != "watch" and data.model_fields_set & {"product_id", "version", "qty", "delay_seconds"}:
        db.problem("修改规格、数量或延时前请先停止监听。", 422)
    if action == "takeover_all":
        # Invalidate watches still waiting for a profile check or the initial DOM snapshot.
        window.takeover_epoch += 1
        for watch in window.watches.values():
            watch.takeover()
        return _result(window, slot)
    if (current.token if current else "") != data.token:
        db.problem(stale, 409)
    if action == "open":
        await window.request("messages", slot)
        if _window(request, account_id, data) is not window or window.page(slot) is None:
            db.problem("当前消息标签页没有打开，请重试。", 409)
        return _result(window, slot)
    if action not in ("takeover", "stop") and (current.rev if current else 0) != data.rev:
        db.problem(stale, 409)
    if action == "watch":
        if not (data.product_id and data.version and data.qty):
            db.problem("请选择商品规格与数量。", 422)
        if current and current.status != "lost":
            db.problem("请先停止当前监听。", 409)
        page = window.page(slot)
        if page is None:
            db.problem("请先打开当前消息标签页。", 409)
        epoch = window.takeover_epoch
        product, rule = _settings(window, data.product_id, data.version)
        nickname = await window.request("verify")
        if (_window(request, account_id, data) is not window or window.page(slot) is not page
                or window.takeover_epoch != epoch or window.watches.get(slot) is not current):
            db.problem(stale, 409)
        reader = None
        try:
            try:
                reader = live_page.Reader(page, nickname)
                watch = Watch(window, data, reader, product, rule)
                watch.merge(await watch.snapshot(), baseline=True)
                watch.peer_key = getattr(reader, "peer_key", watch.thread)
                if not isinstance(watch.peer_key, str) or not watch.peer_key:
                    raise ValueError
            except live_page.LayoutError as exc:
                db.problem(exc.hint, 409)
            except Exception:
                db.problem("请在官网打开并选中一个可核对的会话。", 409)
            if (_window(request, account_id, data) is not window or window.watches.get(slot) is not current
                    or window.takeover_epoch != epoch or page is not window.page(slot)
                    or _settings(window, data.product_id, data.version)[1] != rule):
                db.problem(stale, 409)
            # Check and reserve synchronously after the final await: two concurrent
            # starts for the same buyer cannot both claim the conversation.
            if any(window.page(number) is not None and other.status != "lost"
                   and other.peer_key == watch.peer_key for number, other in window.watches.items()):
                db.problem("其他消息标签页已监听同一买家，请先停止原监听。", 409)
            window.watches[slot] = watch
            watch.task = asyncio.create_task(watch.run())
            return _result(window, slot)
        except BaseException:
            if reader is not None:
                await _close(reader)
            raise
    if not current:
        db.problem(stale, 409)
    if action == "stop":
        current.stop()
        del window.watches[slot]
        return _result(window, slot)
    if action == "takeover":
        current.takeover()
        return _result(window, slot)
    async with current.lock:
        if current.rule["enabled"] and action != "resume":
            db.problem(EXTERNAL, 409)
        if (window.watches.get(slot) is not current or current.rev != data.rev or current.busy
                or current.sending or window.page(slot) is None):
            db.problem(stale, 409)
        if (action == "send" and (current.status != "watching" or not current.proposal)
                or action == "resume" and current.status != "human"
                or action == "auto" and current.status not in ("watching", "human")):
            db.problem(stale, 409)
        await current.step(action)
    if _window(request, account_id, data).watches.get(slot) is not current:
        db.problem(stale, 409)
    return _result(window, slot)
