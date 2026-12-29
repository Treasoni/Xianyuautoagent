"""Local, interactive Goofish sign-in. Never import/export a browser profile."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import sys
import time
from contextlib import suppress
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urlsplit

HOME = "https://www.goofish.com/"
PROFILE = HOME + "personal"
INBOX = HOME + "im"
NICK = '[class*="user-order-container--"] a [class*="nick--"]'

# A regular signed-in browser may show the very same inbox. Mark only the
# temporary tab selected by the operator. The hint never covers an input target.
_TAB_HINT = """slot => {
    if (location.origin !== 'https://www.goofish.com' || !/^\\/im\\/?$/.test(location.pathname)) return
    const label = '鱼伴 · 会话 ' + slot
    if (!document.title.startsWith(label)) document.title = label + ' | ' + document.title
    const id = 'yuban-inbox-hint'
    document.getElementById(id)?.remove()
    const hint = document.createElement('div')
    hint.id = id
    hint.textContent = label + '　请在这个标签页选择聊天'
    hint.style.cssText = 'position:fixed;inset:8px auto auto 50%;transform:translateX(-50%);' +
        'background:#006b57;color:white;padding:7px 16px;border-radius:7px;font:14px/20px sans-serif;' +
        'z-index:2147483646;pointer-events:none;white-space:nowrap'
    document.body.append(hint)
    setTimeout(() => hint.remove(), 15000)
}"""


def _installed():
    if sys.platform == "win32":
        for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.environ.get(root):
                for rel in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                    path = Path(os.environ[root]) / rel
                    if path.is_file():
                        return path
    return None


def available():
    return bool(_installed() and find_spec("playwright") and not debug_enabled())


def debug_enabled():
    # Playwright's protocol trace can contain page fields even on success.
    return any(os.getenv(k) for k in ("DEBUGP", "PWDEBUG", "DEBUG", "NODE_DEBUG",
                                       "PLAYWRIGHT_NODEJS_PATH", "NODE_OPTIONS"))


def _official(url):
    try:
        u = urlsplit(url)
        return u.scheme == "https" and u.netloc == "www.goofish.com"
    except ValueError:
        return False


# A name alone is ambiguous. Only match the user's own *editable* page, never
# another seller's ?userId= profile. The result is a mutable comparison marker.
_PROFILE = """(selector) => {
    if (location.origin !== 'https://www.goofish.com' || location.pathname !== '/personal'
        || location.search || location.hash) return null
    const visible = n => n && n.checkVisibility({visibilityProperty:true, opacityProperty:true})
        && n.getClientRects().length
    const top = document.querySelector(selector)
    const nick = top?.innerText.trim()
    const anchor = top?.closest('a')
    if (!visible(top) || !nick || !anchor?.getAttribute('href')?.trim()
        || anchor.href !== location.href) return null
    const profiles = [...document.querySelectorAll('[class*="personalWrap"]')]
    for (const panel of profiles) {
        const label = panel.querySelector('[class*="infoTop"] [class*="nick"]')
        const picture = panel.querySelector('[class*="avatarWrapper"] img')
        const edit = [...panel.querySelectorAll('button,div,span')].some(
            n => visible(n) && n.innerText.trim() === '编辑资料')
        if (!visible(label) || label.innerText.trim() !== nick || !edit ||
            !visible(picture) || !picture.complete || !picture.naturalWidth) continue
        const image = new URL(picture.currentSrc)
        if (image.protocol === 'https:' && image.pathname.length > 1)
            return [nick, image.pathname]
    }
    return null
}"""


async def _start_engine(driver):
    # If the operator disconnects while the driver process is starting,
    # let it produce a handle and stop it before returning cancellation.
    pending = asyncio.create_task(driver.start())
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        with suppress(Exception):
            engine = await asyncio.wait_for(pending, 8)
            await engine.stop()
        raise


async def open_browser():
    binary = _installed()
    if not binary or debug_enabled():
        raise RuntimeError("Desktop browser unavailable")
    from playwright.async_api import async_playwright, TimeoutError as BrowserTimeout
    engine = await _start_engine(async_playwright())
    try:
        browser = await engine.chromium.launch(
            executable_path=str(binary), headless=False, chromium_sandbox=True, timeout=15000,
            env={k: v for k, v in os.environ.items() if not k.upper().startswith("FISH_")},
        )
        context = await browser.new_context(
            accept_downloads=False, locale="zh-CN", no_viewport=True,
        )
        page = await context.new_page()
        await page.goto(HOME, wait_until="domcontentloaded", timeout=20000)
        if not _official(page.url):
            raise RuntimeError("Unexpected home page")
        # Only use the site's visible login entry. Its iframe and QR stay with the site.
        with suppress(BrowserTimeout):
            await page.locator(NICK).filter(has_text=re.compile("^登录$"), visible=True).first.click(timeout=6000)
        return Session(engine, browser, page)
    except BaseException:
        await engine.stop()
        raise


class ProfileUnavailable(Exception):
    """The profile refresh failed before a new identity could be established."""


class Session:
    def __init__(self, engine, browser, page):
        self.engine, self.browser, self.page = engine, browser, page
        self.inboxes = {}
        self.visited = False
        self.last_check = 0

    @property
    def inbox(self):
        return self.inboxes.get(1)

    async def observe(self, *, fresh=False):
        page = self.page
        if page.is_closed() or not self.browser.is_connected():
            return "closed", "", ""
        if not _official(page.url):
            return "verify", "", ""
        # Bound stale state across tabs. Normal polling inspects the rendered
        # page only. Explicit operations never rely on the cached header.
        if fresh or (self.last_check and time.monotonic() - self.last_check >= 300):
            if page.url != PROFILE:
                return "checking", "", ""
            from playwright.async_api import Error as BrowserError
            try:
                await page.reload(wait_until="domcontentloaded", timeout=14000)
            except BrowserError:
                raise ProfileUnavailable from None
            if page.url != PROFILE:
                return "checking", "", ""
            # Discard the previous DOM on every user-initiated action. Give the
            # rendered profile time to arrive without accepting the old marker.
            from playwright.async_api import TimeoutError as BrowserTimeout
            try:
                handle = await page.wait_for_function(_PROFILE, arg=NICK, timeout=10000, polling=250)
                await handle.dispose()
            except BrowserTimeout:
                return "expired", "", ""
            self.last_check = time.monotonic()
        # Read the visible, signed-in user control only. A seller's page, title,
        # chat content, query string or a nickname on its own is never proof.
        nick = page.locator(NICK).filter(visible=True)
        if await nick.count() != 1:
            return "checking", "", ""
        name, href = await nick.evaluate("""el => {
            const a = el.closest('a')
            return [el.innerText.trim(), a.getAttribute('href')?.trim() ? a.href : '']
        }""", timeout=2500)
        if name in ("登录", "登录/注册", "请登录") and href != PROFILE:
            if self.last_check:
                return "expired", "", ""
            # On a cold profile load the header can briefly render as signed
            # out while the site is still loading the owner's profile.
            if self.visited and page.url == PROFILE:
                return "checking", "", ""
            return "waiting", "", ""
        if not name or href != PROFILE:
            return "checking", "", ""
        if urlsplit(page.url).path == "/" and not self.visited:
            self.visited = True
            await page.goto(PROFILE, wait_until="domcontentloaded", timeout=20000)
            return "checking", "", ""
        if page.url != PROFILE:
            return "checking", "", ""
        pair = await page.evaluate(_PROFILE, NICK)
        if not pair or page.url != PROFILE:
            return "checking", "", ""
        nick, avatar_path = pair
        if not self.last_check:
            self.last_check = time.monotonic()
        digest = hashlib.sha256((nick + "\0" + avatar_path).encode()).hexdigest()
        return "identified", "profile:" + digest, nick

    async def messages(self, slot=1, *, background=False):
        if type(slot) is not int or slot not in (1, 2, 3):
            raise ValueError("Unknown inbox slot")
        page = self.inboxes.get(slot)
        # Never navigate a tab containing an existing conversation or draft.
        if (page is None or page.is_closed() or not _official(page.url)
                or urlsplit(page.url).path.rstrip("/") != "/im"):
            page = await self.page.context.new_page()
            try:
                await page.goto(INBOX, wait_until="domcontentloaded", timeout=15000)
                if not _official(page.url) or urlsplit(page.url).path.rstrip("/") != "/im":
                    raise RuntimeError("Official inbox unavailable")
            except BaseException:
                with suppress(Exception):
                    await page.close()
                raise
            self.inboxes[slot] = page
        if not background:
            await page.bring_to_front()
        # Cosmetic only. Never depend on a title or marker for identity.
        with suppress(Exception):
            await asyncio.wait_for(page.evaluate(_TAB_HINT, slot), 1)
        return page

    async def close(self):
        try:
            with suppress(Exception):
                await asyncio.wait_for(self.browser.close(), 5)
        finally:
            await self.engine.stop()
