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


async def exercise(executable):
    from playwright.async_api import async_playwright, Error
    refused = (RuntimeError, Error)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=executable, headless=True)
        context = await browser.new_context(service_workers="block")
        await context.route("**/*", lambda route: route.fulfill(
            content_type="text/html; charset=utf-8", body=demo_html("演示甲")))
        page = await context.new_page()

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
        await page.goto("https://other.example/im")
        with pytest.raises(RuntimeError):
            await live_page.Reader(page, "演示甲").snapshot()
        await browser.close()
