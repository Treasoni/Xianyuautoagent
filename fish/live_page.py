"""Read visible inbox badges and guarded official web chats."""
import asyncio
import hmac
import secrets
import unicodedata
from collections import Counter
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
    "inbox": "官网会话列表不可用，请检查网络、登录和页面加载情况。",
    "unread": "未读会话已变化或无法核对，请查看官网列表和输入框后重新选择。",
}


class LayoutError(RuntimeError):
    def __init__(self, reason):
        self.hint = _HINTS.get(reason, _HINTS["layout"])
        super().__init__(self.hint)


class TransientPageError(RuntimeError):
    """Only a bound reader with a verified, unchanged chat may retry a read."""


def _check(page, nickname):
    url = page.url
    if (not nickname or page.is_closed() or not _official(url)
            or urlsplit(url).path.rstrip("/") != "/im"):
        raise RuntimeError("Inbox unavailable")


def _peer_key(alias):
    name = unicodedata.normalize("NFKC", alias).strip().casefold()
    if not name:
        raise ValueError
    return hmac.digest(_SESSION_KEY, name.encode(), "sha256").hex()


def _candidates(rows):
    # Duplicate names, including read/active rows, cannot identify a buyer.
    keys = [_peer_key(alias) if alias else "" for alias, _, _ in rows]
    counts = Counter(keys)
    return [
        {"peer_key": key, "position": number, "unread": count, "recent": recent}
        for number, (key, (_, count, recent)) in enumerate(zip(keys, rows), 1)
        if count and key and counts[key] == 1
    ]


async def discover(page, nickname):
    """Return badge metadata only. Temporary comparison keys must stay in memory."""
    try:
        _check(page, nickname)
        rows = await page.evaluate(_DISCOVER, [NICK, nickname])
        _check(page, nickname)
        return _candidates(rows)
    except TimeoutError:
        raise TimeoutError("Inbox lookup timed out") from None
    except Exception:
        raise LayoutError("inbox") from None


async def wait_inbox(page, nickname):
    """Wait for a newly opened tab to render; caller must recheck the ticket afterwards."""
    try:
        _check(page, nickname)
        ready = await page.wait_for_function(_WAIT_INBOX, arg=[NICK, nickname], polling=100, timeout=2000)
        await ready.dispose()
        _check(page, nickname)
    except Exception:
        raise LayoutError("inbox") from None


async def can_rotate(page, nickname):
    """Only a blank inbox or our untouched, background selection may be reused."""
    try:
        _check(page, nickname)
        marker = getattr(page, "_fish_rotation", None)
        available = await page.evaluate(_CAN_ROTATE, [NICK, nickname, marker])
        _check(page, nickname)
        return available is True
    except Exception:
        return False


async def open_unread(page, nickname, peer_key, *, allowed=None, automatic=False, expected_unread=None):
    """One selection. Never retries the click, even without a confirmation."""
    handle = marker = None
    previous = getattr(page, "_fish_rotation", None)
    try:
        _check(page, nickname)
        if automatic and (type(expected_unread) is not int or expected_unread < 1):
            raise LayoutError("unread")
        handle = await page.evaluate_handle(_SELECT, [NICK, nickname, previous if automatic else None])
        rows = await handle.evaluate("r => r.entries")
        chosen, = [item for item in _candidates(rows) if item["peer_key"] == peer_key]
        _check(page, nickname)
        if allowed is not None and not allowed():
            raise LayoutError("unread")
        await handle.evaluate("(r, args) => r.open(...args)",
                              [chosen["position"] - 1, automatic, expected_unread])
        for _ in range(20):
            await asyncio.sleep(.15)
            if await handle.evaluate("r => r.selected()"):
                _check(page, nickname)
                if automatic:
                    marker = await handle.evaluate_handle("r => r.claim()")
                if previous is not None or marker is not None:
                    page._fish_rotation = marker
                if previous is not None:
                    with suppress(Exception):
                        await previous.evaluate("m => m.close()")
                    with suppress(Exception):
                        await previous.dispose()
                return
    except Exception:
        pass
    finally:
        if handle is not None:
            if automatic and marker is None:
                with suppress(Exception):
                    await handle.evaluate("r => r.cancel()")
            with suppress(Exception):
                await handle.dispose()
    raise LayoutError("unread")


class Reader:
    def __init__(self, page, nickname, *, picked_key="", picked_count=1):
        if type(picked_count) is not int or not 1 <= picked_count <= 8:
            raise ValueError("Invalid unread count")
        self.page = page
        self.nickname = nickname
        self.handle = None
        self.thread = secrets.token_hex(16)
        self.peer_key = ""
        self.picked_key = picked_key
        self.picked_count = picked_count

    def check(self):
        _check(self.page, self.nickname)

    async def close(self):
        self.peer_key = self.picked_key = ""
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
                rotation = getattr(self.page, "_fish_rotation", None) if self.picked_key else None
                self.handle = await self.page.evaluate_handle(_BIND, [NICK, self.nickname, rotation])
                alias = await self.handle.evaluate("r => r.alias()")
                self.peer_key = _peer_key(alias)
                if self.picked_key:
                    if self.picked_key != self.peer_key:
                        raise ValueError
                    await self.handle.evaluate("(r, n) => r.includeLatest(n)", self.picked_count)
                initial = await self.handle.evaluate("r => r.read()")
                await asyncio.sleep(.45)
                stable = await self.handle.evaluate("r => r.read()")
                if not initial or not stable:
                    raise ValueError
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
        if state is None:
            raise TransientPageError("Inbox temporarily offline or loading")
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
            echo = None
            stable = 0
            for _ in range(24):
                await asyncio.sleep(.2)
                state = await self.snapshot()
                rows = state["events"]
                start = next((i for i, row in enumerate(rows) if row["id"] == last_id), None)
                if start is None or (state["busy"] and not state.get("focus_only")):
                    break
                added = rows[start + 1:]
                if added:
                    if (added[0]["role"] == "seller" and all(e["role"] == "buyer" for e in added[1:])
                            and added[0]["text"] == text):
                        # A local echo can be replaced by the final bubble. Only
                        # count consecutive reads of the final node after the
                        # same anchor. Never click again or accept a second echo.
                        current = added[0]["id"]
                        stable = stable + 1 if current == echo else 1
                        echo = current
                        if stable >= 3:
                            return echo
                        continue
                    break
                if echo is not None:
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


_WAIT_INBOX = r"""([owner, nickname]) => {
    const list = document.querySelector('[class*="conversation-list"]')
    return !!(navigator.onLine && document.querySelector(owner)?.innerText.trim() === nickname &&
        list?.querySelector('[class*="conversation-item--"]') &&
        !list.matches('.ant-spin-spinning,[aria-busy=true]') &&
        !list.querySelector('.ant-spin-spinning,[aria-busy=true]'))
}"""

_INBOX = r"""([ownerSelector, nickname, rotation]) => {
    const require = ok => { if (!ok) throw new Error('Chat changed') }
    const visible = n => n && n.isConnected && !n.closest('[hidden],[aria-hidden=true]') && n.getClientRects().length > 0 &&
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
    const active = '[class*="conversation-item-active--"]'
    const loading = '.ant-spin-spinning,[aria-busy=true]'
    const rows = () => all(document, '[class*="conversation-list"] [class*="conversation-item--"],' +
        '[class*="conversation-list"] ' + active)
    const alias = n => {
        const label = all(n,'div,span').find(el => el.style.textOverflow === 'ellipsis' &&
            el.style.whiteSpace === 'nowrap' && el.style.overflow === 'hidden')
        return label?.innerText.trim() || ''
    }
    const normalize = value => value.normalize('NFKC').trim().toLowerCase()
    const ordinary = name => name && name.length <= 128 &&
        !/[\n\r\u200b-\u200f\u202a-\u202e\u2066-\u2069]|通知|系统消息|互动消息|闲鱼客服|闲小蜜|闲鱼官方|闲鱼小助手/.test(name)
    const badge = n => {
        const badges = all(n,'.ant-badge-count:not([data-show=false]),.ant-badge-dot:not([data-show=false])')
        if (badges.length !== 1) return 0
        const b = badges[0]
        if (b.classList.contains('ant-badge-dot')) return 1
        const count = (b.title || b.innerText).replace(/\s/g,'')
        return /^\d{1,5}\+?$/.test(count) ? parseInt(count,10) : 0
    }
    const sameName = (n, name) => normalize(alias(n)) === normalize(name)
"""

_SCAN = _INBOX + r"""
    // Some lists render three unlabelled lines. Only consider the small,
    // separate line below both the name and the clipped message preview.
    const footerTime = row => {
        const clipped = n => n.style.textOverflow === 'ellipsis' &&
            n.style.overflow === 'hidden' && n.style.whiteSpace === 'nowrap'
        const name = all(row,'div,span').find(clipped)
        if (!name) return null
        for (let column = name.parentElement; column && column !== row; column = column.parentElement) {
            const lines = Array.from(column.children).filter(n => visible(n) && !n.matches('.ant-skeleton'))
            if (lines.length !== 3 || !lines[0].contains(name)) continue
            const [,preview,stamp] = lines
            if (!stamp.matches('div:not([class]),span:not([class])') || stamp.childElementCount ||
                stamp.isContentEditable || stamp.closest('a,button,[role=button]') ||
                !(clipped(preview) || all(preview,'div,span').some(clipped))) continue
            const a = name.getBoundingClientRect(), b = preview.getBoundingClientRect()
            const c = stamp.getBoundingClientRect()
            const font = n => parseFloat(getComputedStyle(n).fontSize)
            if (a.bottom <= b.top + 1 && b.bottom <= c.top + 1 && b.height > 0 && c.height > 0 &&
                Math.abs(a.left - c.left) < 4 && Math.abs(b.left - c.left) < 4 &&
                font(stamp) < font(name) && font(stamp) <= font(preview)) return stamp
        }
        return null
    }
    // A preview saying "just now" is not evidence.
    const recent = node => {
        const times = all(node, 'time,[class*="time--"],[class~="conversation-time"]')
            .filter(n => !n.closest('[class*="preview"],[class*="message-text"],[class*="summary"]'))
        const stamp = times.length === 1 ? times[0] : !times.length && footerTime(node)
        if (!stamp) return false
        const text = stamp.innerText.trim()
        if (/^(刚刚|1\s*分钟前|(?:[1-9]|[1-5][0-9])\s*秒前)$/.test(text)) return true
        const match = /^(?:今天\s*)?([01]?\d|2[0-3]):([0-5]\d)$/.exec(text)
        const now = new Date()
        return !!match && Number(match[1]) === now.getHours() && Number(match[2]) === now.getMinutes()
    }
    const scan = () => {
        guard()
        const list = all(document,'[class*="conversation-list"]')
        require(navigator.onLine && list.length && !list.some(n => n.matches(loading) || all(n,loading).length))
        return rows().map(node => {
            const name = alias(node)
            const count = ordinary(name) && !node.matches(active) ? badge(node) : 0
            return {node, name, count, recent: count > 0 && recent(node)}
        })
    }
    const before = scan()
    const entries = before.map(({name,count,recent}) => [name, count, recent])
    const editing = () => all(document,'textarea,[contenteditable=true]').some(n =>
        document.activeElement === n || (n.value ?? n.innerText))
    const rotatable = () => {
        const selected = all(document, active)
        if (editing() || all(document,'input:focus,[contenteditable]:focus').length ||
            !document.getSelection()?.isCollapsed) return false
        if (!selected.length) return !rotation && !all(document,
            '[class*="message-topbar"] [class*="text1"], #message-list-scrollable li').length
        return selected.length === 1 && !document.hasFocus() && !!rotation &&
            rotation.owns(selected[0])
    }
"""

_DISCOVER = _SCAN + 'return entries }'
_CAN_ROTATE = _SCAN + 'return rotatable() }'

_SELECT = _SCAN + r"""
    let target, listeners, touched = false
    const open = (index, automatic, expected) => {
        require(!target)
        const current = scan()
        target = before[index]
        require(target?.count && current.length === before.length && current.every((row,i) =>
            row.node === before[i].node && row.name === before[i].name && row.count === before[i].count))
        require(!editing() && !target.node.closest('a,button,form,[aria-disabled=true]') &&
            getComputedStyle(target.node).pointerEvents !== 'none')
        if (automatic) {
            require(rotatable() && target.count === expected && target.recent && current[index].recent)
            rotation = null  // Never keep previous tabs' markers alive through a chain of callbacks.
            listeners = new AbortController()
            for (const name of ['pointerdown','keydown','wheel','paste','input','compositionstart']) {
                document.addEventListener(name, e => { if (e.isTrusted) touched = true },
                    {capture:true, passive:true, signal:listeners.signal})
            }
        }
        target.node.click()
    }
    const selected = () => {
        const matches = scan().filter(({node}) => sameName(node, target.name))
        require(matches.length === 1 && matches[0].name === target.name)
        const titles = all(document, '[class*="message-topbar"] [class*="text1"]')
        return matches[0].node.matches(active) && all(document,active).length === 1 &&
            titles.length === 1 && titles[0].innerText.trim() === target.name
    }
    const cancel = () => listeners?.abort()
    const claim = () => {
        require(!touched && selected())
        const peer = only(document, active)
        let history, dirty = true
        const changes = new MutationObserver(() => { dirty = true })
        const read = (selectedPeer, list) => {
            require(peer === selectedPeer)
            changes.disconnect()
            history = list
            dirty = false
            changes.observe(list, {subtree:true, childList:true, characterData:true})
        }
        // The marker lives only on this Playwright page instance. Navigation
        // or a manual switch invalidates it, including a switch to a namesake.
        // A new bubble since the last successful poll also defers rotation.
        return {owns: node => !touched && !dirty && visible(history) && node === peer && selected(),
            read, close: () => { changes.disconnect(); cancel() }}
    }
    return {entries, open, selected, claim, cancel}
}"""

_BIND = _INBOX + r"""
    const panel = only(document, 'main[class*="chat-main"]')
    const main = panel.closest('[class*="chat-main-view"]') || panel
    const list = only(main, '#message-list-scrollable')
    const input = only(main, 'textarea')
    const unread = () => rows().filter(n => n !== peer && badge(n)).length
    const button = () => {
        const matches = all(main,'[class*="sendbox-bottom"] button').filter(n =>
            !list.contains(n) && n.innerText.replace(/\s/g,'') === '发送')
        require(matches.length === 1)
        return matches[0]
    }
    const ids = new WeakMap()
    let serial = 0, typing = false, staged = null, observed = null, submitted = null
    // Only an explicitly confirmed unread tail can be included in the baseline.
    const previous = new WeakSet(all(list,'li.ant-list-item'))
    const id = n => {
        if (!ids.has(n)) ids.set(n, String(++serial))
        return ids.get(n)
    }
    const header = only(main, '[class*="message-topbar"]')
    const title = only(header, '[class*="text1"]')
    const name = title.innerText.trim()
    const peer = only(document, active)
    const tag = () => all(header,'[class*="text2"]').map(n => n.innerText).join('\n')
    const marker = tag()
    // Item URLs never leave this page. Do not treat chat links or suggested
    // cards as evidence for which product the buyer is discussing.
    const linkedItems = () => all(main,'a[href*="/item?"]').filter(n => !list.contains(n))
    const itemNumber = () => {
        const links = linkedItems()
        if (links.length !== 1) return ''
        const a = links[0]
        if (a.closest('[class*="recommend"],[class*="message-card"],[class*="order-card"],' +
            '[class*="conversation-list"],[class*="message-row"],[contenteditable]')) return ''
        const card = a.closest('[class*="container--"]')
        const officialCard = card && main.contains(card) && !card.contains(list) &&
            (header.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING) &&
            (card.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING) &&
            all(card,'[class*="priceTop--"] [class*="money--"]').length === 1 &&
            all(card,'[class*="messageHeadBtnContainer--"]').length === 1 &&
            all(card,'[class*="img--"] img').length === 1
        if (!officialCard && !header.contains(a) && !a.closest('[class*="item-info--"],[class*="goods-info--"],' +
            '[class*="product-info--"],[class*="chat-item--"],[class*="item-card--"],' +
            '[class*="goods-card--"],[class*="product-card--"]')) return ''
        const raw = a.getAttribute('href')
        if (raw.length > 4096 || !/^(?:https:\/\/www\.goofish\.com)?\/item\?[^\s\\\u0000-\u001f]+$/.test(raw))
            return ''
        const url = new URL(raw, location.origin)
        if (url.href !== a.href) return ''
        const values = url.searchParams.getAll('id')
        return values.length === 1 && /^[1-9][0-9]{0,19}$/.test(values[0]) ? values[0] : ''
    }
    const link = () => linkedItems().map(n => n.href).join('\n')
    const item = link(), item_id = itemNumber()
    const samePeer = () => {
        const matches = rows().filter(n => sameName(n, name))
        require(ordinary(name) && matches.length === 1 && matches[0] === peer && alias(peer) === name)
        require(only(document,active) === peer &&
            only(main, '[class*="message-topbar"]') === header && visible(title) &&
            title.innerText.trim() === name && tag() === marker && item === link() && item_id === itemNumber())
    }
    const messages = () => {
        // Bound layout checks even when the site keeps a full day of old rows in the DOM.
        const nodes = list.querySelectorAll('li.ant-list-item')
        const items = []
        for (let i = nodes.length - 1; i >= 0 && items.length < 100; i--)
            if (visible(nodes[i])) items.push(nodes[i])
        items.reverse()
        const end = items.at(-1)?.getBoundingClientRect()
        const view = list.getBoundingClientRect()
        require(end && end.bottom <= view.bottom + 4 && end.bottom > view.top)
        const events = items.map(n => {
            const unknown = {id:id(n), role:'other', text:''}
            if (previous.has(n)) return unknown
            const bodies = all(n,'[class*="message-text--"]')
            const direction = n.style.direction || n.dir
            if (bodies.length !== 1 || !['ltr','rtl'].includes(direction) ||
                (n.dir && n.dir !== direction)) return unknown
            const bubble = bodies[0]
            const own = direction === 'rtl'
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
        if (submitted) {
            const anchor = events.findIndex(e => e.id === submitted.id)
            require(anchor >= 0 && events[anchor].role === 'buyer' && events[anchor].text === submitted.text)
            const added = events.slice(anchor + 1)
            require(added.every(e => Number(e.id) > submitted.floor))
            // The optimistic seller row can be replaced behind a buyer reply
            // already sampled during this send. Its following provisional IDs
            // must stay in order when the watch finally sees the verified tail.
            if (added[0]?.role === 'seller' && added.slice(1).every(e => e.role === 'buyer')) {
                if (submitted.echo && submitted.echo !== added[0].id) {
                    for (let i = anchor + 2; i < events.length; i++) {
                        if (Number(events[i].id) < Number(events[i-1].id)) {
                            ids.delete(items[i])
                            events[i].id = id(items[i])
                        }
                    }
                }
                submitted.echo = added[0].id
            }
        }
        return events
    }
    const ready = () => {
        guard()
        require(only(document,'main[class*="chat-main"]') === panel &&
                only(main,'#message-list-scrollable') === list && only(main,'textarea') === input)
        require(!input.disabled && !input.readOnly && !list.contains(input))
        samePeer()
        button()
        return navigator.onLine && !main.matches(loading) && !all(main, loading).length
    }
    const validate = () => require(ready())
    const includeLatest = count => {
        validate()
        const tail = all(list,'li.ant-list-item').slice(-count)
        require(tail.length > 0 && tail.every(n => previous.has(n)))
        for (const n of tail) previous.delete(n)
        const recent = messages().slice(-tail.length)
        const end = recent.findLastIndex(e => e.role !== 'buyer')
        for (let i = 0; i <= end; i++) previous.add(tail[i])
    }
    const focus = () => document.hasFocus() && document.activeElement === input
    const read = () => {
        if (!ready()) return null
        const events = messages()
        require(events.length > 0)
        rotation?.read(peer, list)
        observed = events.at(-1)
        // The site may return focus to the empty editor on submit. This is
        // still busy for takeover and all *future* sends. An existing echo
        // may be acknowledged only if there was no real editor interaction.
        const focus_only = !input.value && !typing && focus()
        const busy = !!input.value || typing || focus_only
        typing = false
        return {events, unread: unread(), busy, focus_only, item_id}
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
        submitted = {id:last, text:observed.text, floor:serial}
        send.click()
    }
    const cancel = () => {
        submitted = null
        if (staged && visible(input) && input.value === staged.text && !typing && !focus()) fill('')
        staged = null
    }
    const listeners = new AbortController()
    for (const name of ['beforeinput','input','keydown','compositionstart','paste','pointerdown']) {
        input.addEventListener(name,e => {if (e.isTrusted) typing = true},
            {capture:true, signal:listeners.signal})
    }
    return {read, prepare, submit, cancel, includeLatest, alias: () => { validate(); return name },
        close: () => listeners.abort()}
}"""
