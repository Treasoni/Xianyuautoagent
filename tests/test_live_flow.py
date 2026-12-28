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

        async def messages(self):
            # Run Playwright on the same event loop as the real personal window task.
            from playwright.async_api import async_playwright

            self.engine = await async_playwright().start()
            self.browser = await self.engine.chromium.launch(
                headless=True, executable_path=str(executable),
                args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"])
            context = await self.browser.new_context(offline=True, service_workers="block")
            await context.route("**/*", intercept)
            self.inbox = await context.new_page()
            await self.inbox.goto(login.INBOX)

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
        assert ok(desk.post("stop"))["status"] == "idle"
        assert sent() == ["纯棉材质。", "纯棉材质。"]
        assert desk.personal("disconnect")["status"] == "closed"
