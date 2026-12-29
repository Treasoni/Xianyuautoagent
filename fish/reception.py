"""Opt-in, window-scoped reception. No login material, raw identifiers or chat history on disk."""
import asyncio
from contextlib import suppress
from dataclasses import dataclass
import time
from typing import Literal

from pydantic import Field

from . import assist, db, discovery, duty, duty_rules, live_experts, live_page, live_reply, personal_browser

IDLE_SECONDS = 60
WAIT_SECONDS = 90
MAX_KEYS = 2048


class Entry(assist.Payload):
    product_id: assist.Id
    version: assist.Version
    mode: Literal["manual", "draft", "auto"]
    clarify: bool = False


class Config(assist.Payload):
    revision: duty.Revision
    delay_seconds: int = Field(default=8, ge=0, le=30)
    entries: list[Entry] = Field(max_length=500)


@dataclass
class Ticket:
    key: str
    first: float
    count: int
    new: int


def catalog(window, config):
    """Pin the mapping, siblings and rules together. Unselected siblings still prevent guessing."""
    with assist._tx() as conn:
        window.check(conn)
        shared_rev, shared = duty.shared_keywords(conn, window.key, window.version)
        rows = db.rows(conn, """SELECT p.*, l.provider_item, l.mapping_version, l.version AS linked_version,
            r.revision, r.policy, r.enabled FROM products p
            LEFT JOIN listing_links l ON l.product_id=p.id
            LEFT JOIN duty_rules r ON r.product_id=p.id AND r.version=p.version
                AND r.account_id=p.account_id AND r.account_version=?
            WHERE p.account_id=? ORDER BY p.id""", (window.version, window.key))
    by_id = {row["id"]: row for row in rows}
    selected, item_ids = {}, set()
    for entry in config.entries:
        row = by_id.get(entry.product_id)
        if entry.product_id in selected or not row or entry.version != row["version"]:
            db.problem("商品重复、已更新或不属于当前档案。", 409)
        selected[entry.product_id] = entry
        if entry.mode == "manual":
            continue
        if row["linked_version"] != entry.version or not row["policy"]:
            db.problem("请先在只读核对中关联商品编号，并为接待规格保存最新值守规则。", 409)
        if row["enabled"] and entry.mode == "auto":
            db.problem("已有外部回复的规格只能拟稿或交人工。", 409)
        item_ids.add(row["provider_item"])
    if not item_ids:
        db.problem("请至少选择一个自动回复或仅拟稿的规格。", 422)
    result = {}
    for row in rows:
        item = row["provider_item"]
        if item in item_ids:
            row["entry"] = selected.get(row["id"])
            row["shared_revision"], row["shared"] = shared_rev, shared
            result.setdefault(item, []).append(row)
    return result


def view(window):
    service = window.reception if window else None
    return dict(enabled=bool(service), revision=window.reception_revision if window else 0,
                entries=[entry.model_dump() for entry in service.config.entries] if service else [],
                delay_seconds=service.config.delay_seconds if service else 8,
                waiting=len(service.waiting) if service else 0,
                oldest_seconds=max((int(time.monotonic()-t.first) for t in service.waiting.values()),
                                   default=0) if service else 0,
                opened=service.opened if service else 0, review=window.reception_review if window else 0,
                hint=window.reception_hint if window else "请先登录并打开官网消息。")


def stop(window, reason="已停止新客接待。已有接待会话转人工。"):
    service = window.reception
    # A stop overtaking a slower, previously confirmed start must invalidate that start too.
    window.reception_revision += 1
    if service:
        window.reception = None
        window.reception_hint = reason
        for watch in list(window.watches.values()):
            if watch.managed is service:
                watch.takeover(reason)
                watch.managed = None
                watch.retired = True


def configure(window, data, enable):
    config = data.reception
    if config is None:
        db.problem("缺少接待设置。", 422)
    if not enable:
        # The session and owner are already verified. A safety stop from a
        # second admin tab wins over an in-flight edit in this same window.
        stop(window)
        return
    if config.revision != window.reception_revision:
        db.problem("接待设置已变化，请刷新重试。", 409)
    if window.picking or window.recovering or personal_browser.debug_enabled():
        db.problem("正在打开会话或核对账号，暂不能更改接待。", 409)
    if not any(window.page(i) is not None for i in (1, 2, 3)):
        db.problem("请先打开一个官网消息标签页。", 409)
    service = Reception(window, config)
    stop(window)
    window.finder = discovery.Finder()
    window.picked.clear()
    window.takeover_epoch += 1
    window.reception = service
    window.reception_hint = "正在记录已有未读，首次扫描不会打开聊天。"
    window.wake.set()


def policy(row):
    result = duty_rules.Policy.model_validate_json(row["policy"])
    result._shared = row["shared"]
    return result


def rule(row):
    return {k: row[k] for k in ("revision", "policy", "enabled", "shared_revision", "shared")}


def decide(watch):
    """Bind only exact variants and reset pricing when the order basis changes."""
    group = watch.managed.groups[watch.item_id]
    current = "\n".join(watch.pending)
    text = "\n".join(filter(None, (watch.clarification, current)))
    if live_reply.risky_question(text):
        return {"action": "handoff"}
    selected = live_experts.match(group, text, watch.product["id"])
    qty = live_experts.quantity(text, watch.qty)
    if not selected:
        if watch.asked or not all(p["entry"] and p["entry"].mode == "auto"
                                  and p["entry"].clarify for p in group):
            return {"action": "handoff"}
        return duty_rules._result({}, "reply", "规格澄清", "", live_experts.CLARIFY)
    row = next(p for p in group if p["id"] == selected)
    entry = row["entry"]
    if not entry or entry.mode == "manual" or row["linked_version"] != row["version"]:
        return {"action": "handoff"}
    if selected != watch.product["id"] or qty != watch.qty:
        watch.history = None
        watch.turns.clear()
    watch.product, watch.rule, watch.qty, watch.policy = row, rule(row), qty, policy(row)
    if entry.mode != "auto" or row["enabled"]:
        watch.status = "watching"
    return None


class Reception:
    def __init__(self, window, config):
        self.window, self.config = window, config
        self.groups = catalog(window, config)
        self.task = None
        self.waiting = {}
        self.seen = {}
        self.handled = set()
        self.parked = set()
        self.baseline = True
        self.opened = 0

    def valid(self):
        w = self.window
        if w.reception is not self or w.status != "connected" or w.recovering or personal_browser.debug_enabled():
            return False
        w.validate()
        if catalog(w, self.config) != self.groups:
            return False
        return True

    def review(self, hint):
        self.window.reception_review += 1
        self.window.reception_hint = hint

    def observe(self):
        """Only a continuous observation has a trustworthy unread delta."""
        w = self.window
        f = w.finder
        if not f or not f.ready():
            self.baseline = True
            if self.waiting:
                w.reception_review += len(self.waiting)
            self.waiting.clear()
            w.reception_hint = "网页列表中断，恢复时先重新核对已有未读。"
            return
        try:
            if not self.valid():
                raise ValueError
        except Exception:
            stop(w, "商品关联、规则或登录状态已变化，接待已停止，请重新核对。")
            return
        if w.picking or self.task and not self.task.done():
            return
        if self.baseline:
            self.seen = {c.key: c.unread for c in f.items.values()}
            self.baseline = False
            w.reception_hint = "接待中，已跳过开启前的未读。"
            return
        now = time.monotonic()
        visible = {c.key: c for c in f.items.values()}
        # For a finished, automatically rotated chat, require one complete clean
        # scan with no unread badge before accepting a new turn. Never transfer
        # pricing history between tabs based on the visible alias.
        for key in self.parked.difference(visible):
            self.parked.remove(key)
            self.handled.discard(key)
            self.seen.pop(key, None)
        for key in tuple(self.waiting):
            if key not in visible or now - self.waiting[key].first > WAIT_SECONDS:
                del self.waiting[key]
                self.handled.add(key)
                self.review("排队未读已变化或等待过久，请到官网核对。")
        for key, item in visible.items():
            previous = self.seen.get(key, 0)
            self.seen[key] = item.unread
            if key in self.handled or previous == item.unread:
                continue
            ticket = self.waiting.get(key)
            delta = item.unread - previous + (ticket.new if ticket else 0)
            if not item.recent or item.unread < previous or not 1 <= delta <= 8:
                self.handled.add(key)
                self.waiting.pop(key, None)
                self.review("无法确定新消息时间或条数，请到官网核对。")
                continue
            self.waiting[key] = Ticket(key, ticket.first if ticket else now, item.unread, delta)
        if len(self.seen) > MAX_KEYS:
            stop(w, "本轮已核对大量会话，请检查未读并重新开启接待。")
            return
        if self.waiting:
            first = min(self.waiting.values(), key=lambda t: t.first)
            self.task = asyncio.create_task(self.dispatch(first, visible[first.key]))

    def idle(self, slot):
        w = self.window
        watch = w.watches.get(slot)
        if not watch:
            return not (slot in w.picked and w.picked[slot][1] > time.monotonic())
        return (watch.managed is self and watch.status == "auto" and not watch.pending and not watch.proposal
                and not watch.busy and not watch.sending and not watch.failures and not watch.lock.locked()
                and not watch.clarification and watch.sent and time.monotonic()-watch.activity >= IDLE_SECONDS)

    async def choose(self, nickname):
        w = self.window
        for slot in sorted((1, 2, 3), key=lambda s: (s in w.watches, w.page(s) is None)):
            if not self.idle(slot):
                continue
            page = w.page(slot)
            if page is None or await live_page.can_rotate(page, nickname):
                return slot
        return None

    async def dispatch(self, ticket, item):
        # Run outside the manager's observation coroutine. Window.request is served by that manager.
        from . import live
        w = self.window
        epoch, finder, source = w.takeover_epoch, w.finder, w.page(item.slot)
        reader = None
        if w.picking or w.reception is not self:
            return
        w.picking = True
        try:
            nickname = await w.request("verify")
            if w.reception is not self or w.takeover_epoch != epoch:
                return
            slot = await self.choose(nickname)
            if slot is None:
                if w.reception is self:
                    w.reception_hint = "没有空闲标签，已排队。请先处理接管、待发送或失效的会话。"
                return
            if not w.page(slot):
                if w.reception is not self or w.takeover_epoch != epoch:
                    return
                nickname = await w.request("prepare", slot)
                await asyncio.wait_for(live_page.wait_inbox(w.page(slot), nickname), 5)
            page = w.page(slot)
            def allowed():
                return (w.takeover_epoch == epoch and w.finder is finder and finder.ready()
                        and self.valid() and source is not None and source is w.page(item.slot)
                        and page is not None and page is w.page(slot) and self.idle(slot)
                        and ticket.key not in discovery._active(w))
            rows = await asyncio.wait_for(live_page.discover(source, nickname), 3)
            self.waiting.pop(ticket.key, None)
            self.handled.add(ticket.key)
            if not allowed() or not any(row["peer_key"] == item.key and row["position"] == item.position
                    and row["unread"] == ticket.count and row.get("recent") for row in rows):
                raise ValueError
            previous = w.watches.get(slot)
            if previous:
                # Never evict a tab if a new bubble appeared during the allocation.
                frame = await previous.snapshot()
                if (frame["busy"] or not frame["events"] or frame["events"][-1]["id"] != previous.cursor
                        or not await live_page.can_rotate(page, nickname)
                        or not allowed() or w.watches.get(slot) is not previous):
                    raise ValueError
                self.parked.add(previous.peer_key)
                previous.stop()
                del w.watches[slot]
            await asyncio.wait_for(live_page.open_unread(page, nickname, ticket.key, allowed=allowed,
                                   automatic=True, expected_unread=ticket.count), 6)
            if not allowed():
                raise ValueError
            self.opened += 1
            reader = live_page.Reader(page, nickname, picked_key=ticket.key, picked_count=ticket.new)
            frame = await asyncio.wait_for(reader.snapshot(), 6)
            rows = frame["events"]
            group = self.groups.get(frame.get("item_id"))
            if (not group or not allowed() or reader.peer_key != ticket.key or not rows
                    or rows[-1]["role"] != "buyer" or frame["busy"] or not frame["thread"]):
                raise ValueError
            active = [r for r in group if r["entry"] and r["entry"].mode != "manual"]
            base = active[0]
            action = live.Action(slot=slot, session=w.session, account_version=w.version,
                                 token="", rev=0, qty=1, continuous=True, delay_seconds=self.config.delay_seconds)
            watch = live.Watch(w, action, reader, base, rule(base))
            watch.managed, watch.item_id, watch.peer_key = self, frame["item_id"], ticket.key
            # A multi-variant chat has no selected product until the buyer identifies one.
            if len(group) > 1:
                watch.product = {"id": ""}
                watch.rule = dict(watch.rule, enabled=False)
            watch.status = "auto" if any(r["entry"].mode == "auto" for r in active) else "watching"
            watch.merge(frame, baseline=True, picked=True, count=ticket.new)
            w.watches[slot] = watch
            reader = None
            watch.task = asyncio.create_task(watch.run())
            w.reception_hint = f"已打开新咨询，正在会话 {slot} 核对。"
        except Exception:
            if w.reception is self:
                self.waiting.pop(ticket.key, None)
                self.handled.add(ticket.key)
                self.review("未能安全确认会话或商品，请在官网核对，本次不会重试打开。")
        finally:
            w.picking = False
            if reader:
                with suppress(Exception):
                    await asyncio.wait_for(reader.close(), 3)
