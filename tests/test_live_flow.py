"""Offline API -> real DOM reader -> decision -> textbox -> rendered receipt."""
import os
import shutil

from fastapi.testclient import TestClient
import pytest

from fish import live, personal_browser as login
from fish.main import create_app
from test_live import Browser, Desk, HEADERS, NAME, ok, until
from test_live_page import demo_html


def test_offline_web_inbox_conversation(tmp_path, monkeypatch):
    executable = (os.getenv("CHROME_BIN") or login._installed() or
                  shutil.which("google-chrome") or shutil.which("chromium"))
    if not executable:
        pytest.skip("Need a local Chrome or Edge for the offline inbox")

    served = []

    async def intercept(route):
        if route.request.url != login.INBOX or route.request.resource_type != "document":
            return await route.abort()
        served.append(route.request.url)
        await route.fulfill(content_type="text/html; charset=utf-8", body=demo_html(NAME))

    class OfflineWindow(Browser):
        engine = browser = None

        async def messages(self, slot=1):
            # Run Playwright on the same event loop as the real personal window task.
            from playwright.async_api import async_playwright

            if not self.engine:
                self.engine = await async_playwright().start()
                self.browser = await self.engine.chromium.launch(
                    headless=True, executable_path=str(executable),
                    args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"])
                self.context = await self.browser.new_context(offline=True, service_workers="block")
                await self.context.route("**/*", intercept)
                # Simulate the page's online indicator only. The browser stays
                # network-isolated even when exercising an apparently healthy chat.
                await self.context.add_init_script(
                    "Object.defineProperty(navigator,'onLine',{configurable:true,value:true})")
                self.pages = {}
            if slot not in self.pages:
                page = await self.context.new_page()
                await page.goto(login.INBOX)
                self.pages[slot] = page
            self.inbox = self.pages[1]
            return self.pages[slot]

        async def close(self):
            try:
                if self.browser:
                    await self.browser.close()
            finally:
                if self.engine:
                    await self.engine.stop()

    window = OfflineWindow()

    async def opened():
        return window

    monkeypatch.setattr(login, "open_browser", opened)
    monkeypatch.setattr(login, "available", lambda: True)
    monkeypatch.setattr(login, "debug_enabled", lambda: False)
    monkeypatch.setattr(live, "POLL", .08)
    app = create_app(tmp_path, workers=False, desktop_login=True)
    with TestClient(app, headers=HEADERS, client=("127.0.0.1", 1234), base_url="http://127.0.0.1") as c:
        ok(c.post("/api/setup", json={"password": "only-for-unit-tests"}))
        desk = Desk(c, window)
        assert desk.start(auto=True)["status"] == "auto"
        assert served == [login.INBOX]

        def arrive(text):
            c.portal.call(window.inbox.evaluate, "text => { window.appendMessage('buyer', text) }", text)

        def sent():
            return c.portal.call(window.inbox.evaluate, "window.sent")

        def received(count):
            state = desk.state()
            assert state["status"] == "auto", state["hint"]
            return sum(m["role"] == "seller" for m in state["messages"]) == count

        assert sent() == []
        arrive("请问是什么材质？")
        until(lambda: received(1))
        assert sent() == ["纯棉材质。"]
        # This follow-up has no keyword. It needs the previous confirmed seller turn.
        arrive("再说一遍")
        until(lambda: received(2))
        assert sent() == ["纯棉材质。", "纯棉材质。"]
        assert ok(desk.post("takeover"))["status"] == "human"
        arrive("还有别的材质吗？")
        until(lambda: desk.state()["messages"][-1]["text"] == "还有别的材质吗？")
        # Observe further quiet polls before stopping so stop cannot hide a delayed send.
        for hidden in (True, False):
            c.portal.call(window.inbox.evaluate,
                          "v => { document.querySelector('.ant-badge-count').hidden = v }", hidden)
            until(lambda: desk.state()["unread"] == int(not hidden))
        assert desk.state()["status"] == "human" and not desk.state()["draft"]
        # Same login, three independent pages. Opening a second copy must not
        # let another reply engine take the same buyer.
        def state(n):
            return ok(c.get(desk.url, params={"slot": n}))

        def change(n, action, **data):
            return desk.post(action, state(n), slot=n, **data)

        for n in (2, 3):
            assert ok(change(n, "open"))["slot"] == n
            duplicate = change(n, "watch")
            assert duplicate.status_code == 409 and "示例买家" not in duplicate.text
            c.portal.call(window.pages[n].evaluate, """name => {
                document.querySelector('aside div div').innerText = name
                document.querySelector('[class*=text1]').innerText = name
            }""", "模拟顾客" + str(n))
            assert ok(change(n, "watch"))["status"] == "watching"
            assert ok(change(n, "auto"))["status"] == "auto"
        assert served == [login.INBOX] * 3
        for n, text in [(2, "材质呢"), (3, "可以便宜吗")]:
            c.portal.call(window.pages[n].evaluate, "text => window.appendMessage('buyer', text)", text)
        until(lambda: state(2)["sent"] == state(3)["sent"] == 1)
        assert c.portal.call(window.pages[2].evaluate, "sent") == ["纯棉材质。"]
        assert "96.00" in c.portal.call(window.pages[3].evaluate, "sent[0]")
        assert "可以便宜吗" not in str(state(2)) and "材质呢" not in str(state(3))
        assert sent() == ["纯棉材质。", "纯棉材质。"]
        assert all(row["status"] == "human" for row in ok(change(1, "takeover_all"))["slots"])
        assert ok(desk.post("stop"))["status"] == "idle"
        assert sent() == ["纯棉材质。", "纯棉材质。"]

        # An explicit selection in the second tab opens the row that was
        # discovered in the first tab. Only its last buyer text may be drafted.
        assert ok(change(2, "stop"))["status"] == "idle"
        target = window.pages[2]
        c.portal.call(target.evaluate, """() => {
            const side = document.querySelector('aside')
            const row = side.lastElementChild
            row.onclick = () => {
                side.firstElementChild.classList.remove('conversation-item-active--test')
                row.classList.add('conversation-item-active--test')
                row.querySelector('sup').remove()
                document.querySelector('[class*=text1]').innerText = '其他买家'
                list.querySelector('ul').replaceChildren()
                appendMessage('buyer','不要读取较早咨询')
                appendMessage('buyer','新会话的材质呢')
            }
        }""")
        assert ok(desk.post("discover"))["discovery"]["enabled"]
        until(lambda: desk.state()["discovery"]["items"])
        item, = desk.state()["discovery"]["items"]
        assert item["slot"] == 1 and item["position"] == item["unread"] == 2
        assert "其他买家" not in str(item) and "peer_key" not in item
        opened_row = ok(change(2, "pick", candidate=item["id"]))
        assert opened_row["discovery"]["picked_seconds"][1] > 0
        assert ok(change(2, "watch", continuous=True))["continuous"]
        until(lambda: state(2)["draft"] == "纯棉材质。")
        assert "新会话的材质呢" in str(state(2)) and "不要读取较早咨询" not in str(state(2))
        assert ok(change(2, "auto"))["status"] == "auto"
        # Remove the synthetic online indication so the real offline state
        # interrupts the poll. A temporary outage must never re-enable sending.
        c.portal.call(target.evaluate, "delete navigator.onLine")
        until(lambda: state(2)["retry_seconds"] > 0)
        assert state(2)["status"] == "watching"
        c.portal.call(target.evaluate, """() => {
            Object.defineProperty(navigator,'onLine',{configurable:true,value:true})
            appendMessage('buyer','恢复后的材质呢')
        }""")
        until(lambda: state(2)["draft"] == "纯棉材质。")
        assert state(2)["status"] == "watching" and not state(2)["retry_seconds"]
        assert c.portal.call(target.evaluate, "sent") == ["纯棉材质。"]
        assert desk.personal("disconnect")["status"] == "closed"
