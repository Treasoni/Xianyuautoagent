"""Synthetic conversations, controlled time and no external browser or accounts."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from fish import live, live_page, personal
from test_live import Browser, THREAD, d, ok, until


@pytest.fixture
def clock(monkeypatch):
    fake = SimpleNamespace(now=1000)
    fake.monotonic = fake.time = lambda: fake.now
    monkeypatch.setattr(live, "time", fake)
    return fake


def start(d, **options):
    d.save()
    d.personal("messages")
    return ok(d.post("watch", continuous=True, **options))


def test_continuous_requires_opt_in_and_is_immutable_per_watch(d):
    idle = d.state()
    assert idle["continuous"] is False
    assert not any(idle[k] for k in ("uptime_seconds", "heartbeat_seconds", "retry_seconds", "cooldown_seconds"))
    d.save()
    d.personal("messages")
    for value in (1, "true", None):
        assert d.post("watch", continuous=value).status_code == 422
    assert d.post("watch", candidate="a" * 32).status_code == 422
    state = ok(d.post("watch", continuous=True))
    assert state["continuous"] and not state["remaining_seconds"] and state["status"] == "watching"
    assert d.post("auto", continuous=False).status_code == 422
    assert d.post("discover", continuous=True).status_code == 422
    assert ok(d.post("stop"))["continuous"] is False
    assert ok(d.post("watch"))["remaining_seconds"] > 0


def test_simulated_week_with_bounded_state_and_replayed_dom_node(clock, monkeypatch):
    class Page(Browser):
        async def snapshot(self):
            return dict(thread=self.thread, events=self.events[-4:], busy=False, unread=0)

        def add(self, text, role="buyer"):
            key = str(len(self.events) + 1)
            self.events.append(dict(id=key, role=role, text=text))
            return key

    async def verify(command):
        assert command == "verify"

    async def exercise():
        page = Page()
        product = dict(id="demo", version=1, name="面料", variant="标准", delivery="parcel",
                       price=9900, floor=9000, stock=20, shipping=0)
        rule = dict(enabled=False, shared=[], policy='{"keywords":[{"word":"材质","reply":"纯棉。"}]}')
        settings = SimpleNamespace(continuous=True, delay_seconds=0, qty=1, slot=1)
        owner = SimpleNamespace(status="connected", page=lambda _: page, request=verify,
                                owner_until=clock.now + 12 * 3600, recovering=False)
        watch = live.Watch(owner, settings, page, product, rule)
        owner.watches = {1: watch}
        monkeypatch.setattr(live, "_settings", lambda *_: (product, rule))
        monkeypatch.setattr(live.personal_browser, "debug_enabled", lambda: False)
        watch.merge(await page.snapshot(), baseline=True)
        watch.peer_key = watch.thread
        await watch.step("auto", admin_active=lambda: True)
        week = 7 * 24 * 3600
        # Compressed timeline. Skip quiet ticks, with a question every 15 minutes.
        for seconds in range(0, week, 30):
            clock.now += 30
            if seconds % 900 == 0:
                page.add("什么材质")
            await watch.step()
            assert watch.status == "auto", watch.hint
        view = watch.view()
        assert view["uptime_seconds"] == week and view["heartbeat_seconds"] == 0
        assert view["status"] == "auto" and view["received"] == view["sent"] == page.attempts == 672
        assert len(watch.seen) <= live.MAX_EVENTS and len(watch.send_times) <= live.MAX_SENDS
        assert len(watch.messages) == len(watch.records) == 30 and len(watch.turns) == 8
        assert "2" not in watch.seen
        page.events.append(page.events[1])
        await watch.step()
        assert watch.status == "lost" and not watch.messages and page.attempts == 672
        await watch.cleanup

    asyncio.run(exercise())


def test_rate_limit_keeps_listening_and_rolls_one_slot_at_a_time(d, clock, monkeypatch):
    monkeypatch.setattr(live, "MAX_SENDS", 2)
    monkeypatch.setattr(live, "SEND_WINDOW", 60)
    start(d)
    ok(d.post("auto"))
    for n in (1, 2):
        clock.now += 10
        d.page.add("材质")
        d.wait("sent", n)
    state = d.state()
    assert state["status"] == "human" and not state["can_auto"]
    assert state["cooldown_seconds"] == state["slots"][0]["cooldown_seconds"] == 50
    assert d.post("auto").status_code == d.post("send").status_code == 409
    d.page.add("什么材质")
    d.wait("received", 3)
    clock.now += 50
    assert d.state()["can_auto"]
    ok(d.post("auto"))
    d.page.add("材质")
    state = d.wait("sent", 3)
    assert state["status"] == "human" and state["cooldown_seconds"] == 10
    assert d.page.attempts == 3 and state["received"] == 4


def interruptible(d):
    d.page.interrupted = False
    snapshot = d.page.snapshot

    async def read():
        if d.page.interrupted:
            raise live_page.TransientPageError("test-only-interruption")
        return await snapshot()

    d.page.snapshot = read


@pytest.mark.parametrize("failure", ["offline", "sleep"])
def test_interruption_cancels_delayed_reply_and_recovers_only_drafts(d, clock, failure):
    interruptible(d)
    start(d, delay_seconds=12)
    ok(d.post("auto"))
    d.page.add("材质")
    draft = d.wait("draft")
    if failure == "offline":
        d.page.interrupted = True
    else:
        clock.now += 65
    state = d.wait("retry_seconds")
    assert not state["can_auto"] and not state["wait_seconds"] and not state["draft"]
    assert state["status"] == "watching" and state["slots"][0]["retry_seconds"] == 2
    assert d.post("auto").status_code == 409
    assert d.post("send", draft).status_code == 409
    d.page.add("还是想问材质")
    d.page.interrupted = False
    clock.now += 2
    state = d.wait("draft")
    assert state["status"] == "watching" and state["received"] == 2 and not state["retry_seconds"]
    assert not d.page.attempts and any(r["event"] == "恢复读取" for r in state["records"])


def test_owner_intervention_survives_read_recovery(d, clock):
    interruptible(d)
    start(d)
    ok(d.post("auto"))
    d.page.interrupted = True
    d.wait("retry_seconds")
    ok(d.post("takeover_all"))
    assert d.post("resume").status_code == 409
    d.page.interrupted = False
    d.page.add("什么材质")
    clock.now += 2
    state = d.wait("received", 1)
    assert state["status"] == "human" and not state["draft"] and not d.page.attempts


def test_recovering_profile_keeps_owner_control_and_pauses_reader(d, monkeypatch):
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", 60)
    start(d)
    ok(d.post("auto"))
    window = d.c.app.state.personal.windows[d.account]
    # Simulate the state entered by the passive identity check. Keep the
    # manager asleep while the reader is polled independently.
    window.recovering = True
    ok(d.post("takeover_all"))
    assert not d.state()["can_auto"]
    assert d.post("resume").status_code == d.post("auto").status_code == 409
    d.page.add("材质")
    d.c.portal.call(window.watches[1].step)
    assert d.state()["received"] == 0
    window.recovering = False
    state = d.wait("received", 1)
    assert state["status"] == "human" and not d.page.attempts


def test_limited_mode_cannot_inherit_permission_from_reclaimed_login(d, clock):
    d.save()
    d.personal("messages")
    window = d.c.app.state.personal.windows[d.account]
    window.owner_until = clock.now + 20
    ok(d.post("watch"))
    ok(d.post("auto"))
    window.owner_until += 3600
    clock.now += 21
    d.page.add("材质")
    state = d.wait("status", "lost")
    assert "工作台登录已过期" in state["hint"] and not d.page.attempts


def expire(window):
    window.owner_until = window.state.sessions[window.owner] = time.monotonic() - 1


@pytest.mark.parametrize("action", ["auto", "send", "resume"])
@pytest.mark.parametrize("during", ["verify", "read"])
def test_no_explicit_command_authority_after_admin_timeout(d, monkeypatch, action, during):
    start(d)
    if action == "send":
        d.page.add("材质")
        d.wait("draft")
    elif action == "resume":
        ok(d.post("takeover"))
    window = d.c.app.state.personal.windows[d.account]
    watch = window.watches[1]
    before = watch.status
    request, snapshot = window.request, watch.reader.snapshot
    verified = False

    async def verify(command):
        nonlocal verified
        result = await request(command)
        verified = True
        if during == "verify":
            expire(window)
        return result

    async def read():
        result = await snapshot()
        if during == "read" and verified:
            expire(window)
        return result

    monkeypatch.setattr(window, "request", verify)
    monkeypatch.setattr(watch.reader, "snapshot", read)
    assert d.post(action).status_code == 401
    assert watch.status == before and not d.page.attempts


def test_expiry_during_manual_send_prevents_click(d):
    start(d)
    d.page.add("材质")
    draft = d.wait("draft")
    window = d.c.app.state.personal.windows[d.account]

    async def before_click():
        expire(window)

    d.page.hook = before_click
    assert d.post("send", draft).status_code == 401
    assert d.page.attempts == 1 and not d.page.sent


def test_explicitly_authorized_background_auto_survives_natural_expiry(d):
    start(d)
    ok(d.post("auto"))
    window = d.c.app.state.personal.windows[d.account]
    expire(window)
    assert d.c.get(d.url).status_code == 401
    d.page.add("材质")
    until(lambda: window.watches[1].sent == 1)
    assert d.page.sent == ["纯棉材质。"]


@pytest.mark.parametrize("failure", ["timeout", "wrong-thread", "missing-anchor"])
def test_no_rebind_on_uncertainty_or_exhausted_retries(d, clock, failure):
    interruptible(d)
    start(d)
    ok(d.post("auto"))
    d.page.interrupted = True
    d.wait("retry_seconds", 2)
    if failure == "timeout":
        for delay in live.READ_RETRIES:
            d.wait("retry_seconds", delay)
            clock.now += delay
    else:
        d.page.interrupted = False
        if failure == "wrong-thread":
            d.page.thread = "different"
        else:
            d.page.events.clear()
        d.page.add("材质")
        clock.now += 2
    state = d.wait("status", "lost")
    assert not state["messages"] and not state["retry_seconds"] and not d.page.attempts
    assert "test-only-interruption" not in str(state)


def test_no_retry_after_click_even_if_only_receipt_read_timed_out(d):
    snapshot = d.page.snapshot

    async def read():
        if d.page.attempts:
            raise TimeoutError
        return await snapshot()

    d.page.snapshot = read
    start(d)
    ok(d.post("auto"))
    d.page.add("材质")
    state = d.wait("status", "lost")
    assert state["hint"] == live.UNKNOWN and not state["retry_seconds"] and d.page.attempts == 1
    assert not any(r["event"] == "读取中断" for r in state["records"])


@pytest.mark.parametrize("mode", ["fresh", "expired", "wrong", "seller", "busy", "takeover", "risk"])
def test_discovered_inquiry_is_one_shot_draft_only(d, clock, monkeypatch, mode):
    class PickedReader(live_page.Reader):
        def __init__(self, page, nickname, *, picked_key=""):
            super().__init__(page, nickname)
            self.peer_key = THREAD

    monkeypatch.setattr(live_page, "Reader", PickedReader)
    d.save()
    d.personal("messages")
    window = d.c.app.state.personal.windows[d.account]
    d.page.add("历史消息")
    d.page.add("能退款吗" if mode == "risk" else "什么材质", "seller" if mode == "seller" else "buyer")
    d.page.busy = mode == "busy"
    window.picked[1] = ("another" if mode == "wrong" else THREAD, clock.now + (0 if mode == "expired" else 120))
    if mode == "takeover":
        ok(d.post("takeover_all"))
    if mode == "wrong":
        assert d.post("watch").status_code == 409
        assert not d.page.attempts
        return
    state = ok(d.post("watch"))
    assert not window.picked and "历史消息" not in str(state)
    if mode == "fresh":
        state = d.wait("draft")
        assert state["received"] == 1 and state["draft"] == "纯棉材质。"
        assert ok(d.post("auto"))["draft"] == ""
    elif mode == "risk":
        d.wait("status", "human")
    else:
        assert not state["draft"] and not state["received"]
    ok(d.post("stop"))
    assert not ok(d.post("watch"))["messages"] and not d.page.attempts
