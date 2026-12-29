"""Synthetic IM pages in a fully routed browser. No external messaging."""
import asyncio
from html import escape
import os
import shutil

import pytest

from fish import live_page, personal_browser as login


def demo_html(nickname):
    return """<!doctype html><meta charset="UTF-8">
    <style>
    main {width:720px} #message-list-scrollable {height:320px;overflow-y:auto}
    .message-row--test {display:flex} li {list-style:none}
    aside div div {overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
    .conversation-item--test {display:flex}
    </style>
    <div class="user-order-container--demo"><a href="/personal"><div class="nick--demo">""" + escape(nickname) + """</div></a></div>
    <aside class="conversation-list--demo">
        <div class="conversation-item--test conversation-item-active--test">
            <div style="overflow:hidden;white-space:nowrap;text-overflow:ellipsis">示例买家</div>
        </div>
        <div class="conversation-item--test">
            <div style="overflow:hidden;white-space:nowrap;text-overflow:ellipsis">其他买家</div>
            <sup class="ant-badge-count">2</sup>
        </div>
    </aside>
    <main class="chat-main--demo">
        <div class="message-topbar--demo"><div class="text1--demo">示例买家</div></div>
        <div id="message-list-scrollable"><ul class="ant-list-items"></ul></div>
        <textarea class="ant-input"></textarea><div class="sendbox-bottom--demo"><button disabled>发 送</button></div>
    </main>
    <script>
    const list = document.querySelector('#message-list-scrollable')
    const box = document.querySelector('textarea')
    const button = document.querySelector('button')
    window.sent = []
    window.appendMessage = (role, text) => {
        const item = document.createElement('li')
        item.className = 'ant-list-item'
        item.style.direction = role === 'seller' ? 'rtl' : 'ltr'
        const row = document.createElement('div')
        row.className = 'message-row--test'
        const bubble = document.createElement('div')
        bubble.className = 'message-text--test message-text-' + (role === 'seller' ? 'right' : 'left') + '--test'
        bubble.textContent = text
        row.append(bubble)
        item.append(row)
        list.querySelector('ul').append(item)
        list.scrollTop = list.scrollHeight
    }
    appendMessage('buyer', '早先的咨询')
    box.oninput = () => button.disabled = !box.value
    button.onclick = () => {
        sent.push(box.value)
        if (!window.noEcho) appendMessage('seller', box.value)
        box.value = ''
        button.disabled = true
    }
    </script>"""


def test_inbox():
    executable = (os.getenv("CHROME_BIN") or login._installed() or
                  shutil.which("google-chrome") or shutil.which("chromium"))
    if not executable:
        pytest.skip("Need a local Chrome or Edge for the browser fixture")
    asyncio.run(exercise(str(executable)))


async def check_discovery(page):
    owner = "演示甲"
    await page.goto(login.INBOX)
    await page.evaluate("""() => {
        const side = document.querySelector('aside')
        window.unread = side.lastElementChild
        window.badge = unread.querySelector('sup')
        window.clicks = 0
        unread.onclick = () => {
            clicks++
            const selected = 'conversation-item-active--test'
            side.firstElementChild.classList.remove(selected)
            unread.classList.add(selected)
            badge.remove()
            document.querySelector('[class*=text1]').innerText = '其他买家'
            appendMessage('buyer','仅最新问题')
        }
        window.copy = (label, read) => {
            const node = unread.cloneNode(true)
            node.firstElementChild.innerText = label
            if (read) node.querySelector('sup').remove()
            side.append(node)
            return node
        }
        copy('系统消息')
        copy('通知消息')
        copy('不可见').hidden = true
        copy('空标记').querySelector('sup').innerText = '0'
        copy('已读').querySelector('sup').dataset.show = 'false'
    }""")

    async def discover():
        return await live_page.discover(page, owner)

    async def pick():
        await live_page.open_unread(page, owner, key)

    await page.evaluate("""() => {
        const list = document.querySelector('aside')
        list.setAttribute('aria-busy','true')
        setTimeout(() => list.removeAttribute('aria-busy'), 100)
    }""")
    await live_page.wait_inbox(page, owner)
    entry, = await discover()
    key = entry['peer_key']
    assert key and '买家' not in key
    assert entry == {'peer_key': key, 'position': 2, 'unread': 2, 'recent': False}
    assert await discover() == [entry]
    with pytest.raises(live_page.LayoutError):
        await live_page.discover(page, "演示乙")
    with pytest.raises(live_page.LayoutError):
        await live_page.open_unread(page, owner, 'already-expired')
    with pytest.raises(live_page.LayoutError):
        await live_page.open_unread(page, owner, key, allowed=lambda: False)
    assert await discover() == [entry]
    await page.evaluate("window.clone = copy('其他买家',true)")
    assert not await discover()
    with pytest.raises(live_page.LayoutError):
        await pick()
    await page.evaluate("clone.remove(); badge.className='ant-badge-dot'; badge.innerText=''")
    assert await discover() == [{**entry, "unread": 1}]
    await page.evaluate("badge.className='ant-badge-count'; badge.title='99+'")
    assert await discover() == [{**entry, "unread": 99}]
    await page.evaluate("badge.dataset.show='false'")
    with pytest.raises(live_page.LayoutError):
        await pick()
    await page.evaluate("badge.dataset.show='true';box.value='正在编辑'")
    with pytest.raises(live_page.LayoutError):
        await pick()
    assert await page.input_value('textarea') == '正在编辑'
    await page.evaluate("box.value=''; unread.firstElementChild.innerText='变更买家'")
    with pytest.raises(live_page.LayoutError):
        await pick()
    assert not await page.evaluate("clicks")
    await page.evaluate("unread.firstElementChild.innerText='其他买家'")
    await pick()
    assert await page.evaluate("clicks") == 1
    assert not await discover()
    with pytest.raises(live_page.LayoutError):
        await pick()
    for wrong in ('different', ''):
        reader = live_page.Reader(page, owner, picked_key=wrong)
        if wrong:
            with pytest.raises(live_page.LayoutError):
                await reader.snapshot()
        else:
            assert all(not e["text"] for e in (await reader.snapshot())["events"])
        await reader.close()

    reader = live_page.Reader(page, owner, picked_key=key)
    frame = await reader.snapshot()
    assert frame['events'][-1]['role'] == 'buyer'
    assert [e["text"] for e in frame["events"]] == ["", "仅最新问题"]
    assert reader.peer_key == key
    assert await reader.snapshot() == frame
    await page.evaluate("list.setAttribute('aria-busy','true')")
    with pytest.raises(live_page.TransientPageError):
        await reader.snapshot()
    await page.evaluate("list.removeAttribute('aria-busy')")
    await page.context.set_offline(True)
    with pytest.raises(live_page.TransientPageError):
        await reader.snapshot()
    with pytest.raises(live_page.LayoutError):
        await discover()
    await page.context.set_offline(False)
    assert await reader.snapshot() == frame
    await reader.close()
    await page.evaluate("appendMessage('seller','先前人工回复')")
    reader = live_page.Reader(page, owner, picked_key=key)
    assert all(not e["text"] for e in (await reader.snapshot())["events"])
    await reader.close()
    assert await page.evaluate("sent") == []
    await page.evaluate("document.querySelector('aside').remove()")
    with pytest.raises(live_page.LayoutError):
        await discover()
    await page.reload()
    await page.evaluate("""() => {
        window.clicks = 0
        const item = document.querySelector('aside').lastElementChild
        item.onclick = () => { clicks++; item.remove() }
    }""")
    with pytest.raises(live_page.LayoutError):
        await pick()
    assert await page.evaluate('clicks') == 1
    assert not await page.evaluate('sent')


async def check_inline_time(page):
    await page.goto(login.INBOX)
    await page.evaluate("""() => {
        const row = document.querySelector('aside').lastElementChild
        const column = document.createElement('div')
        const label = row.firstElementChild
        label.style.fontSize = '14px'
        const preview = label.cloneNode(false)
        preview.style.fontSize = '12px'
        preview.innerText = '刚刚'
        const stamp = document.createElement('div')
        stamp.style.fontSize = '10px'
        stamp.innerText = '昨天'
        const head = document.createElement('div')
        head.append(label)
        column.innerHTML = '<div class="ant-skeleton ant-skeleton-element"><span></span></div>'
        column.append(head, preview, stamp)
        row.prepend(column)
        window.fixture = {column, stamp, preview}
    }""")

    async def recent():
        row, = await live_page.discover(page, '演示甲')
        return row['recent']

    assert not await recent()  # only the preview says "just now"
    await page.evaluate("fixture.stamp.innerText = '1 分钟前'")
    assert await recent()
    await page.evaluate("fixture.column.firstElementChild.remove()")
    assert await recent()
    await page.evaluate("fixture.stamp.hidden = true")
    assert not await recent()
    await page.evaluate("fixture.stamp.hidden = false; fixture.preview.hidden = true")
    assert not await recent()
    await page.evaluate("fixture.preview.hidden = false; fixture.stamp.style.fontSize = '16px'")
    assert not await recent()
    await page.evaluate("""() => {
        fixture.stamp.style.fontSize = '10px'
        fixture.column.insertAdjacentHTML('afterend', '<time>昨天</time>')
    }""")
    assert not await recent()


async def check_item_binding(page, refused):
    await page.goto(login.INBOX)
    await page.evaluate("""() => {
        const panel = document.querySelector('main')
        const card = document.createElement('div')
        card.className = 'item-info--test'
        window.item = document.createElement('a')
        item.innerText = '商品'
        card.append(item)
        panel.insertBefore(card, list)
        // Even an official item link inside a buyer message is not a binding.
        list.querySelector('li').insertAdjacentHTML('beforeend',
            '<a href="/item?id=999" class="item-info--test">买家分享</a>')
    }""")

    async def current(href):
        await page.evaluate("href => {item.setAttribute('href', href)}", href)
        reader = live_page.Reader(page, "演示甲")
        try:
            frame = await reader.snapshot()
            assert '/item?' not in str(frame)
            return frame['item_id']
        finally:
            await reader.close()

    long_id = '12345678901234567890'
    assert await current('https://www.goofish.com/item?spm=demo&id=' + long_id) == long_id
    assert await current('/item?id=123') == '123'
    for bad in ['/item?id=001', '/item?id=123&%69d=234', '/item?id=' + long_id + '1',
                'https://www.goofish.com.other.example/item?id=123', 'http://www.goofish.com/item?id=3']:
        assert not await current(bad)
    await page.evaluate("item.parentElement.className = 'recommend-card--test'")
    assert not await current('/item?id=123')
    await page.evaluate("""() => {
        item.parentElement.className = 'item-info--test'
        item.parentElement.append(item.cloneNode(true))
    }""")
    assert not await current('/item?id=123')
    await page.evaluate("item.nextSibling.remove()")
    reader = live_page.Reader(page, "演示甲")
    assert (await reader.snapshot())['item_id'] == '123'
    await page.evaluate("item.href='/item?id=234'")
    with pytest.raises(refused):
        await reader.snapshot()
    await reader.close()

    # The desktop site also uses an unlabelled container between the title
    # and message list. Its structural markers must all belong to that card.
    await page.evaluate("""() => {
        const card = item.parentElement
        card.className = 'container--demo'
        card.innerHTML =
            '<div class="left--demo"><div class="img--demo"><img width="32" height="32"></div>' +
            '<div class="price--demo"><div class="priceTop--demo"><div class="money--demo">99</div></div></div></div>' +
            '<div class="messageHeadBtnContainer--demo">详情</div>'
        card.querySelector('.img--demo').append(item)
        window.card = card
    }""")
    assert await current('/item?id=234') == '234'
    for selector in ('.money--demo', '.messageHeadBtnContainer--demo', 'img'):
        await page.evaluate("s => card.querySelector(s).hidden = true", selector)
        assert not await current('/item?id=234')
        await page.evaluate("s => card.querySelector(s).hidden = false", selector)
    await page.evaluate("card.classList.add('recommend--demo')")
    assert not await current('/item?id=234')
    await page.evaluate("card.classList.remove('recommend--demo'); list.after(card)")
    assert not await current('/item?id=234')
    await page.evaluate("list.before(card)")
    assert await current('/item?id=234') == '234'
    reader = live_page.Reader(page, "演示甲")
    assert (await reader.snapshot())['item_id'] == '234'
    await page.evaluate("card.querySelector('.money--demo').remove()")
    with pytest.raises(refused):
        await reader.snapshot()
    await reader.close()


async def check_automatic_selection(page):
    owner = "演示甲"
    await page.goto(login.INBOX)
    # A manually selected conversation is not a spare tab, even in the background.
    await page.evaluate("document.hasFocus = () => false")
    assert not await live_page.can_rotate(page, owner)
    await page.evaluate("""() => {
        const side = document.querySelector('aside')
        const row = side.lastElementChild
        const active = 'conversation-item-active--test'
        side.firstElementChild.classList.remove(active)
        const title = document.querySelector('[class*=text1]')
        title.hidden = true
        list.querySelector('ul').replaceChildren()
        window.clicks = 0
        const time = document.createElement('time')
        row.append(time)
        time.innerText = '昨天 10:10'
        row.insertAdjacentHTML('beforeend','<div class="preview--test">刚刚</div>')
        row.onclick = () => {
            clicks++
            row.classList.add(active)
            row.querySelector('sup').remove()
            title.hidden = false
            title.innerText = '其他买家'
            appendMessage('buyer','不能带入')
            appendMessage('seller','旧回复')
            appendMessage('buyer','第一条新问题')
            appendMessage('buyer','第二条新问题')
        }
    }""")
    assert await live_page.can_rotate(page, owner)
    assert not await live_page.can_rotate(page, '演示乙')
    entry, = await live_page.discover(page, owner)
    key = entry['peer_key']
    assert not entry['recent']

    async def auto(n):
        await live_page.open_unread(page, owner, key, automatic=True, expected_unread=n)

    with pytest.raises(live_page.LayoutError):
        await auto(2)
    await page.evaluate("document.querySelector('time').innerText = '刚刚'")
    assert (await live_page.discover(page, owner))[0]['recent']
    with pytest.raises(live_page.LayoutError):
        await auto(1)
    await page.evaluate("box.value='尚未发送'")
    assert not await live_page.can_rotate(page, owner)
    with pytest.raises(live_page.LayoutError):
        await auto(2)
    await page.evaluate("""() => {
        box.value = ''
        const now = new Date()
        document.querySelector('time').innerText =
            now.getHours()+':'+String(now.getMinutes()).padStart(2,'0')
    }""")
    assert (await live_page.discover(page, owner))[0]['recent']
    await page.evaluate("document.querySelector('time').innerText = '1分钟前'")
    assert not await page.evaluate('clicks')
    await auto(2)
    assert await page.evaluate('clicks') == 1
    assert not await page.evaluate('sent')
    for count in (2, 4):
        reader = live_page.Reader(page, owner, picked_key=key, picked_count=count)
        frame = await reader.snapshot()
        assert [e["text"] for e in frame["events"]] == ["", "", "第一条新问题", "第二条新问题"]
        if count == 4:
            await page.evaluate("appendMessage('buyer','分配期间的新问题')")
            assert not await live_page.can_rotate(page, owner)
            assert (await reader.snapshot())["events"][-1]["text"] == "分配期间的新问题"
        await reader.close()
    assert await live_page.can_rotate(page, owner)
    await page.evaluate("""() => {
        const side = document.querySelector('aside')
        const row = side.firstElementChild
        const active = 'conversation-item-active--test'
        row.insertAdjacentHTML('beforeend','<time>刚刚</time><sup class="ant-badge-count">1</sup>')
        row.onclick = () => {
            clicks++
            side.lastElementChild.classList.remove(active)
            row.classList.add(active)
            row.querySelector('sup').remove()
            document.querySelector('[class*=text1]').innerText = '示例买家'
            list.querySelector('ul').replaceChildren()
            appendMessage('buyer','另一位的首问')
        }
    }""")
    next_one, = await live_page.discover(page, owner)
    assert next_one["peer_key"] != key
    key = next_one["peer_key"]
    await auto(1)
    assert await page.evaluate('clicks') == 2
    reader = live_page.Reader(page, owner, picked_key=key)
    assert (await reader.snapshot())["events"][-1]["text"] == "另一位的首问"
    await reader.close()
    assert await live_page.can_rotate(page, owner)
    await page.evaluate("document.hasFocus = () => true")
    assert not await live_page.can_rotate(page, owner)
    await page.keyboard.press("Shift")
    await page.evaluate("document.hasFocus = () => false")
    assert not await live_page.can_rotate(page, owner)


async def check_echo(page, start, refused):
    # The site can clear and refocus its editor after a click, then replace
    # the optimistic bubble with a newly rendered copy of the same text.
    await page.bring_to_front()
    focus = "button.addEventListener('click', () => box.focus())"
    r, thread, last = await start()
    await page.evaluate(focus)
    read = r.snapshot
    seen = []

    async def redraw():
        frame = await read()
        seen.append(frame["events"][-1]["id"])
        if len(seen) == 1:
            assert await page.evaluate("document.activeElement === box && !box.value")
            await page.evaluate("""() => {
                const row = list.querySelector('li:last-child')
                row.replaceWith(row.cloneNode(true))
            }""")
        return frame

    r.snapshot = redraw
    echo = await r.send(thread, last, "回显核对", lambda: True)
    assert len(seen) >= 4 and seen[0] != echo and seen[-3:] == [echo] * 3
    after = await read()
    assert after["events"][-1] == {"id": echo, "role": "seller", "text": "回显核对"}
    assert after["busy"]  # The watch must defer to the focused editor after the echo.
    await page.evaluate("appendMessage('buyer','又来咨询')")
    latest = await read()
    assert latest["busy"]
    with pytest.raises(refused):
        await r.send(thread, latest["events"][-1]["id"], "不会发送", lambda: True)
    assert await page.evaluate("sent") == ["回显核对"]
    await r.close()

    # A real follow-up can arrive before the optimistic seller bubble settles.
    r, thread, last = await start()
    read = r.snapshot
    await page.evaluate("button.addEventListener('click', () => appendMessage('buyer','追问'))")
    seen = []

    async def followup():
        frame = await read()
        seen.append(frame['events'][-2]['id'])
        if len(seen) == 1:
            await page.evaluate("""() => {
                const row = list.querySelector('li:nth-last-child(2)')
                row.replaceWith(row.cloneNode(true))
            }""")
        return frame

    r.snapshot = followup
    echo = await r.send(thread, last, "已回复", lambda: True)
    answer, buyer = (await read())["events"][-2:]
    assert answer == {"id": echo, "role": "seller", "text": "已回复"}
    assert buyer["role"] == "buyer" and buyer["text"] == "追问"
    assert int(buyer["id"]) > int(echo) > int(last) and seen[-3:] == [echo] * 3
    assert await page.evaluate("sent") == ["已回复"]
    await r.close()

    # Real keyboard input, even if erased before the next poll, is not
    # equivalent to the website focusing its own empty editor.
    r, thread, last = await start()
    await page.evaluate(focus)
    read = r.snapshot
    intervened = False

    async def human_input():
        nonlocal intervened
        if not intervened:
            await page.keyboard.press("x")
            assert await page.input_value("textarea") == "x"
            await page.keyboard.press("Backspace")
            assert not await page.input_value("textarea")
            intervened = True
        return await read()

    r.snapshot = human_input
    with pytest.raises(refused):
        await r.send(thread, last, "人工干预", lambda: True)
    assert intervened and await page.evaluate("sent") == ["人工干预"]
    await r.close()

    for change in [
        "appendMessage('seller','单次尝试')",
        "list.querySelector('li:last-child .message-text--test').innerText='不是本次发送'",
        "box.value='卖家新草稿'",
        "list.querySelector('li:nth-last-child(2)').remove()",
    ]:
        r, thread, last = await start()
        await page.evaluate(focus)
        await page.evaluate("button.addEventListener('click', () => {" + change + "})")
        with pytest.raises(refused):
            await r.send(thread, last, "单次尝试", lambda: True)
        assert await page.evaluate("sent") == ["单次尝试"]
        if change.startswith("box.value"):
            assert await page.input_value("textarea") == "卖家新草稿"
        await r.close()


async def exercise(executable):
    from playwright.async_api import async_playwright, Error
    refused = (RuntimeError, Error)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=executable, headless=True)
        context = await browser.new_context(service_workers="block")
        await context.route("**/*", lambda route: route.fulfill(
            content_type="text/html; charset=utf-8", body=demo_html("演示甲")))
        page = await context.new_page()
        await check_discovery(page)
        await check_inline_time(page)
        await check_item_binding(page, refused)
        await check_automatic_selection(page)

        async def start():
            await page.goto(login.INBOX)
            reader = live_page.Reader(page, "演示甲")
            frame = await reader.snapshot()
            assert frame['unread'] == 1 and not frame['busy']
            assert not frame['events'][-1]['text']
            await page.evaluate("appendMessage('buyer','新的咨询')")
            frame = await reader.snapshot()
            assert frame['events'][-1]['role'] == 'buyer'
            return reader, frame['thread'], frame['events'][-1]['id']

        await check_echo(page, start, refused)
        r, thread, last = await start()
        assert r.peer_key and '示例买家' not in r.peer_key
        second = await context.new_page()
        await second.goto(login.INBOX)
        duplicate = live_page.Reader(second, "演示甲")
        assert (await duplicate.snapshot())["thread"] != thread
        assert duplicate.peer_key == r.peer_key
        await duplicate.close()
        assert not duplicate.peer_key
        await second.evaluate("""() => {
            document.querySelector('aside div div').innerText = '另一位'
            document.querySelector('[class*=text1]').innerText = '另一位'
        }""")
        other_buyer = live_page.Reader(second, "演示甲")
        assert '另一位' not in str(await other_buyer.snapshot())
        assert other_buyer.peer_key != r.peer_key
        await other_buyer.close()
        for remove, prompt in [
            ('[class*=conversation-item-active]', "左侧"),
            ('textarea', "输入框"),
            ('li', "聊天记录"),
        ]:
            await second.reload()
            await second.locator(remove).first.evaluate('el => el.remove()')
            missing = live_page.Reader(second, "演示甲")
            with pytest.raises(live_page.LayoutError, match=prompt):
                await missing.snapshot()
            await missing.close()
        await second.close()
        with pytest.raises(refused):
            await live_page.Reader(page, "其他账号").snapshot()
        await page.evaluate("appendMessage('buyer','早先的咨询')")
        now = await r.snapshot()
        other = now['events'][-1]['id']
        assert other != last and thread == now['thread']
        for args in [(thread,last),("wrong",other)]:
            with pytest.raises(refused):
                await r.send(*args, "好的", lambda: True)
        assert await page.evaluate("sent") == []
        echo = await r.send(thread, other, "好的", lambda: True)
        assert (await r.snapshot())["events"][-1] == dict(id=echo, role="seller", text="好的")
        with pytest.raises(refused):
            await r.send(thread, other, "好的", lambda: True)
        assert await page.evaluate("sent") == ["好的"]
        await r.close()

        r, thread, last = await start()
        approved = iter((True, False))
        with pytest.raises(refused):
            await r.send(thread, last, "取消", lambda: next(approved))
        assert not await page.input_value("textarea") and await page.evaluate('sent') == []
        await page.fill('textarea', '卖家自己的草稿')
        assert (await r.snapshot())["busy"]
        with pytest.raises(refused):
            await r.send(thread, last, "取消", lambda: True)
        assert await page.input_value('textarea') == '卖家自己的草稿'
        await r.close()

        for change in [
            "document.querySelector('main').append(document.createElement('textarea'))",
            "document.querySelector('[class*=nick]').innerText = '演示乙'",
            "document.querySelector('[class*=text1]').innerText = '其他买家'",
            "list.querySelector('li:last-child [class*=message-text]').innerText = '已修改'",
            "list.querySelector('li:last-child').style.direction='rtl'",
            "list.querySelector('li:last-child [class*=message-text]').append(document.createElement('img'));",
            "document.querySelector('aside').append(document.querySelector('aside div').cloneNode(true))",
            "document.querySelector('main').insertAdjacentHTML('beforeend','<div role=dialog>验证</div>')",
            "document.querySelector('main').remove()",
            "history.pushState({},'', '/personal')",
        ]:
            r, thread, last = await start()
            await page.evaluate(change)
            with pytest.raises(refused):
                await r.send(thread, last, "取消", lambda: True)
            assert await page.evaluate('sent') == []
            await r.close()

        r, thread, last = await start()
        await page.evaluate("box.addEventListener('input',()=>appendMessage('buyer','新问题'),{once:true})")
        with pytest.raises(refused):
            await r.send(thread, last, "过期", lambda: True)
        assert await page.evaluate('sent') == []
        await page.evaluate("window.noEcho=true")
        tail = (await r.snapshot())['events'][-1]['id']
        with pytest.raises(RuntimeError):
            await r.send(thread, tail, "仅尝试一次", lambda: True)
        assert await page.evaluate('sent') == ["仅尝试一次"]
        await page.reload()
        with pytest.raises(refused):
            await r.snapshot()
        await r.close()

        r, thread, last = await start()
        read = r.snapshot

        async def late_error():
            snapshot = await read()
            await page.evaluate("""() => {
                const failed = document.createElement('span')
                failed.className = 'send-error--test'
                failed.innerText = '失败'
                list.querySelector('li:last-child').append(failed)
            }""")
            return snapshot

        r.snapshot = late_error
        with pytest.raises(RuntimeError):
            await r.send(thread, last, "延迟错误", lambda: True)
        assert await page.evaluate("sent") == ["延迟错误"]
        await r.close()

        r, _, _ = await start()
        await page.evaluate("""() => {
            for (let i=0;i<105;i++) appendMessage('buyer','连续咨询')
            const li = list.querySelector('li:last-child')
            li.style.direction = ''
            li.dir = 'ltr'
        }""")
        tail = (await r.snapshot())['events']
        assert len(tail) == len(set(e['id'] for e in tail)) == 100
        assert all(e['role'] == 'buyer' for e in tail)
        await r.close()
        await page.goto("https://other.example/im")
        with pytest.raises(RuntimeError):
            await live_page.Reader(page, "演示甲").snapshot()
        await browser.close()
