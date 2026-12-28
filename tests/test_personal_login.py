"""Owner-operated website windows. These tests never start a real browser."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import threading
import time

import pytest
from fastapi.testclient import TestClient

from fish import personal, personal_browser
from fish.main import create_app


HEADERS = {"X-Requested-With": "fish"}
LOGIN = {"password": "only-for-unit-tests"}
PROFILE_A, PROFILE_B = "profile:" + "42" * 32, "profile:" + "71" * 32
NAME = "合成测试昵称"
BASE = "/api/personal/"


class Browser:
    def __init__(self):
        self.observation = ("waiting", "", "")
        self.opened = 0
        self.closed = False
        self.hook = None

    def identify(self, marker=PROFILE_A):
        self.observation = ("identified", marker, NAME)

    async def observe(self, *, fresh=False):
        if fresh and self.hook:
            await self.hook()
        return self.observation

    async def messages(self):
        self.opened += 1

    async def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def browsers(monkeypatch):
    windows = []

    async def open_fake():
        windows.append(Browser())
        return windows[-1]

    monkeypatch.setattr(personal_browser, "available", lambda: True)
    monkeypatch.setattr(personal_browser, "open_browser", open_fake)
    monkeypatch.setattr(personal, "POLL_SECONDS", .025)
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", .025)
    return windows


def local(root, *, enabled=True):
    return TestClient(create_app(root, workers=False, desktop_login=enabled), headers=HEADERS,
                      client=("127.0.0.1", 12345), base_url="http://127.0.0.1")


@pytest.fixture
def desk(tmp_path):
    with local(tmp_path) as c:
        c.post("/api/setup", json=LOGIN).raise_for_status()
        yield c


def profile(c, name="演练档案", **kw):
    data = dict(name=name, channel="local") | kw
    return c.post("/api/assist/accounts", json=data).raise_for_status().json()["id"]


def body(session="", version=1):
    return {"session": session, "account_version": version}


def action(c, key, name, session="", version=1):
    r = c.post(BASE + key + "/" + name, json=body(session, version))
    assert r.status_code == 200, r.text
    return r.json()


def wait_for(c, key, status):
    deadline = time.monotonic() + 4
    while True:
        state = c.get(BASE + key).raise_for_status().json()
        assert set(state) == {"status", "hint", "identity", "session", "bound"}
        assert state["hint"]
        if state["status"] == status:
            return state
        assert time.monotonic() < deadline, state["status"]
        time.sleep(.01)


def start(c, key):
    state = action(c, key, "start")
    assert state["status"] == "opening" and state["session"]
    assert wait_for(c, key, "waiting")["session"] == state["session"]
    return state["session"]


def connect(c, key, windows):
    session = start(c, key)
    windows[-1].identify()
    preview = wait_for(c, key, "confirm")
    assert preview["identity"].startswith("合***称 · 本机核对码 ")
    assert PROFILE_A not in str(preview) and NAME not in str(preview)
    state = action(c, key, "confirm", session)
    assert state["status"] == "connected" and state["bound"]
    return session


def test_interactive_login_messages_and_forget_do_not_change_permissions(desk, browsers):
    key = profile(desk)
    before = desk.get("/api/assist").json()
    assert not wait_for(desk, key, "idle")["bound"]
    token = start(desk, key)
    page = browsers[0]
    for state in ("checking", "verify", "waiting"):
        page.observation = (state, "", "")
        assert not wait_for(desk, key, state)["identity"]
    page.identify()
    assert not wait_for(desk, key, "confirm")["bound"]
    assert desk.post(BASE + key + "/messages", json=body(token)).status_code == 409
    assert action(desk, key, "confirm", token)["bound"]
    assert action(desk, key, "messages", token)["status"] == "connected"
    assert page.opened == 1 and desk.get("/api/assist").json() == before
    page.observation = ("verify", "", "")
    assert not wait_for(desk, key, "verify")["identity"]
    page.identify()
    assert wait_for(desk, key, "confirm")["bound"]
    state = action(desk, key, "disconnect", token)
    assert state["bound"] and not state["session"] and page.closed
    assert not action(desk, key, "forget")["bound"]


def test_digest_survives_restart_without_account_data_or_cookies(tmp_path, browsers, caplog):
    with local(tmp_path) as c:
        c.post("/api/setup", json=LOGIN).raise_for_status()
        key = profile(c)
        token = connect(c, key, browsers)
        public = [c.get(path).text for path in ("/api/assist", "/api/assist/vault", "/api/backup",
                                                "/api/state", "/api/audit")]
        for name in ("assist.db", "fish.sqlite3"):
            with closing(sqlite3.connect(tmp_path / name)) as conn:
                public.extend(conn.iterdump())
        for private in (NAME, PROFILE_A, PROFILE_A[8:], token, c.cookies["fish_session"]):
            assert private not in "\n".join(public + [caplog.text])
    assert browsers[0].closed
    with local(tmp_path) as c:
        c.post("/api/login", json=LOGIN).raise_for_status()
        state = wait_for(c, key, "idle")
        assert state["bound"] and not state["session"] and not state["identity"]
        start(c, key)
        browsers[-1].identify(PROFILE_B)
        assert wait_for(c, key, "mismatch")["bound"]
        assert browsers[-1].closed
        connect(c, key, browsers)


def test_two_profiles_cannot_claim_same_identity_and_deletion_releases_it(desk, browsers):
    a, b = profile(desk), profile(desk, "另一档案")
    first, second = start(desk, a), start(desk, b)
    assert first != second
    assert desk.post(BASE + b + "/disconnect", json=body(first)).status_code == 409
    for page in browsers:
        page.identify()
    for key in (a, b):
        wait_for(desk, key, "confirm")
    action(desk, a, "confirm", first)
    state = wait_for(desk, b, "conflict")
    assert not state["bound"] and not state["identity"] and not state["session"]
    assert browsers[1].closed and not browsers[0].closed
    desk.post(f"/api/assist/accounts/{a}/remove", json={"version": 1}).raise_for_status()
    assert browsers[0].closed
    connect(desk, b, browsers)


@pytest.mark.parametrize("command", ["confirm", "messages"])
def test_each_command_requires_fresh_and_matching_identity(desk, browsers, command):
    key = profile(desk)
    token = start(desk, key)
    browsers[0].identify()
    wait_for(desk, key, "confirm")
    if command == "messages":
        action(desk, key, "confirm", token)

    async def switched():
        browsers[0].identify(PROFILE_B)

    browsers[0].hook = switched
    result = action(desk, key, command, token)
    assert result["status"] == "mismatch" and not result["session"]
    assert result["bound"] == (command == "messages")
    assert browsers[0].closed and not browsers[0].opened


def test_changed_profile_while_opening_messages_interrupts_connection(desk, browsers):
    key = profile(desk)
    token = connect(desk, key, browsers)

    async def switch_after_open():
        browsers[0].identify(PROFILE_B)

    browsers[0].messages = switch_after_open
    state = action(desk, key, "messages", token)
    assert state["status"] == "mismatch" and state["bound"] and not state["session"]
    assert browsers[0].closed


def test_bad_profile_and_browser_errors_never_expose_private_details(desk, browsers, caplog):
    key = profile(desk)
    start(desk, key)
    browsers[0].identify("invalid")
    assert not wait_for(desk, key, "failed")["bound"]
    token = start(desk, key)
    browsers[1].identify()
    wait_for(desk, key, "confirm")

    async def error():
        raise RuntimeError(NAME + PROFILE_A)

    browsers[1].hook = error
    result = action(desk, key, "confirm", token)
    assert result["status"] == "failed" and not result["bound"] and browsers[1].closed
    assert NAME not in str(result) + caplog.text and PROFILE_A not in str(result) + caplog.text


@pytest.mark.parametrize("end", ["logout", "pause", "edit", "expire", "closed", "expired"])
def test_owner_and_window_lifecycle_always_stops_browser(desk, browsers, end):
    key = profile(desk)
    connect(desk, key, browsers)
    if end == "logout":
        desk.post("/api/logout", json={}).raise_for_status()
        assert desk.get(BASE + key).status_code == 401
    elif end == "pause":
        desk.post("/api/assist/pause", json={"paused": True}).raise_for_status()
        assert not action(desk, key, "forget")["bound"]
    elif end == "edit":
        desk.post("/api/assist/accounts", json=dict(id=key, version=1, name="新名",
                                                     channel="local")).raise_for_status()
        assert desk.post(BASE + key + "/start", json=body()).status_code == 409
    elif end == "expire":
        desk.app.state.sessions.clear()
        assert desk.get(BASE + key).status_code == 401
        deadline = time.monotonic() + 3
        while not browsers[0].closed:
            assert time.monotonic() < deadline
            time.sleep(.01)
    else:
        browsers[0].observation = (end, "", "")
        state = wait_for(desk, key, end)
        assert not state["identity"] and not state["session"]
    assert browsers[0].closed


def test_pause_during_confirmation_discards_identity(desk, browsers):
    key = profile(desk)
    session = start(desk, key)
    page = browsers[0]
    page.identify()
    wait_for(desk, key, "confirm")
    started = threading.Event()

    async def delayed():
        started.set()
        await asyncio.sleep(10)

    page.hook = delayed
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(desk.post, BASE + key + "/confirm", json=body(session))
        assert started.wait(3)
        desk.post("/api/assist/pause", json={"paused": True}).raise_for_status()
        response = pending.result(timeout=3)
    assert page.closed and response.status_code in (200, 409)
    assert not wait_for(desk, key, "unavailable")["bound"]


def test_only_local_owner_may_start_and_reuse_window(desk, browsers):
    key = profile(desk)
    url = BASE + key
    remote = TestClient(desk.app, base_url="http://127.0.0.1", headers=HEADERS,
                        client=("192.0.2.45", 12345), cookies=desk.cookies)
    assert remote.get(url).status_code == 403
    assert remote.post(url + "/start", json=body()).status_code == 403
    for headers in ({"X-Forwarded-For": "127.0.0.1"}, {"Origin": "https://example.invalid"},
                    {"Forwarded": "for=localhost"}):
        assert desk.post(url + "/start", json=body(), headers=headers).status_code == 403
    for invalid in (body(version=True), body("bad"), body() | {"credentials": "test-only"}):
        assert desk.post(url + "/start", json=invalid).status_code == 422
    assert not browsers
    old = start(desk, key)
    action(desk, key, "disconnect", old)
    token = start(desk, key)
    assert token != old
    assert desk.post(url + "/forget", json=body(old)).status_code == 409
    desk.post("/api/login", json=LOGIN).raise_for_status()
    assert desk.get(url).status_code == 409
    assert desk.post(url + "/disconnect", json=body(token)).status_code == 409


def test_unavailable_or_nonlocal_profile_never_starts(desk, browsers, monkeypatch):
    for channel in ("official", "partner"):
        key = profile(desk, name=channel, channel=channel)
        assert action(desk, key, "start")["status"] == "unavailable"
    key = profile(desk)
    monkeypatch.setattr(personal_browser, "available", lambda: False)
    assert action(desk, key, "start")["status"] == "unavailable"
    assert not browsers


def test_headless_instance_cannot_start_a_window(tmp_path, browsers):
    with local(tmp_path, enabled=False) as c:
        c.post("/api/setup", json=LOGIN).raise_for_status()
        assert action(c, profile(c), "start")["status"] == "unavailable"
        assert not browsers


def test_window_count_start_rate_and_timeout(desk, browsers, monkeypatch):
    ids = [profile(desk, "店铺" + str(i)) for i in range(4)]
    tokens = [start(desk, key) for key in ids[:3]]
    assert desk.post(BASE + ids[-1] + "/start", json=body()).status_code == 429
    for key, token in zip(ids, tokens):
        action(desk, key, "disconnect", token)
    monkeypatch.setattr(personal, "LOGIN_SECONDS", .1)
    for _ in range(3):
        action(desk, ids[-1], "start")
        assert not wait_for(desk, ids[-1], "expired")["session"]
    assert desk.post(BASE + ids[-1] + "/start", json=body()).status_code == 429
    assert all(w.closed for w in browsers)
