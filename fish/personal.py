"""Local owner-operated sign-in windows. No marketplace or adapter permissions."""
import asyncio
from collections import deque
from contextlib import closing, suppress
from dataclasses import dataclass, field
import hmac
import math
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from . import assist, db, discovery, identity, personal_browser

router = APIRouter(prefix="/personal")
LOGIN_SECONDS = 300
POLL_SECONDS = 1.5
CONNECTED_SECONDS = 4
TERMINAL = {"closed", "failed", "expired", "mismatch", "conflict"}
HINT = {
    "unavailable": "请在本机使用桌面版并安装 Chrome 或 Edge。",
    "idle": "请在新开的闲鱼官网窗口中扫码登录。",
    "opening": "正在打开独立的闲鱼官网窗口。",
    "waiting": "请在官网窗口用闲鱼 App 扫码，并在手机上确认。",
    "checking": "正在核对官网显示的本人账号，请保留登录窗口。",
    "verify": "请在官网窗口按平台提示完成验证。",
    "confirm": "请在官网核对本人昵称和头像，再确认关联。资料可能重复或变化，本机核对码仅供参考。",
    "connected": "已核对官网显示的个人资料。打开消息后可选择会话并单独启用实时客服。",
    "expired": "登录已过期或超时，请重新扫码。",
    "closed": "连接已断开。如需继续，请重新登录。",
    "failed": "无法核实官网登录状态。请关闭仍打开的专用窗口，检查浏览器和网络后重试。",
    "mismatch": "昵称或头像与档案或本次扫码不符，已关闭窗口。请核对账号及资料变更。",
    "conflict": "其他档案已关联相同的昵称和头像，请先核对原档案。",
}


def init(root: Path):
    # Only a per-installation key and one keyed digest per profile survive restart.
    with closing(sqlite3.connect(root / "assist.db")) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS personal_key (
                id INTEGER PRIMARY KEY CHECK(id=1), secret BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS personal_bindings (
                account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                digest BLOB NOT NULL UNIQUE);
        """)
        with conn:
            conn.execute("INSERT OR IGNORE INTO personal_key VALUES (1,?)", (secrets.token_bytes(32),))


class Action(assist.Payload):
    account_version: assist.Version
    session: str = Field(pattern=r"^(?:[a-f0-9]{32})?$")


class End(Exception):
    """Only fixed, non-sensitive status names cross the browser boundary."""


@dataclass(repr=False)
class Window:
    key: str
    version: int
    owner: str
    state: object
    session: str = field(default_factory=lambda: secrets.token_hex(16))
    status: str = "opening"
    identity: str = ""
    digest: bytes = b""
    deadline: float = field(default_factory=lambda: time.monotonic() + LOGIN_SECONDS)
    task: asyncio.Task | None = None
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    command: str = ""
    command_slot: int = 1
    reply: asyncio.Future | None = None
    inboxes: dict = field(default_factory=dict)
    watches: dict = field(default_factory=dict)
    takeover_epoch: int = 0
    finder: discovery.Finder | None = None
    picked: dict = field(default_factory=dict)
    picking: bool = False
    owner_until: float = math.inf
    recovering: bool = False
    reception: object | None = None
    reception_revision: int = 0
    reception_hint: str = "默认手动接待。"
    reception_review: int = 0

    def persistent(self):
        return self.status == "connected" and (self.finder is not None or any(
            w.continuous and w.status != "lost" for w in self.watches.values()))

    def may_continue(self, now):
        # Only a natural timeout, never revocation, can leave an explicitly
        # enabled desktop job running. This never authenticates a web request.
        return now >= self.owner_until and self.persistent()

    def page(self, slot):
        page = self.inboxes.get(slot)
        if page is not None and getattr(page, "is_closed", lambda: False)():
            self.inboxes.pop(slot)
            self.picked.pop(slot, None)
            if slot in self.watches:
                self.watches[slot].lose("官网消息标签页已关闭，请重新打开并核对会话。")
            return None
        return page

    def clear_inbox(self):
        self.takeover_epoch += 1
        self.reception = None
        self.finder = None
        self.picked.clear()
        for watch in self.watches.values():
            watch.stop()
        self.watches.clear()
        self.inboxes.clear()

    def check(self, conn):
        now = time.monotonic()
        if self.state.maintenance or (self.state.sessions.get(self.owner, 0) <= now and not self.may_continue(now)):
            raise End("closed")
        if self.status in TERMINAL:
            raise End(self.status)
        if self.status != "connected" and now >= self.deadline:
            raise End("expired")
        account = db.one(conn, "SELECT * FROM accounts WHERE id=?", (self.key,))
        if (not account or account["version"] != self.version or account["channel"] != "local"
                or account["blocked"] or assist._account(account)["expired"] or assist._paused(conn)):
            raise End("closed")

    def validate(self):
        with db.tx(False) as conn:
            if db.frozen(conn):
                raise End("closed")
        with assist._tx() as conn:
            self.check(conn)

    async def inspect(self, browser, command, *, fresh=False):
        status, marker, nickname = await asyncio.wait_for(browser.observe(fresh=fresh), 30)
        self.validate()
        if status in ("expired", "closed", "failed"):
            raise End(status)
        if status in ("waiting", "checking", "verify"):
            if command:
                raise End("expired")
            if self.status == "connected":
                self.deadline = time.monotonic() + LOGIN_SECONDS
                self.clear_inbox()
            self.status, self.identity = status, ""
            return
        if (status != "identified" or not re.fullmatch("profile:[0-9a-f]{64}", marker)
                or not isinstance(nickname, str) or not nickname.strip()):
            raise End("failed")
        if command and self.status != ("confirm" if command == "confirm" else "connected"):
            raise End("expired")
        with assist._tx(write=command == "confirm") as conn:
            self.check(conn)
            key = conn.execute("SELECT secret FROM personal_key").fetchone()[0]
            # This is a changeable profile comparison, never proof of an account ID.
            digest = hmac.digest(key, marker.encode("ascii"), "sha256")
            binding = db.one(conn, "SELECT digest FROM personal_bindings WHERE account_id=?", (self.key,))
            if (self.digest and digest != self.digest) or (binding and binding["digest"] != digest):
                raise End("mismatch")
            if not binding:
                if self.status == "connected":
                    raise End("closed")
                if db.one(conn, "SELECT 1 FROM personal_bindings WHERE digest=?", (digest,)):
                    raise End("conflict")
                if command == "confirm":
                    conn.execute("INSERT INTO personal_bindings VALUES (?,?)", (self.key, digest))
        self.digest = digest
        nickname = nickname.strip()
        first = nickname[0] if len(nickname) > 1 and nickname[0].isprintable() else ""
        last = nickname[-1] if len(nickname) > 2 and nickname[-1].isprintable() else ""
        self.identity = f"{first}***{last} · 本机核对码 {digest.hex()[:6]}"
        if self.status != "connected":
            self.status = "connected" if command == "confirm" else "confirm"
        if command in ("verify", "messages", "prepare") or (not command and self.finder):
            return nickname

    async def request(self, command, slot=1):
        # All three inboxes share the owner's profile tab. Each queued command
        # must get its own fresh check, even if the previous caller was cancelled.
        while self.reply is not None:
            await asyncio.shield(self.reply)
        required = "confirm" if command == "confirm" else "connected"
        if self.status != required or self.command or self.recovering:
            db.problem("登录状态已变化或正在核对，请稍后刷新。", 409)
        self.command, self.command_slot = command, slot
        self.reply = asyncio.get_running_loop().create_future()
        self.wake.set()
        result = await asyncio.shield(self.reply)
        if result is False:
            db.problem("无法打开这个消息标签页，请检查官网后重试。", 409)
        return result

    def respond(self, nickname=None):
        if self.reply and not self.reply.done():
            self.reply.set_result(nickname)
        self.reply, self.command = None, ""


class Manager:
    """One owner task per profile serializes observations and explicit commands."""
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.windows: dict[str, Window] = {}
        self.ended: dict[str, str] = {}
        self.starts = deque()

    def start(self, window):
        now = time.monotonic()
        while self.starts and self.starts[0] <= now - 60:
            self.starts.popleft()
        if len(self.windows) >= 3 or len(self.starts) >= 6:
            db.problem("最多同时打开三个窗口，每分钟最多启动六次。请关闭不用的窗口或稍后重试。", 429)
        self.starts.append(now)
        window.owner_until = window.state.sessions.get(window.owner, math.inf)
        self.windows[window.key] = window
        window.task = asyncio.create_task(self._run(window))

    async def _run(self, window):
        browser, final = None, "closed"
        try:
            window.validate()
            browser = await asyncio.wait_for(personal_browser.open_browser(), 50)
            while True:
                # A command arriving mid-observation must use a fresh observation.
                command = window.command
                window.wake.clear()
                window.validate()
                if window.may_continue(time.monotonic()):
                    for watch in window.watches.values():
                        if not watch.continuous and watch.status != "lost":
                            watch.lose("工作台登录已过期，已停止本次限时监听。")
                nickname = await self._observe(window, browser, command)
                if command in ("messages", "prepare"):
                    slot = window.command_slot
                    try:
                        if command == "prepare":
                            opening = browser.messages(slot, background=True)
                        else:
                            opening = browser.messages() if slot == 1 else browser.messages(slot)
                        page = await asyncio.wait_for(opening, 30)
                        if page is None and slot == 1:
                            page = getattr(browser, "inbox", None)
                    except Exception:
                        # A tab navigation failure is isolated to this slot.
                        if slot in window.watches:
                            window.watches[slot].lose()
                        window.respond(False)
                        continue
                    window.validate()
                    nickname = await window.inspect(browser, command, fresh=True)
                    if page is not window.page(slot):
                        window.picked.pop(slot, None)
                        if slot in window.watches:
                            window.watches[slot].lose("官网消息窗口已变化，请选中会话后重新监听。")
                    window.inboxes[slot] = page
                if command:
                    window.respond(nickname)
                elif window.finder and nickname and not window.command:
                    await window.finder.refresh(window, nickname)
                    if window.reception and not window.picking:
                        window.reception.observe()
                del nickname
                delay = CONNECTED_SECONDS if window.status == "connected" else POLL_SECONDS
                with suppress(TimeoutError):
                    await asyncio.wait_for(window.wake.wait(), delay)
        except End as exc:
            final = exc.args[0]
        except TimeoutError:
            final = "expired"
        except Exception:
            # Browser exceptions may contain account details and full URLs.
            final = "failed"
        finally:
            window.clear_inbox()
            if window.status not in TERMINAL:
                window.status, window.identity = final, ""
            try:
                if browser:
                    await asyncio.wait_for(browser.close(), 10)
            except Exception:
                window.status = "failed"
            finally:
                self._retire(window)

    async def _observe(self, window, browser, command):
        # Only a passive identity check may retry. Never replay a browser action.
        for delay in (2, 4, 8, 16, 30, 0):
            try:
                name = await window.inspect(browser, command, fresh=bool(command) or window.recovering)
                window.recovering = False
                return name
            except (personal_browser.ProfileUnavailable, TimeoutError):
                if not delay or command or not window.persistent():
                    raise End("failed") from None
                if not window.recovering:
                    window.recovering = True
                    window.takeover_epoch += 1
                    window.picked.clear()
                    if window.finder:
                        window.finder.unavailable()
                    if window.reception:
                        from .reception import stop
                        stop(window, "官网连接中断，已停止接待，请重新核对。")
                    for watch in window.watches.values():
                        watch.takeover("官网连接中断，已转人工。恢复后请核对会话。")
                    if window.command:
                        window.respond(False)
                await asyncio.sleep(delay)
                window.validate()

    def _retire(self, window):
        if self.windows.get(window.key) is window:
            del self.windows[window.key]
            self.ended[window.key] = window.status
        window.respond()

    async def stop(self, window, status="closed"):
        window.clear_inbox()
        if window.status not in TERMINAL:
            window.status, window.identity = status, ""
            window.task.cancel()
        await asyncio.gather(window.task, return_exceptions=True)
        self._retire(window)  # The task may have been cancelled before its first instruction.

    async def revalidate(self):
        invalid = []
        for window in self.windows.values():
            try:
                window.validate()
            except End as exc:
                invalid.append((window, exc.args[0]))
            except sqlite3.Error:
                invalid.append((window, "closed"))
        await asyncio.gather(*(self.stop(w, status) for w, status in invalid))

    async def shutdown(self):
        await asyncio.gather(*(self.stop(w) for w in self.windows.values()))

    async def logout(self, owner):
        # Revoke every affected job before waiting for any browser to close.
        closing = [w for w in self.windows.values() if w.owner == owner or w.may_continue(time.monotonic())]
        for window in closing:
            window.owner_until = math.inf
            window.clear_inbox()
        await asyncio.gather(*(self.stop(w) for w in closing))


def _local_owner(request):
    origin = str(request.base_url).rstrip("/")
    if (not request.client or request.client.host not in ("127.0.0.1", "::1")
            or request.url.hostname not in ("localhost", "127.0.0.1", "::1")
            or any(k in ("forwarded", "x-real-ip") or k.startswith("x-forwarded-") for k in request.headers)
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or request.headers.get("origin", origin) != origin):
        db.problem("请直接从本机打开工作台。", 403)
    if not identity.authenticated(request):
        db.problem("请重新登录工作台。", 401)
    return request.cookies["fish_session"]


def _context(request, key, version=None):
    owner = _local_owner(request)
    manager = request.app.state.personal
    window = manager.windows.get(key)
    if window and owner != window.owner:
        # A fresh local administrator login can reclaim its in-memory jobs
        # after expiry. Never transfer them to a parallel, older browser session.
        issued = request.app.state.sessions[owner] - identity.LIFETIME
        if not window.may_continue(time.monotonic()) or issued < window.owner_until:
            db.problem("该档案已在其他工作台会话中打开。", 409)
        window.owner, window.owner_until = owner, request.app.state.sessions[owner]
    with assist._tx() as conn:
        account = assist._get_account(conn, key, version)
        bound = bool(db.one(conn, "SELECT 1 FROM personal_bindings WHERE account_id=?", (key,)))
        blocked = account["blocked"] or account["expired"] or assist._paused(conn)
    with db.tx(False) as conn:
        blocked = blocked or db.frozen(conn)
    reason = ""
    if account["channel"] != "local":
        reason = "请在本地档案中使用个人扫码登录。"
    elif blocked:
        reason = "档案或工作台已暂停、冻结或过期，请先核对。"
    elif personal_browser.debug_enabled():
        reason = "请关闭浏览器调试、协议日志及自定义 Node 启动设置后重启鱼伴。"
    elif not manager.enabled or not personal_browser.available():
        reason = HINT["unavailable"]
    code = window.status if window else manager.ended.get(key, "idle")
    if reason:
        code = "unavailable"
    hint = "官网资料核对中断，已停止自动发送，正在重试。" if window and window.recovering else HINT[code]
    return window, dict(status=code, bound=bound, session=window.session if window else "",
                        identity=window.identity if window and not reason else "", hint=reason or hint)


@router.get("/{account_id}")
async def status(account_id: assist.Id, request: Request):
    _local_owner(request)
    await request.app.state.personal.revalidate()
    return _context(request, account_id)[1]


@router.post("/{account_id}/{action}")
async def execute(account_id: assist.Id, action: Literal["start", "confirm", "messages", "disconnect", "forget"],
                  data: Action, request: Request):
    manager = request.app.state.personal
    window, result = _context(request, account_id, data.account_version)
    if result["session"] != data.session:
        db.problem("登录窗口已变化，请刷新后再操作。", 409)
    if action in ("disconnect", "forget"):
        if window:
            await manager.stop(window)
        if action == "forget":
            _local_owner(request)
            if account_id in manager.windows:
                db.problem("该档案已打开新的登录窗口，请重新核对。", 409)
            with assist._tx(write=True) as conn:
                assist._get_account(conn, account_id, data.account_version)
                conn.execute("DELETE FROM personal_bindings WHERE account_id=?", (account_id,))
            manager.ended.pop(account_id, None)
    elif result["status"] == "unavailable":
        return result
    elif action == "start":
        if window:
            db.problem("该档案已有窗口，请先断开。", 409)
        manager.start(Window(account_id, data.account_version, _local_owner(request), request.app.state))
    else:
        if not window or window.version != data.account_version:
            db.problem("登录状态已变化或正在核对，请稍后刷新。", 409)
        await window.request(action)
    return _context(request, account_id, data.account_version)[1]
