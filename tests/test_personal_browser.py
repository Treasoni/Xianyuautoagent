"""Check the real DOM reader in an offline, disposable browser, never a seller profile."""
import asyncio
import base64
import os
import shutil

import pytest

from fish import personal_browser as login


@pytest.mark.parametrize("url", [
    "http://www.goofish.com/", "https://www.goofish.com.bad.example/",
    "https://www.goofish.com@other.example/", "https://www.goofish.com:8443/",
    "https://other.example/?site=www.goofish.com", "file:///personal", "https://[broken",
])
def test_login_origin(url):
    assert not login._official(url)


def test_local_executable_only(monkeypatch):
    monkeypatch.setattr(login, "_installed", lambda: None)
    assert not login.available()
    with pytest.raises(RuntimeError):
        asyncio.run(login.open_browser())


def test_debug_output_blocks_launch(monkeypatch):
    monkeypatch.setenv("DEBUGP", "1")
    assert login.debug_enabled() and not login.available()
    with pytest.raises(RuntimeError):
        asyncio.run(login.open_browser())


def test_cancel_during_driver_start():
    class Driver:
        stopped = False

        async def start(self):
            await asyncio.sleep(0)
            return self

        async def stop(self):
            self.stopped = True

    async def cancel():
        driver = Driver()
        task = asyncio.create_task(login._start_engine(driver))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert driver.stopped

    asyncio.run(cancel())


def test_browser_self_check():
    executable = (os.getenv("CHROME_BIN") or login._installed() or
                  shutil.which("google-chrome") or shutil.which("chromium"))
    if not executable:
        pytest.skip("Need a local Chrome or Edge for the browser fixture")
    asyncio.run(check_browser(str(executable)))


async def check_browser(executable):
    from playwright.async_api import async_playwright

    def header(label, href):
        return f'<div class="user-order-container--demo"><a href="{href}"><div class="nick--demo">{label}</div></a></div>'

    def profile(who="演示甲", edit="编辑资料", avatar="/picture-a", name="演示甲"):
        return header(who, "/personal") + f"""
            <div class="personalWrap--demo">
            <div class="avatarWrapper--demo"><img width="30" height="30" src="{avatar}"></div>
            <div class="infoTop--demo"><span class="nick--demo">{name}</span></div>
            <button>{edit}</button></div>"""

    document = profile()
    requests = []
    async def serve(route):
        url = route.request.url
        requests.append(url)
        if url.startswith(login.HOME+"picture-"):
            return await route.fulfill(content_type="image/gif", body=base64.b64decode(
                "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="))
        await route.fulfill(content_type="text/html; charset=utf-8", body=document)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=executable, headless=True)
        context = await browser.new_context(service_workers="block")
        await context.route("**/*", serve)
        page = await context.new_page()
        window = login.Session(pw, browser, page)
        document = header("登录", "").replace('href=""', '')
        await page.goto(login.HOME)
        assert (await window.observe())[0] == "waiting"
        document = profile()
        await page.reload()
        document = header("登录", "")
        assert (await window.observe())[0] == "checking"
        assert page.url == login.PROFILE
        assert (await window.observe())[0] == "checking"
        document = profile()
        await page.reload()
        await page.wait_for_load_state()
        observed, marker, nick = await window.observe()
        assert observed == "identified" and nick == "演示甲" and marker.startswith("profile:")
        assert (await window.observe(fresh=True))[1] == marker
        document = profile(avatar="/picture-a?size=40")
        assert (await window.observe(fresh=True))[1] == marker
        document = profile(avatar="/picture-b")
        assert (await window.observe(fresh=True))[1] != marker
        await window.messages()
        assert window.inbox.url == login.INBOX and page.url == login.PROFILE
        await window.messages()
        assert len(context.pages) == 2
        assert requests.count(login.INBOX) == 1
        first, second, third = window.inbox, await window.messages(2), await window.messages(3)
        assert len(context.pages) == 4 and len({first, second, third}) == 3
        for i, tab in enumerate((first, second, third), 1):
            assert (await tab.title()).startswith(f"鱼伴 · 会话 {i}")
            assert await tab.locator('#yuban-inbox-hint').count() == 1
            assert await tab.locator('#yuban-inbox-hint').evaluate("el => getComputedStyle(el).pointerEvents") == "none"
        assert not await page.locator('#yuban-inbox-hint').count()
        await second.evaluate("""() => {
            const draft = document.createElement('textarea')
            draft.value = '未发出的演练草稿'
            document.body.append(draft)
        }""")
        count = len(requests)
        assert await window.messages(2) is second and await window.messages() is first
        assert await second.input_value("textarea") == "未发出的演练草稿"
        assert len(requests) == count
        await third.close()
        assert await window.messages(3) is not third
        assert len(context.pages) == 4 and window.inbox is first
        assert await second.input_value("textarea") == "未发出的演练草稿"
        with pytest.raises(ValueError):
            await window.messages(4)
        document = header("登录", "")
        await page.reload()
        assert (await window.observe())[0] == "expired"
        for document in (profile(edit="关注"), profile(name="演示乙"),
                         profile().replace('class="avatarWrapper', 'hidden class="avatarWrapper'),
                         profile().replace('href="/personal"', 'href=""'),
                         profile().replace('href="/personal"', 'href="/personal?userId=1"')):
            await page.reload()
            assert (await window.observe()) == ("checking", "", "")
        document = profile()
        await page.goto(login.PROFILE+"?userId=1")
        assert (await window.observe())[0] == "checking"
        await page.goto("https://other.example/personal")
        assert (await window.observe())[0] == "verify"
        await page.close()
        assert (await window.observe())[0] == "closed"
        assert requests.count(login.INBOX) == 4  # Three distinct tabs plus the closed tab's replacement.
        await browser.close()
