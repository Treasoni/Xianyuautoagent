"""Per-login unread inbox. Selection requires a manual ticket or an explicit reception grant."""
import asyncio
from dataclasses import dataclass
import math
import secrets
import time

from . import db, live_page, personal_browser

MAX_ITEMS = 60
MAX_AGE = 16
PICK_SECONDS = 120


@dataclass(repr=False)
class Candidate:
    id: str
    key: str
    slot: int
    position: int
    unread: int
    first: float
    fresh: bool
    recent: bool = False


def _active(window):
    pending = {key for key, until in window.picked.values() if until > time.monotonic()}
    return pending | {w.peer_key for w in window.watches.values() if w.status != "lost"}


class Finder:
    """Refresh from the already open tabs after each successful owner observation."""
    def __init__(self):
        self.items = {}
        self.last = None
        self.status = "scanning"
        self.next_check = 0
        self.failures = 0

    def unavailable(self, waiting=False):
        self.status = "waiting" if waiting else "retry"
        self.items.clear()  # a pre-outage selection may never be reused
        self.last = None
        self.failures = min(4, self.failures + 1)
        self.next_check = 0 if waiting else time.monotonic() + 2 ** self.failures

    async def refresh(self, window, nickname):
        if window.picking or time.monotonic() < self.next_check:
            return
        tabs = [(n, p) for n in (1, 2, 3) if (p := window.page(n)) is not None]
        if not tabs or personal_browser.debug_enabled():
            self.unavailable(waiting=not tabs)
            return

        async def read(n, page):
            try:
                rows = await asyncio.wait_for(live_page.discover(page, nickname), 2.5)
                if page is window.page(n):
                    return rows
            except Exception:
                pass  # never include a DOM exception or an untrusted page string
            return None

        groups = await asyncio.gather(*(read(n, p) for n, p in tabs))
        if window.finder is not self or window.picking:
            return
        if all(rows is None for rows in groups):
            self.unavailable()
            return
        now = time.monotonic()
        old = {obj.key: obj for obj in self.items.values()}
        found = {}
        skip = _active(window)
        for (n, _), rows in zip(tabs, groups):
            for row in rows or ():
                key, pos, unread = row["peer_key"], row["position"], row["unread"]
                if key in skip or key in found or pos < 1 or unread < 1:
                    continue
                # Retain a ticket only while the unread set is continuous. Row
                # changes invalidate open confirmation dialogs, even after reorder.
                prior = old.get(key)
                same = prior and (prior.slot, prior.position, prior.unread) == (n, pos, unread)
                ticket = prior.id if same else secrets.token_hex(16)
                found[key] = Candidate(ticket, key, n, pos, unread, prior.first if prior else now,
                                       prior.fresh if prior else self.last is not None,
                                       row.get("recent") is True)
                if len(found) >= MAX_ITEMS:
                    break
            if len(found) >= MAX_ITEMS:
                break
        self.items = {v.id: v for v in found.values()}
        self.last, self.status, self.failures, self.next_check = now, "ready", 0, 0

    def ready(self):
        return self.status == "ready" and self.last is not None and time.monotonic() - self.last < MAX_AGE


def view(window):
    finder = window.finder if window else None
    state, rows, age = "off", [], None
    now = time.monotonic()
    if finder:
        state = finder.status
        if finder.last is not None:
            age = int(max(0, now - finder.last))
        if state == "ready":
            if not finder.ready():
                state = "retry"
            else:
                skip = _active(window)
                rows = [dict(id=v.id, slot=v.slot, position=v.position, unread=v.unread,
                             age_seconds=int(now - v.first), fresh=v.fresh)
                        for v in finder.items.values() if v.key not in skip and window.page(v.slot) is not None]
                rows.sort(key=lambda v: (not v["fresh"], v["age_seconds"]))
    hint = {"off": "开启后仅检查已打开标签里的未读标记。",
            "scanning": "正在读取官网会话列表。",
            "waiting": "请打开官网消息标签，等待列表加载。",
            "ready": "仅列出已加载的普通未读会话，未自动打开或发送。",
            "retry": "列表读取中断，正在重试。请核对官网网络和登录状态。"}[state]
    picked = window.picked if window else {}
    return dict(enabled=bool(finder), status=state, age_seconds=age, hint=hint, items=rows,
                picked_seconds=[max(0, math.ceil(picked.get(n, ("", 0))[1] - now)) for n in (1, 2, 3)])


async def execute(window, action, data, admin_active):
    if window.reception and action != "discover":
        db.problem("请先停止新客接待，再手动选择会话或关闭发现。", 409)
    slot = data.slot
    if (action == "pick") != ("candidate" in data.model_fields_set) or action == "pick" and not data.candidate:
        db.problem("请核对未读会话编号。", 422)
    if action == "undiscover":
        window.finder = None
        window.picked.clear()
        window.takeover_epoch += 1
        return
    watch = window.watches.get(slot)
    if (data.token, data.rev) != ((watch.token, watch.rev) if watch else ("", 0)):
        db.problem("会话状态已变化，请刷新。", 409)
    window.validate()
    if action == "discover":
        if not any(window.page(n) is not None for n in (1, 2, 3)):
            db.problem("请先打开一个官网消息标签。", 409)
        if window.finder is None:
            window.finder = Finder()
            window.wake.set()
        return

    stale = "未读已变化或已有监听，请回到官网核对，系统不会自动重试。"
    finder = window.finder
    item = finder.items.get(data.candidate) if finder else None
    if (window.picking or watch or not item or not finder.ready()
            or item.key in _active(window) or window.page(item.slot) is None):
        db.problem(stale, 409)
    window.picking = True
    source = window.page(item.slot)
    window.takeover_epoch += 1
    epoch = window.takeover_epoch
    window.picked.pop(slot, None)
    # One ticket, one attempt. No automatic fallback to a different row.
    finder.items.pop(item.id)
    try:
        # "messages" already performs a fresh owner check after opening the
        # target tab. Its in-memory result avoids a third profile reload.
        nickname = await window.request("messages", slot)
        page = window.page(slot)

        def current():
            window.validate()
            return (admin_active() and window.finder is finder and window.takeover_epoch == epoch
                    and window.status == "connected" and window.session == data.session
                    and page is not None and page is window.page(slot) and slot not in window.watches
                    and source is window.page(item.slot) and finder.ready()
                    and item.key not in _active(window) and not personal_browser.debug_enabled())

        if page is not source and current():
            await asyncio.wait_for(live_page.wait_inbox(page, nickname), 3)
        if not current():
            db.problem(stale, 409)
        rows = await asyncio.wait_for(live_page.discover(source, nickname), 3)
        if not any(row["peer_key"] == item.key and row["position"] == item.position
                   and row["unread"] == item.unread for row in rows):
            db.problem(stale, 409)
        if not current():
            db.problem(stale, 409)
        await asyncio.wait_for(live_page.open_unread(page, nickname, item.key, allowed=current), 6)
        if not current():
            db.problem(stale, 409)
        window.picked[slot] = (item.key, time.monotonic() + PICK_SECONDS)
    except Exception:
        db.problem(stale, 409)
    finally:
        window.picking = False
        window.wake.set()
