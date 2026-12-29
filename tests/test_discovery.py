"""Exercise personal desktop inbox handling with isolated, in-memory tabs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pytest
from fish import discovery, live_page, personal_browser
from test_live import NAME, ok, until
from test_live_slots import create


@pytest.fixture
def inbox(create, monkeypatch):
    account = create()
    data, clicks = {}, []

    async def scan(page, nickname):
        assert nickname == NAME
        if page.closed or getattr(page, "offline", False):
            raise live_page.LayoutError("inbox")
        return [dict(peer_key=k, position=i, unread=v) for i, (k, v) in enumerate(data.items(), 1)]

    async def pick(page, nickname, key, *, allowed):
        assert nickname == NAME and key in data and allowed()
        clicks.append((page, key))
        page.peer = key

    async def wait(page, nickname):
        assert nickname == NAME

    monkeypatch.setattr(live_page, "discover", scan)
    monkeypatch.setattr(live_page, "open_unread", pick)
    monkeypatch.setattr(live_page, "wait_inbox", wait)
    return account, data, clicks


def start(d):
    ok(d.post("open"))
    ok(d.post("discover"))
    until(lambda: d.state()["discovery"]["status"] == "ready")


def test_only_explicit_discovery_and_pick(inbox):
    d, rows, clicks = inbox
    assert d.post("discover").status_code == 409
    assert d.post("pick").status_code == 422
    assert d.post("open", candidate="a"*32).status_code == 422
    assert d.post("pick", candidate="a"*32).status_code == 409
    rows["first-test-key"] = 1
    start(d)
    first = d.state()["discovery"]
    assert first["items"][0]["fresh"] is False and not clicks
    assert not any(s in str(first) for s in ("first-test-key", NAME))
    ok(d.post("open", 2))
    rows["new-test-key"] = 2
    until(lambda: len(d.state()["discovery"]["items"]) == 2)
    newest, old = d.state()["discovery"]["items"]
    assert newest["fresh"] and newest["unread"] == newest["position"] == 2
    assert old["id"] == first["items"][0]["id"]
    assert not clicks
    picked = ok(d.post("pick", 3, candidate=newest["id"]))
    assert clicks == [(d.window.pages[3], "new-test-key")]
    assert picked["status"] == "idle" and not picked["messages"] and not picked["draft"]
    assert picked["discovery"]["picked_seconds"][2] in (119, 120)
    assert d.post("pick", 2, candidate=newest["id"]).status_code == 409
    ok(d.post("takeover_all"))
    assert not any(d.state()["discovery"]["picked_seconds"])
    assert d.post("undiscover", candidate=old["id"]).status_code == 422
    assert ok(d.post("undiscover"))["discovery"]["status"] == "off"
    assert d.post("pick", candidate=old["id"]).status_code == 409


def test_stale_tickets_invalidated_before_click(inbox):
    d, rows, clicks = inbox
    rows["buyer-a"] = 1
    start(d)
    item = d.state()["discovery"]["items"][0]
    rows["buyer-a"] = 4
    assert d.post("pick", candidate=item["id"]).status_code == 409
    until(lambda: bool(d.state()["discovery"]["items"]))
    item2 = d.state()["discovery"]["items"][0]
    assert item2["id"] != item["id"]
    d.window.pages[1].offline = True
    until(lambda: d.state()["discovery"]["status"] == "retry")
    assert d.post("pick", candidate=item2["id"]).status_code == 409
    d.window.pages[1].offline = False
    until(lambda: d.state()["discovery"]["status"] == "ready")
    assert d.state()["discovery"]["items"][0]["id"] != item2["id"]
    d.window.pages[1].closed = True
    until(lambda: d.state()["discovery"]["status"] == "waiting")
    assert not clicks


def test_unread_is_bounded_and_active_buyers_are_filtered(inbox):
    d, rows, clicks = inbox
    rows["synthetic-buyer-1"] = 1
    rows.update({f"buyer-{i}": 1 for i in range(90)})
    start(d)
    first = d.state()["discovery"]["items"]
    assert len(first) == discovery.MAX_ITEMS
    ok(d.post("watch", continuous=True))
    assert first[0]["id"] not in str(d.state()["discovery"])
    assert d.post("pick", 2, candidate=first[0]["id"]).status_code == 409
    assert d.post("pick", candidate=first[1]["id"]).status_code == 409
    ok(d.post("undiscover"))
    assert d.state()["continuous"] and d.state()["status"] == "watching" and not clicks


def test_stop_discovery_while_opening_does_not_click(inbox, monkeypatch):
    d, rows, clicks = inbox
    rows["buyer"] = 1
    start(d)
    event = threading.Event()
    proceed = threading.Event()

    async def delayed(*_):
        event.set()
        while not proceed.is_set():
            await asyncio.sleep(.01)

    monkeypatch.setattr(live_page, "wait_inbox", delayed)
    ticket = d.state()["discovery"]["items"][0]["id"]
    with ThreadPoolExecutor(1) as pool:
        op = pool.submit(d.post, "pick", 2, candidate=ticket)
        try:
            assert event.wait(3)
            assert d.post("watch").status_code == 409
            ok(d.post("undiscover"))
        finally:
            proceed.set()
        assert op.result().status_code == 409
    assert not clicks and not d.state()["discovery"]["enabled"]


@pytest.mark.parametrize("mode", ["continuous", "discover"])
def test_expiry_keeps_explicit_job_but_not_admin_access(inbox, mode):
    d, rows, clicks = inbox
    c = d.client
    ok(d.post("open"))
    if mode == "continuous":
        ok(d.post("watch", continuous=True))
    else:
        ok(d.post("discover"))
    window = c.app.state.personal.windows[d.key]
    owner = window.owner
    window.owner_until = c.app.state.sessions[owner] = time.monotonic() - 1
    assert not ok(c.get("/api/auth"))["authenticated"]
    assert c.get(d.url).status_code == 401
    c.portal.call(c.app.state.personal.revalidate)
    assert c.app.state.personal.windows[d.key] is window
    ok(c.post("/api/login", json=d.credentials))
    state = d.state()
    assert window.owner != owner and owner not in c.app.state.sessions
    assert state["continuous"] if mode == "continuous" else state["discovery"]["enabled"]
    ok(c.post("/api/logout"))
    assert not window.watches and not window.picked and window.finder is None
    assert d.key not in c.app.state.personal.windows


def test_revocation_is_not_expiry(inbox):
    d, _, _ = inbox
    start(d)
    c = d.client
    c.app.state.sessions.clear()
    c.portal.call(c.app.state.personal.revalidate)
    assert d.key not in c.app.state.personal.windows


def test_profile_interruption_cancels_auto_and_recovers_to_human(inbox):
    d, _, clicks = inbox
    start(d)
    ok(d.post("watch", continuous=True))
    ok(d.post("auto"))
    win = d.client.app.state.personal.windows[d.key]
    original = d.window.observe
    interrupted = False
    confirmed = False

    async def unreliable(*, fresh=False):
        nonlocal interrupted, confirmed
        if not interrupted:
            interrupted = True
            raise personal_browser.ProfileUnavailable()
        confirmed |= fresh
        return await original(fresh=fresh)

    d.window.observe = unreliable
    until(lambda: win.recovering)
    assert d.state()["status"] == "human"
    assert d.state()["discovery"]["status"] == "retry"
    until(lambda: confirmed and not win.recovering)
    until(lambda: d.state()["discovery"]["status"] == "ready")
    assert d.state()["status"] == "human" and not clicks and not d.window.pages[1].attempts


def test_logout_invalidates_all_expired_jobs_before_awaiting_close(create):
    first, second = create(), create("乙店")
    for d in (first, second):
        ok(d.post("open"))
        ok(d.post("watch", continuous=True))
        ok(d.post("auto"))
    c = first.client
    manager = c.app.state.personal
    windows = list(manager.windows.values())
    for window in windows:
        window.owner_until = c.app.state.sessions[window.owner] = time.monotonic() - 1
    ok(c.post("/api/login", json=first.credentials))
    states = []

    async def close():
        states.append([len(w.watches) for w in windows])
        await asyncio.sleep(.05)

    first.window.close = close
    ok(c.post("/api/logout"))
    assert states == [[0, 0]] and not manager.windows
