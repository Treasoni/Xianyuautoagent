"""Exercise the real owner, login and duty routes with an in-memory website double."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import secrets
import sqlite3
import threading
import time

from fastapi.testclient import TestClient
import pytest

from fish import duty, live, live_reply, personal, personal_browser
from fish.main import create_app


NAME = "实时演练昵称"
THREAD = "opaque-conversation-marker"
HEADERS = {"X-Requested-With": "fish"}


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def until(test):
    deadline = time.monotonic() + 5
    while not test():
        assert time.monotonic() < deadline
        time.sleep(.01)


class Browser:
    def __init__(self):
        self.inbox = None
        self.profile = "profile:" + "ad" * 32
        self.thread = THREAD
        self.events = []
        self.add("既有消息，仅用于确认会话位置")
        self.busy = False
        self.sent = []
        self.attempts = 0
        self.released = 0
        self.hook = self.receipt = None

    async def observe(self, *, fresh=False):
        return "identified", self.profile, NAME

    async def messages(self):
        self.inbox = self

    async def close(self):
        self.inbox = None

    def add(self, text, role="buyer"):
        key = "event-" + str(len(self.events))
        self.events.append(dict(id=key, role=role, text=text))
        return key

    async def snapshot(self):
        return dict(thread=self.thread, events=list(self.events), busy=self.busy, unread=3)

    async def send(self, thread, last_id, text, allowed):
        self.attempts += 1
        if self.hook:
            await self.hook()
        if self.thread != thread or self.events[-1]["id"] != last_id or self.busy or not allowed():
            raise RuntimeError("unsafe")
        self.sent.append(text)
        if self.receipt:
            return self.receipt(text)
        return self.add(text, "seller")


class Desk:
    def __init__(self, c, page):
        self.c, self.page = c, page
        self.account = ok(c.post("/api/assist/accounts", json=dict(name="演练店", channel="local")))["id"]
        self.item = ok(c.post("/api/assist/products", json=dict(
            account_id=self.account, name="课程", variant="基础版", delivery="text",
            price=9900, floor=9000, shipping=0, stock=5)))
        self.product = dict(product_id=self.item["id"], version=1, qty=1)
        self.rule = dict(account_id=self.account, account_version=1, product_id=self.item["id"],
                         revision=0, version=1, sku="item-a", enabled=False, auto_delivery=False,
                         policy=dict(steps=[300, 500], keywords=[dict(word="材质", reply="纯棉材质。")]))
        self.login = "/api/personal/" + self.account
        self.url = "/api/live/" + self.account
        self.session = self.personal("start", "")["session"]
        until(lambda: ok(c.get(self.login))["status"] == "confirm")
        assert self.personal("confirm")["status"] == "connected"

    def save(self, **changes):
        ok(self.c.post("/api/duty/rules", json=self.rule | changes))

    def personal(self, action, session=None):
        data = dict(account_version=1, session=self.session if session is None else session)
        return ok(self.c.post(self.login + "/" + action, json=data))

    def state(self):
        return ok(self.c.get(self.url))

    def post(self, action, state=None, **changes):
        state = state or self.state()
        body = dict(account_version=1, session=self.session, token=state["token"], rev=state["rev"])
        if action == "watch":
            body.update(self.product)
        return self.c.post(self.url + "/" + action, json=body | changes)

    def start(self, auto=False):
        self.save()
        self.personal("messages")
        state = ok(self.post("watch"))
        assert state["status"] == "watching" and state["can_auto"]
        return ok(self.post("auto")) if auto else state

    def wait(self, key, value=None):
        def ready():
            self.last = self.state()
            return self.last[key] if value is None else self.last[key] == value
        until(ready)
        return self.last


@pytest.fixture
def d(tmp_path, monkeypatch):
    page = Browser()

    async def new_browser():
        return page

    class Reader:
        def __init__(self, inbox, name):
            assert inbox is page and name == NAME
            self.snapshot = page.snapshot
            self.send = page.send

        async def close(self):
            page.released += 1

    monkeypatch.setattr(personal_browser, "available", lambda: True)
    monkeypatch.setattr(personal_browser, "debug_enabled", lambda: False)
    monkeypatch.setattr(personal_browser, "open_browser", new_browser)
    monkeypatch.setattr(live.live_page, "Reader", Reader)
    monkeypatch.setattr(live, "POLL", .025)
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", .1)
    with TestClient(create_app(tmp_path, workers=False, desktop_login=True), client=("127.0.0.1", 1234),
                    base_url="http://127.0.0.1", headers=HEADERS) as c:
        ok(c.post("/api/setup", json={"password": "only-for-unit-tests"}))
        yield Desk(c, page)


def test_requires_local_confirmed_window_open_inbox_and_current_rule(d):
    assert d.state()["status"] == "idle"
    assert d.post("watch").status_code == 409
    d.personal("messages")
    assert d.post("watch").status_code == 409
    d.save()
    for changes in (dict(account_version=2), dict(version=2), dict(session="a" * 32),
                    dict(product_id="b" * 32), dict(token="ab" * 16), dict(qty=True), dict(qty=101)):
        assert d.post("watch", **changes).status_code in (404, 409, 422)
    remote = TestClient(d.c.app, base_url="http://127.0.0.1", client=("192.0.2.11", 46),
                        headers=HEADERS, cookies=d.c.cookies)
    assert remote.get(d.url).status_code == 403
    state = ok(d.post("watch"))
    assert state["thread"] and THREAD not in str(state) and NAME not in str(state)
    assert d.post("watch").status_code == 409
    assert d.post("send", text="不接受自由文本").status_code == 422
    assert d.post("auto", rev=0).status_code == 409
    assert not d.page.sent


def delayed(d, seconds):
    d.save()
    d.personal("messages")
    started = ok(d.post("watch", delay_seconds=seconds))
    assert started["delay_seconds"] == seconds
    assert 0 < started["remaining_seconds"] <= live.LIFETIME
    return ok(d.post("auto"))


def test_automatic_delay_and_bounded_private_receipts(d):
    delayed(d, 1)
    start = time.monotonic()
    d.page.add("麻烦介绍材质")
    pending = d.wait("wait_seconds")
    assert not d.page.sent and pending["received"] == 1 and pending["sent"] == 0
    assert pending["records"][0]["event"] == "等待发送"
    receipt = d.wait("sent", 1)
    assert time.monotonic() - start >= 1
    assert receipt["received"] == 1 and not receipt["wait_seconds"]
    assert receipt["records"][0]["event"] == "网页回显"
    assert d.page.sent == ["纯棉材质。"]
    assert ok(d.post("takeover"))["status"] == "human"
    for _ in range(35):
        d.page.add("不断发送的咨询")
        d.wait("received", _+2)
    records = d.state()["records"]
    assert len(records) == 30 and records[0]["at"] >= records[-1]["at"]
    for state in (receipt, pending, d.state()):
        assert all(text not in str(state["records"]) for text in
                   ("麻烦介绍材质", "纯棉材质", "不断发送的咨询", NAME, THREAD, state["token"]))
    assert not ok(d.post("stop"))["records"]


def test_auto_does_not_send_obsolete_proposal_during_grace_period(d):
    delayed(d, 30)
    d.page.add("材质")
    d.wait("wait_seconds")
    d.page.add("我申请退款")
    stopped = d.wait("status", "human")
    assert any(entry["event"] == "取消旧建议" for entry in stopped["records"])
    assert not stopped["draft"] and not stopped["wait_seconds"] and not d.page.attempts


def test_shared_keyword_revision_cancels_queued_reply(d):
    def shared(revision, words):
        ok(d.c.post("/api/duty/shared", json=dict(account_id=d.account, account_version=1,
            revision=revision, keywords=words)))

    shared(0, [dict(word="清洁", reply="建议用软布擦拭。"),
               dict(word="这款材质", reply="以商品说明为准。")])
    d.save()
    d.personal("messages")
    ok(d.post("watch", delay_seconds=30))
    d.page.add("这款材质")
    assert d.wait("draft")["draft"] == "纯棉材质。"
    assert ok(d.post("auto"))["status"] == "auto"
    d.page.add("如何清洁")
    delayed_state = d.wait("wait_seconds")
    assert delayed_state["draft"] == "建议用软布擦拭。"
    assert "通用关键词" in str(delayed_state["records"])
    shared(1, [])
    assert d.wait("status", "lost")["wait_seconds"] == 0
    assert not d.page.attempts


def test_confirmed_shared_answer_may_be_repeated_in_same_watch(d):
    ok(d.c.post("/api/duty/shared", json=dict(account_id=d.account, account_version=1, revision=0,
        keywords=[dict(word="清洁", reply="建议用软布擦拭。")])))
    d.start(auto=True)
    d.page.add("怎么清洁")
    d.wait("sent", 1)
    d.page.add("再说一遍")
    d.wait("sent", 2)
    assert d.page.sent == ["建议用软布擦拭。"] * 2
    assert "复述上文" in str(d.state()["records"])


def test_resume_drafts_only_no_replay_after_interruption(d):
    delayed(d, 30)
    assert d.post("resume").status_code == 409
    d.page.add("材质")
    before = d.wait("wait_seconds")
    assert ok(d.post("takeover"))["wait_seconds"] == 0
    d.page.add("人工处理时的新问题")
    d.wait("received", 2)
    assert d.post("resume", before).status_code == 409
    d.page.busy = True
    d.wait("busy", True)
    assert d.post("resume").status_code == 409
    d.page.busy = False
    d.wait("busy", False)
    state = ok(d.post("resume"))
    assert state["status"] == "watching" and not state["draft"]
    d.page.add("什么材质")
    draft = d.wait("draft")
    assert draft["draft"] == "纯棉材质。" and draft["wait_seconds"] == 0 and not d.page.attempts
    assert ok(d.post("send", draft))["sent"] == 1


def test_delay_must_be_explicit_integer_and_watch_only(d):
    d.save()
    d.personal("messages")
    for value in (-1, 31, False, "10", 0.5):
        assert d.post("watch", delay_seconds=value).status_code == 422
    state = ok(d.post("watch"))
    assert state["delay_seconds"] == 0
    assert d.post("auto", delay_seconds=5).status_code == 422


def test_baseline_and_draft_never_replayed_when_enabling_auto(d):
    d.page.add("历史咨询")
    state = d.start()
    assert state["messages"] == [] and not state["draft"]
    d.page.add("什么材质")
    draft = d.wait("draft")
    assert draft["draft"] == "纯棉材质。" and draft["unread"] == 3 and not d.page.sent
    assert d.post("send", state).status_code == 409
    assert ok(d.post("auto"))["status"] == "auto"
    d.page.add("还能")
    d.page.add("便宜吗")
    until(lambda: d.state()["messages"][-1]["role"] == "seller")
    assert len(d.page.sent) == 1 and "96.00" in d.page.sent[0]
    assert d.wait("messages")["messages"][0]["text"] == "什么材质"
    assert ok(d.post("takeover", state))["status"] == "human"
    d.page.add("再次咨询")
    until(lambda: d.state()["messages"][-1]["text"] == "再次咨询")
    assert ok(d.post("auto"))["status"] == "auto"
    assert ok(d.post("stop", state))["status"] == "idle"
    assert len(d.page.sent) == 1 and not d.state()["messages"]
    until(lambda: d.page.released == 1)


def test_refocusing_same_tab_preserves_watch_but_profile_change_stops_it(d):
    state = d.start(auto=True)
    d.personal("messages")
    assert d.state()["token"] == state["token"]
    d.page.profile = "profile:" + "cd" * 32
    d.page.add("材质")
    d.wait("status", "idle")
    until(lambda: d.page.released == 1)
    assert not d.page.sent


@pytest.mark.parametrize("missing", ["thread", "events"])
def test_unusable_page_releases_reader_on_failed_start(d, missing):
    d.save()
    d.personal("messages")
    if missing == "thread":
        d.page.thread = ""
    else:
        d.page.events.clear()
    assert d.post("watch").status_code == 409
    assert d.page.released == 1 and not d.state()["token"]


def test_single_send_advances_only_on_echo_and_keeps_new_buyer_event(d):
    d.start()
    d.page.add("可以便宜吗")
    draft = d.wait("draft")
    assert "96.00" in draft["draft"]

    def new_question(text):
        receipt = d.page.add(text, "seller")
        d.page.add("还能便宜吗")
        return receipt

    d.page.receipt = new_question
    assert ok(d.post("send", draft))["status"] == "watching"
    assert d.post("send", draft).status_code == 409
    state = d.wait("draft")
    assert "91.00" in state["draft"]
    assert [m["role"] for m in state["messages"]] == ["buyer", "seller", "buyer"]
    assert len(d.page.sent) == 1


@pytest.mark.parametrize("failure", ["unknown", "wrong", "exception"])
def test_ambiguous_receipt_never_retries_or_allows_auto_resume(d, failure):
    def bad_receipt(text):
        if failure == "exception":
            raise RuntimeError("uncertain")
        return d.page.add("另一次发言", "seller") if failure == "wrong" else "not-in-chat"

    d.start(auto=True)
    d.page.receipt = bad_receipt
    d.page.add("材质")
    result = d.wait("status", "lost")
    assert "不明" in result["hint"] and not result["can_auto"]
    assert d.post("auto").status_code == 409
    restarted = ok(d.post("watch"))
    assert restarted["token"] != result["token"] and not restarted["draft"]
    assert d.post("stop", result).status_code == 409
    assert d.page.attempts == 1


@pytest.mark.parametrize("change", ["typing", "seller", "other", "risk", "thread", "rule", "missing"])
def test_owner_activity_risk_and_context_changes_interrupt_auto(d, change):
    d.page.add("旧消息")
    d.start(auto=True)
    if change == "typing":
        d.page.busy = True
    elif change == "thread":
        d.page.thread = "another"
    elif change == "rule":
        d.save(revision=1)
    elif change == "missing":
        d.page.events.clear()
    elif change == "risk":
        d.page.add("付款之后能退款吗")
    else:
        d.page.add("其他发言", change)
    state = d.wait("status", "lost" if change in ("thread", "rule", "missing") else "human")
    assert not state["draft"] and not d.page.sent


def test_external_adapter_only_allows_drafts(d, monkeypatch):
    monkeypatch.setenv(duty._env(d.account, False), secrets.token_urlsafe(32))
    d.save(enabled=True)
    d.personal("messages")
    assert not ok(d.post("watch"))["can_auto"]
    d.page.add("材质")
    assert "外部" in d.wait("draft")["hint"]
    for action in ("send", "auto"):
        assert d.post(action).status_code == 409
    assert not d.page.sent


def test_takeover_invalidates_inflight_model_decision(d, monkeypatch):
    started, release = threading.Event(), threading.Event()
    decide = live_reply.decide

    def slow(*args):
        started.set()
        assert release.wait(5)
        return decide(*args)

    monkeypatch.setattr(live_reply, "decide", slow)
    state = d.start(auto=True)
    d.page.add("材质")
    try:
        assert started.wait(4)
        assert ok(d.post("takeover", state))["status"] == "human"
    finally:
        release.set()
    d.page.add("人工处理期间")
    until(lambda: d.state()["messages"][-1]["text"] == "人工处理期间")
    assert not d.page.sent and not d.state()["draft"]


def test_new_buyer_message_replaces_stale_decision_before_sending(d, monkeypatch):
    decide = live_reply.decide
    questions = []

    def new_message(product, policy, text, *args):
        questions.append(text)
        if len(questions) == 1:
            d.page.add("需要退款")
        return decide(product, policy, text, *args)

    monkeypatch.setattr(live_reply, "decide", new_message)
    d.start(auto=True)
    d.page.add("材质")
    d.wait("status", "human")
    assert questions == ["材质", "材质\n需要退款"] and not d.page.attempts


@pytest.mark.parametrize("limit", ["LIFETIME", "DRAFT_SECONDS", "MAX_EVENTS", "MAX_SENDS"])
def test_watch_and_proposal_limits(d, monkeypatch, limit):
    monkeypatch.setattr(live, limit, .12 if limit in ("LIFETIME", "DRAFT_SECONDS") else 1)
    d.start(auto=limit == "MAX_SENDS")
    d.page.add("材质")
    state = d.wait("status", "human" if limit == "DRAFT_SECONDS" else "lost")
    assert not state["draft"]
    assert d.post("send").status_code == 409
    assert len(d.page.sent) == int(limit == "MAX_SENDS")


def test_private_details_split_across_bubbles_are_not_used_as_context(d):
    d.start(auto=True)
    d.page.add("1390")
    d.page.add("0000000")
    state = d.wait("status", "human")
    assert all("隐藏" in turn["text"] for turn in state["messages"])
    assert not d.page.attempts


@pytest.mark.parametrize("change", ["takeover", "rule", "pause", "disconnect"])
def test_send_rechecks_authority_immediately_before_click(d, change):
    ready, go = threading.Event(), threading.Event()

    async def delayed():
        ready.set()
        while not go.is_set():
            await asyncio.sleep(.01)

    d.page.hook = delayed
    d.start()
    d.page.add("材质")
    draft = d.wait("draft")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(d.post, "send", draft)
        try:
            assert ready.wait(4)
            if change == "pause":
                ok(d.c.post("/api/assist/pause", json={"paused": True}))
            elif change == "disconnect":
                d.personal("disconnect")
            elif change == "rule":
                d.save(revision=1)
            else:
                ok(d.post("takeover", draft))
        finally:
            go.set()
        assert future.result(timeout=5).status_code in (200, 409)
    assert d.state()["status"] in ("idle", "lost")
    assert not d.page.sent


def test_private_messages_never_enter_database_backup_or_log(d, tmp_path, caplog):
    d.start(auto=True)
    secret = "测试保密内容 test@example.org"
    d.page.add(secret)
    state = d.wait("status", "human")
    assert "隐藏" in state["messages"][-1]["text"]
    output = [str(state), caplog.text] + [d.c.get(path).text for path in
        ("/api/state", "/api/backup", "/api/audit", "/api/assist/vault")]
    for name in ("assist.db", "fish.sqlite3"):
        with closing(sqlite3.connect(tmp_path / name)) as conn:
            output.extend(conn.iterdump())
    assert all(value not in "\n".join(output) for value in (secret, NAME, THREAD))
    assert not d.page.sent
