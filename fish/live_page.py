"""Read one explicitly selected official web chat. No private IM calls or login data."""
import asyncio
import hmac
import secrets
import unicodedata
from contextlib import suppress
from urllib.parse import urlsplit

from .personal_browser import NICK, _official

_SESSION_KEY = secrets.token_bytes(32)
_HINTS = {
    "pick": "请在对应官网标签左侧选择一条普通买家聊天，等待右侧出现输入框。",
    "history": "请等待聊天记录加载，滚到最新一条。空会话暂时无法监听。",
    "editor": "没有找到可用的文字输入框和发送按钮，请核对官网会话或改用手动处理。",
    "unstable": "会话还在更新，请等待消息加载稳定后重新监听。",
    "layout": "无法核对买家、聊天标题或页面布局。请检查是否有重名会话或官网验证提示。",
}


class LayoutError(RuntimeError):
    def __init__(self, reason):
        self.hint = _HINTS.get(reason, _HINTS["layout"])
        super().__init__(self.hint)


class Reader:
    def __init__(self, page, nickname):
        self.page = page
        self.nickname = nickname
        self.handle = None
        self.thread = secrets.token_hex(16)
        self.peer_key = ""

    def check(self):
        url = self.page.url
        if (not self.nickname or self.page.is_closed() or not _official(url)
                or urlsplit(url).path.rstrip("/") != "/im"):
            raise RuntimeError("Inbox unavailable")

    async def close(self):
        self.peer_key = ""
        if self.handle is not None:
            handle, self.handle = self.handle, None
            with suppress(Exception):
                await handle.evaluate("r => r.close()")
            with suppress(Exception):
                await handle.dispose()

    async def snapshot(self):
        self.check()
        if self.handle is None:
            try:
                self.handle = await self.page.evaluate_handle(_BIND, [NICK, self.nickname])
                initial = await self.handle.evaluate("r => r.read()")
                await asyncio.sleep(.45)
                stable = await self.handle.evaluate("r => r.read()")
                # An ambiguous alias blocks a second slot, never authorizes a send.
                alias = await self.handle.evaluate("r => r.alias()")
                key = unicodedata.normalize("NFKC", alias).strip().casefold()
                if not key:
                    raise ValueError
                self.peer_key = hmac.digest(_SESSION_KEY, key.encode(), "sha256").hex()
            except Exception:
                reason = "layout"
                with suppress(Exception):
                    self.check()
                    reason = await self.page.evaluate(_DIAGNOSE)
                raise LayoutError(reason) from None
            if stable["events"] != initial["events"]:
                raise LayoutError("unstable")
            stable["busy"] |= initial["busy"]
            self.check()
            return {"thread": self.thread, **stable}
        state = await self.handle.evaluate("r => r.read()")
        self.check()
        return {"thread": self.thread, **state}

    async def send(self, thread, last_id, text, allowed):
        """One guarded attempt. Only a new matching outgoing bubble confirms it."""
        self.check()
        if not text or thread != self.thread or self.handle is None or not allowed():
            raise RuntimeError("No current proposal")
        handle = self.handle
        try:
            await handle.evaluate("(r, args) => r.prepare(...args)", [last_id, text])
            # Give a controlled textarea time to update its submit control.
            await asyncio.sleep(.12)
            self.check()
            if not allowed():
                raise RuntimeError("Proposal withdrawn")
            await handle.evaluate("r => r.submit()")
            for _ in range(24):
                await asyncio.sleep(.2)
                state = await self.snapshot()
                rows = state["events"]
                start = next(i for i, row in enumerate(rows) if row["id"] == last_id)
                added = rows[start + 1:]
                if added:
                    if (added[0]["role"] == "seller" and all(e["role"] == "buyer" for e in added[1:])
                            and added[0]["text"] == text and not state["busy"]):
                        return added[0]["id"]
                    break
            raise RuntimeError("No unique confirmation")
        finally:
            with suppress(Exception):
                await handle.evaluate("r => r.cancel()")


_DIAGNOSE = r"""() => {
    const present = selector => [...document.querySelectorAll(selector)].some(n => n.getClientRects().length)
    if (!present('[class*="conversation-item-active--"]')) return 'pick'
    if (!present('textarea:not([disabled]):not([readonly])') || !present('[class*="sendbox-bottom"] button'))
        return 'editor'
    const list = document.querySelector('#message-list-scrollable')
    const last = list?.querySelectorAll('li.ant-list-item')
    if (!last?.length || last[last.length-1].getBoundingClientRect().bottom > list.getBoundingClientRect().bottom + 4)
        return 'history'
    return 'layout'
}"""


_BIND = r"""([ownerSelector, nickname]) => {
    const require = ok => { if (!ok) throw new Error('Chat changed') }
    const visible = n => n && n.isConnected && n.getClientRects().length > 0 &&
        n.checkVisibility({visibilityProperty: true, opacityProperty: true})
    const all = (root, css) => Array.from(root.querySelectorAll(css)).filter(visible)
    const only = (root, css) => {
        const matches = all(root, css)
        require(matches.length === 1)
        return matches[0]
    }
    const guard = () => {
        require(location.origin === 'https://www.goofish.com' && /^\/im\/?$/.test(location.pathname))
        const owner = only(document, ownerSelector)
        require(owner.innerText.trim() === nickname && owner.closest('a')?.href === location.origin+'/personal')
        require(!all(document, '[role=dialog],.ant-modal-mask,iframe[src*="captcha"],iframe[src*="login"],' +
            '[class*="captcha"],[class*="verify-mask"],[class*="login-dialog"]').length)
    }
    guard()
    const panel = only(document, 'main[class*="chat-main"]')
    const main = panel.closest('[class*="chat-main-view"]') || panel
    const list = only(main, '#message-list-scrollable')
    const input = only(main, 'textarea')
    const rows = () => all(document, '[class*="conversation-list"] [class*="conversation-item"]')
    const unread = () => rows().filter(n => n !== peer && all(n,'.ant-badge-count:not([data-show=false]),.ant-badge-dot').length).length
    const button = () => {
        const matches = all(main,'[class*="sendbox-bottom"] button').filter(n =>
            !list.contains(n) && n.innerText.replace(/\s/g,'') === '发送')
        require(matches.length === 1)
        return matches[0]
    }
    const ids = new WeakMap()
    let serial = 0, typing = false, staged = null, observed = null
    // Existing rows only anchor the cursor. Their message bodies never leave the page.
    const previous = new WeakSet(all(list,'li.ant-list-item'))
    const id = n => {
        if (!ids.has(n)) ids.set(n, String(++serial))
        return ids.get(n)
    }
    const header = only(main, '[class*="message-topbar"]')
    const title = only(header, '[class*="text1"]')
    const name = title.innerText.trim()
    const peer = only(document,'[class*="conversation-item-active--"]')
    const tag = () => all(header,'[class*="text2"]').map(n => n.innerText).join('\n')
    const marker = tag()
    const link = () => all(main, 'a[href*="/item?id="]').filter(n => !list.contains(n))
        .map(n => n.href).join('\n')
    const item = link()
    const samePeer = () => {
        const matches = rows().filter(n => {
            const label = all(n,'div,span').find(el => el.style.textOverflow === 'ellipsis' &&
                el.style.whiteSpace === 'nowrap' && el.style.overflow === 'hidden')
            return label?.innerText.trim() === name
        })
        require(name && !/通知消息|系统消息|闲鱼客服/.test(name) && matches.length === 1 && matches[0] === peer)
        require(only(document,'[class*="conversation-item-active--"]') === peer &&
            only(main, '[class*="message-topbar"]') === header && visible(title) &&
            title.innerText.trim() === name && tag() === marker && item === link())
    }
    const messages = () => {
        const items = all(list, 'li.ant-list-item')
        const end = items.at(-1)?.getBoundingClientRect()
        const view = list.getBoundingClientRect()
        require(end && end.bottom <= view.bottom + 4 && end.bottom > view.top)
        return items.slice(-100).map(n => {
            const unknown = {id:id(n), role:'other', text:''}
            if (previous.has(n)) return unknown
            const bodies = all(n,'[class*="message-text--"]')
            if (bodies.length !== 1 || !['ltr','rtl'].includes(n.style.direction)) return unknown
            const bubble = bodies[0]
            const own = n.style.direction === 'rtl'
            if (!bubble.closest('[class*="message-row--"]') ||
                bubble.querySelector('img,video,a,button,svg,iframe') ||
                all(n,'[class*="message-fail"],[class*="send-error"],[class*="message-card"]').length)
                return unknown
            if (bubble.className.includes('message-text-' + (own ? 'left' : 'right'))) return unknown
            const rect = bubble.getBoundingClientRect()
            const delta = (rect.left - view.left) - (view.right - rect.right)
            if (Math.abs(delta) < 16 || own !== (delta > 0)) return unknown
            const text = bubble.innerText.trim()
            if (!text || text.length > 500) return unknown
            return {id:id(n),role:own?'seller':'buyer',text}
        })
    }
    const validate = () => {
        guard()
        require(only(document,'main[class*="chat-main"]') === panel &&
                only(main,'#message-list-scrollable') === list && only(main,'textarea') === input)
        require(!input.disabled && !input.readOnly && !list.contains(input))
        require(!all(main, '.ant-spin-spinning,[aria-busy=true]').length)
        samePeer()
        button()
    }
    const focus = () => document.hasFocus() && document.activeElement === input
    const read = () => {
        validate()
        const events = messages()
        require(events.length > 0)
        observed = events.at(-1)
        const busy = !!input.value || typing || focus()
        typing = false
        return {events, unread: unread(), busy}
    }
    const current = (last, expected) => {
        validate()
        const tail = messages().at(-1)
        require(!typing && !focus() && input.value === expected &&
            tail?.role === 'buyer' && tail.id === last && tail.text &&
            observed?.id === tail.id && observed.text === tail.text)
    }
    const fill = value => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(input,value)
        input.dispatchEvent(new Event('input',{bubbles:true}))
    }
    const prepare = (last,text) => {
        current(last,'')
        require(!staged && text.trim() && text.length <= 500)
        staged = {last, text}
        fill(text)
    }
    const submit = () => {
        const {last,text} = staged
        current(last,text)
        const send = button()
        require(!send.disabled && send.getAttribute('aria-disabled') !== 'true' &&
            getComputedStyle(send).pointerEvents !== 'none')
        staged = null
        send.click()
    }
    const cancel = () => {
        if (staged && visible(input) && input.value === staged.text && !typing && !focus()) fill('')
        staged = null
    }
    const listeners = new AbortController()
    for (const name of ['beforeinput','input','keydown','compositionstart','paste','pointerdown']) {
        input.addEventListener(name,e => {if (e.isTrusted) typing = true},
            {capture:true, signal:listeners.signal})
    }
    return {read, prepare, submit, cancel, alias: () => { validate(); return name },
        close: () => listeners.abort()}
}"""
