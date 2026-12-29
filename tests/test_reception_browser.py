"""Real API and DOM reader on a synthetic, network-isolated inbox."""
import os
import shutil

from fastapi.testclient import TestClient
import pytest

from fish import live, personal, personal_browser as login
from fish.main import create_app
from test_live import Browser, Desk, HEADERS, NAME, ok, until
from test_live_page import demo_html


def test_inbox_to_managed_reply(tmp_path, monkeypatch):
    executable = (os.getenv("CHROME_BIN") or login._installed() or
                  shutil.which("google-chrome") or shutil.which("chromium"))
    if not executable:
        pytest.skip("Need a local Chrome or Edge for the offline inbox")

    class Inbox(Browser):
        engine = None

        async def messages(self, slot=1, *, background=False):
            from playwright.async_api import async_playwright

            assert slot == 1 and self.inbox is None
            self.engine = await async_playwright().start()
            browser = await self.engine.chromium.launch(
                headless=True, executable_path=str(executable),
                args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"])
            context = await browser.new_context(offline=True, service_workers="block")

            async def route(request):
                if request.request.url == login.INBOX and request.request.resource_type == "document":
                    await request.fulfill(content_type="text/html; charset=utf-8", body=demo_html(NAME))
                else:
                    await request.abort()

            await context.route("**/*", route)
            await context.add_init_script("Object.defineProperty(navigator, 'onLine', {value:true})")
            self.inbox = await context.new_page()
            await self.inbox.goto(login.INBOX)
            await self.inbox.evaluate("""() => {
                const side = document.querySelector('aside')
                const row = side.lastElementChild
                const active = 'conversation-item-active--test'
                const title = document.querySelector('[class*=text1]')
                window.opened = 0
                side.firstElementChild.classList.remove(active)
                title.hidden = true
                list.querySelector('ul').replaceChildren()
                row.insertAdjacentHTML('beforeend','<time>刚刚</time>')
                row.onclick = () => {
                    opened++
                    row.classList.add(active)
                    row.querySelector('sup').remove()
                    title.hidden = false
                    title.innerText = '其他买家'
                    const link = document.createElement('a')
                    link.href = '/item?id=47831'
                    link.innerText = '商品详情'
                    title.parentElement.append(link)
                    appendMessage('buyer', '开始接待前的咨询')
                    appendMessage('buyer', '基础版')
                    appendMessage('buyer', '什么材质')
                }
            }""")
            return self.inbox

        async def close(self):
            if self.engine is not None:
                await self.engine.stop()

    window = Inbox()

    async def opened():
        return window

    monkeypatch.setattr(login, "open_browser", opened)
    monkeypatch.setattr(login, "available", lambda: True)
    monkeypatch.setattr(login, "debug_enabled", lambda: False)
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", .12)
    monkeypatch.setattr(live, "POLL", .08)
    app = create_app(tmp_path, workers=False, desktop_login=True)
    with TestClient(app, headers=HEADERS, client=("127.0.0.1", 1234), base_url="http://127.0.0.1") as c:
        ok(c.post("/api/setup", json={"password": "only-for-unit-tests"}))
        desk = Desk(c, window)
        desk.save()
        product = dict(product_id=desk.item["id"], version=1)
        ok(c.post("/api/readonly/mapping", json=dict(
            **product, account_id=desk.account, account_version=1, mapping_version=0,
            provider_item="47831")))
        desk.personal("messages")

        def evaluate(script):
            return c.portal.call(window.inbox.evaluate, script)

        config = dict(revision=0, entries=[dict(**product, mode="auto")], delay_seconds=0)
        assert not desk.state()["reception"]["enabled"]
        assert ok(desk.post("reception", reception=config))["reception"]["enabled"]
        until(lambda: desk.state()["discovery"]["items"])
        assert evaluate("opened") == 0 and not evaluate("sent")
        # A badge increase means only the last two texts are eligible.
        evaluate("document.querySelector('sup').innerText='4'")
        until(lambda: desk.state()["sent"] == 1)
        state = desk.state()
        assert state["received"] == 2 and state["continuous"] and state["managed"]
        assert state["product_id"] == product["product_id"] and state["status"] == "auto"
        assert "开始接待前的咨询" not in str(state) and "/item?" not in str(state)
        assert "其他买家" not in str(state)
        assert evaluate("opened") == 1 and evaluate("sent") == ["纯棉材质。"]
        assert ok(desk.post("takeover"))["status"] == "human"
        evaluate("appendMessage('buyer','再问问材质')")
        until(lambda: desk.state()["received"] == 3)
        assert desk.state()["status"] == "human" and not desk.state()["draft"]
        assert not ok(desk.post("takeover_all"))["reception"]["enabled"]
        assert evaluate("opened") == 1 and evaluate("sent") == ["纯棉材质。"]
        assert desk.personal("disconnect")["status"] == "closed"
