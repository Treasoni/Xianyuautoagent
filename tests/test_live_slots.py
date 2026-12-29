"""One synthetic login, independent inboxes. No browser or network required."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import secrets
import threading

import pytest
from fastapi.testclient import TestClient

from fish import duty, live, personal, personal_browser
from fish.main import create_app
from test_live import Browser, HEADERS, NAME, ok, until


class Tab(Browser):
    def __init__(self, slot):
        super().__init__()
        self.thread = secrets.token_hex(16)
        self.peer = f"synthetic-buyer-{slot}"
        self.before_first = None
        self.closed = False

    def is_closed(self):
        return self.closed


class Login(Browser):
    def __init__(self):
        super().__init__()
        self.profile = "profile:" + secrets.token_hex(32)
        self.pages = {}
        self.fail_open = None
        self.fresh = 0

    async def observe(self, *, fresh=False):
        if fresh:
            self.fresh += 1
            await asyncio.sleep(.01)
        return await super().observe(fresh=fresh)

    async def messages(self, slot=1):
        if slot == self.fail_open:
            raise RuntimeError("synthetic-tab-error")
        if slot not in self.pages or self.pages[slot].closed:
            self.pages[slot] = Tab(slot)
        return self.pages[slot]

    async def close(self):
        for page in self.pages.values():
            page.closed = True


class Reader:
    def __init__(self, page, nickname):
        assert nickname == NAME
        self.page = page
        self.peer_key = ""
        self.send = page.send

    async def snapshot(self):
        if not self.peer_key:
            if self.page.before_first:
                await self.page.before_first()
            self.peer_key = self.page.peer
        return await self.page.snapshot()

    async def close(self):
        self.page.released += 1


class Account:
    def __init__(self, c, window, name, monkeypatch, external):
        self.client, self.window = c, window
        self.key = ok(c.post("/api/assist/accounts", json=dict(name=name, channel="local")))["id"]
        self.personal = "/api/personal/" + self.key
        self.url = "/api/live/" + self.key
        self.session = ""
        self.session = self.login("start")["session"]
        until(lambda: ok(c.get(self.personal))["status"] == "confirm")
        assert self.login("confirm")["status"] == "connected"
        item = ok(c.post("/api/assist/products", json=dict(
            account_id=self.key, name="演练商品", variant="常规款", price=9900,
            floor=9000, stock=20, shipping=0, delivery="parcel")))
        self.product = dict(product_id=item["id"], version=1)
        if external:
            monkeypatch.setenv(duty._env(self.key, False), secrets.token_urlsafe(32))
        ok(c.post("/api/duty/rules", json=dict(
            **self.product, account_id=self.key, account_version=1, revision=0,
            sku="demo", enabled=external, auto_delivery=False,
            policy=dict(keywords=[dict(word="材质", reply="纯棉材质。")]))))

    def login(self, action):
        return ok(self.client.post(self.personal + "/" + action,
                                   json=dict(session=self.session, account_version=1)))

    def state(self, slot=1):
        return ok(self.client.get(self.url, params={"slot": slot}))

    def post(self, action, slot=1, **changes):
        state = self.state(slot)
        body = dict(session=self.session, account_version=1, token=state["token"], rev=state["rev"], slot=slot)
        if action == "watch":
            body.update(self.product, qty=slot)
        return self.client.post(self.url + "/" + action, json=body | changes)

    def start(self, slot):
        ok(self.post("open", slot))
        state = ok(self.post("watch", slot))
        assert state["status"] == "watching"
        return self.window.pages[slot]


@pytest.fixture
def create(tmp_path, monkeypatch):
    monkeypatch.setattr(personal_browser, "available", lambda: True)
    monkeypatch.setattr(personal_browser, "debug_enabled", lambda: False)
    monkeypatch.setattr(live.live_page, "Reader", Reader)
    monkeypatch.setattr(live, "POLL", .03)
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", .15)
    app = create_app(tmp_path, workers=False, desktop_login=True)
    with TestClient(app, headers=HEADERS, client=("127.0.0.1", 1234), base_url="http://127.0.0.1") as c:
        credentials = dict(password=secrets.token_urlsafe(24))
        ok(c.post("/api/setup", json=credentials))

        def account(name="甲店", *, external=False):
            window = Login()

            async def opened():
                return window

            monkeypatch.setattr(personal_browser, "open_browser", opened)
            account = Account(c, window, name, monkeypatch, external)
            account.credentials = credentials
            return account

        yield account


def test_default_inbox_slot_validation_and_summary_isolation(create):
    d = create()
    idle = ok(d.client.get(d.url))
    assert idle["slot"] == 1 and len(idle["slots"]) == 3
    assert not any(s["opened"] for s in idle["slots"])
    assert not idle["records"] and idle["sent"] == idle["received"] == 0
    for bad in (0, 4, "abc"):
        assert d.client.get(d.url, params={"slot": bad}).status_code == 422
    for bad in (0, 4, True, 1.5, "2"):
        body = dict(session=d.session, account_version=1, token="", rev=0, slot=bad)
        assert d.client.post(d.url + "/open", json=body).status_code == 422
    assert d.post("open", delay_seconds=2).status_code == 422
    d.login("messages")
    assert [s["opened"] for s in d.state()["slots"]] == [True, False, False]
    assert d.post("watch", 2).status_code == 409
    d.start(1)
    tab = d.start(2)
    tab.add("乙款的材质是什么")
    until(lambda: d.state(2)["draft"])
    second = d.state(2)
    assert ok(d.post("open", 2))["draft"] == second["draft"]
    assert d.window.pages[2] is tab
    first = d.state()
    assert not first["messages"] and not first["draft"]
    for value in (second["token"], second["draft"], tab.peer, tab.thread, tab.events[-1]["text"]):
        assert value not in str(first)
    assert all(set(s) == {"slot", "status", "thread", "product_id", "qty", "busy",
                          "opened", "received", "sent", "retry_seconds", "cooldown_seconds"}
               for s in first["slots"])
    assert first["slots"][1]["received"] == 1 and first["slots"][1]["qty"] == 2
    assert d.post("stop", 1, token=second["token"]).status_code == 409


def test_simultaneous_watch_same_buyer_has_exactly_one_winner(create):
    d = create()
    barrier = asyncio.Barrier(2)
    for slot in (1, 2):
        ok(d.post("open", slot))
        tab = d.window.pages[slot]
        tab.peer = "same-buyer"
        tab.before_first = barrier.wait
    before = d.window.fresh
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda slot: d.post("watch", slot), (1, 2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert d.window.fresh == before + 2
    winner = 1 if responses[0].status_code == 200 else 2
    other = 3 - winner
    assert "同一买家" in responses[other - 1].text
    assert d.window.pages[other].released == 1
    ok(d.post("stop", winner))
    d.window.pages[other].before_first = None
    assert ok(d.post("watch", other))["status"] == "watching"


def test_account_takeover_interrupts_even_pending_watch(create):
    d = create()
    ok(d.post("open", 3))
    started, finish = threading.Event(), threading.Event()

    async def delay():
        started.set()
        while not finish.is_set():
            await asyncio.sleep(.01)

    d.window.pages[3].before_first = delay
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(d.post, "watch", 3)
        try:
            assert started.wait(3)
            ok(d.post("takeover_all", token="a" * 32, rev=123))
        finally:
            finish.set()
        assert result.result(timeout=4).status_code == 409
    assert d.state(3)["status"] == "idle" and d.window.pages[3].released == 1


def test_three_concurrent_replies_and_account_scoped_takeover(create):
    d, other = create(), create("乙店")
    other.start(1)
    ok(other.post("auto"))
    for slot in (1, 2, 3):
        d.start(slot)
    with ThreadPoolExecutor(max_workers=3) as pool:
        armed = list(pool.map(lambda slot: ok(d.post("auto", slot)), (1, 2, 3)))
    assert all(s["status"] == "auto" for s in armed)
    for page in d.window.pages.values():
        page.add("什么材质")
    until(lambda: all(row["sent"] == 1 for row in d.state()["slots"]))
    assert all(row["received"] == 1 for row in d.state()["slots"])
    assert all(p.sent == ["纯棉材质。"] for p in d.window.pages.values())
    single = ok(d.post("takeover", 2))
    assert [s["status"] for s in single["slots"]] == ["auto", "human", "auto"]
    assert ok(d.post("resume", 2))["status"] == "watching"
    assert d.post("resume", 2).status_code == 409
    assert d.post("takeover_all", session=other.session).status_code == 409
    assert d.post("takeover_all", account_version=2).status_code == 409
    all_human = ok(d.post("takeover_all", 3, token="f" * 32, rev=999))
    assert all(row["status"] == "human" for row in all_human["slots"])
    assert other.state()["status"] == "auto"
    d.login("disconnect")
    assert all(page.closed for page in d.window.pages.values())
    assert not any(row["opened"] for row in d.state()["slots"])
    assert other.state()["status"] == "auto"


def test_closed_or_broken_tab_is_isolated_and_pause_cleans_all(create):
    d = create()
    first, second = d.start(1), d.start(2)
    previous = d.state(2)["token"]
    d.window.fail_open = 3
    assert d.post("open", 3).status_code == 409
    assert d.state(1)["status"] == "watching"
    second.closed = True
    assert d.state(2)["status"] == "lost"
    until(lambda: second.released == 1)
    replacement = d.start(2)
    assert replacement is not second
    assert d.post("stop", 2, token=previous).status_code == 409
    first.add("材质")
    until(lambda: d.state(1)["draft"])
    ok(d.client.post("/api/assist/pause", json={"paused": True}))
    assert first.closed and replacement.closed
    assert all(s["status"] == "idle" and not s["opened"] for s in d.state()["slots"])
    until(lambda: first.released == replacement.released == 1)


def test_resume_only_restores_drafts_and_never_replays_human_messages(create):
    d = create(external=True)
    page = d.start(3)
    ok(d.post("takeover", 3))
    page.busy = True
    page.add("材质")
    until(lambda: d.state(3)["busy"] and d.state(3)["received"] == 1)
    assert d.post("resume", 3).status_code == 409
    page.busy = False
    until(lambda: not d.state(3)["busy"])
    state = ok(d.post("resume", 3))
    assert state["status"] == "watching" and not state["can_auto"] and not state["draft"]
    page.add("新咨询的材质")
    until(lambda: d.state(3)["draft"])
    for action in ("auto", "send"):
        assert d.post(action, 3).status_code == 409
    assert not page.sent


def test_unverifiable_peer_is_not_bound(create):
    d = create()
    ok(d.post("open", 2))
    page = d.window.pages[2]
    page.peer = ""
    assert d.post("watch", 2).status_code == 409

    async def ambiguous():
        raise live.live_page.LayoutError("unstable")

    page.before_first = ambiguous
    response = d.post("watch", 2)
    assert response.status_code == 409 and "稳定" in response.json()["detail"]
    assert page.released == 2 and not d.state(2)["token"]
