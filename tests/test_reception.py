"""Personal reception with a synthetic official inbox. No cookies or internet access."""
import secrets

import pytest

from fish import live_experts, live_page, personal, reception
from test_live import ok, until
from test_live_slots import create, Login


class Inbox:
    def __init__(self, account):
        self.a = account
        self.events = {}
        self.clicks = []
        self.protected = set()
        self.entries = []
        self.link(account.product)
        self.a.post("open").raise_for_status()

    def link(self, product, *, variant="auto", clarify=True, item="1111"):
        row = ok(self.a.client.post("/api/readonly/mapping", json=dict(
            account_id=self.a.key, account_version=1, provider_item=item, mapping_version=0, **product)))
        self.entries.append(dict(**product, mode=variant, clarify=clarify))
        return row

    def sibling(self, variant, mode="auto"):
        a = self.a
        row = ok(a.client.post("/api/assist/products", json=dict(
            account_id=a.key, name="演练商品", variant=variant, price=9900, floor=9000,
            stock=10, shipping=600, delivery="parcel")))
        item = dict(product_id=row["id"], version=row["version"])
        ok(a.client.post("/api/duty/rules", json=dict(account_id=a.key, account_version=1,
            sku="demo2", revision=0, enabled=False, auto_delivery=False, **item,
            policy=dict(steps=[300, 500, 200], keywords=[dict(word="材质", reply="棉布。")]))))
        self.link(item, variant=mode)
        return row

    def set(self, delay=0, **kwargs):
        revision = self.a.state()["reception"]["revision"]
        return self.a.post("reception", reception=dict(
            revision=revision, delay_seconds=delay, entries=self.entries) | kwargs)

    def start(self, delay=0):
        assert ok(self.set(delay))["reception"]["enabled"]
        until(lambda: "已跳过" in self.a.state()["reception"]["hint"])

    def push(self, key, *texts, item="1111", recent=True):
        self.events[key] = (list(texts), item, recent)

    def scan(self):
        return [dict(peer_key=k, position=i, unread=len(v[0]), recent=v[2])
                for i, (k, v) in enumerate(self.events.items(), 1)]


@pytest.fixture
def inbox(create, monkeypatch):
    original = Login.messages
    async def messages(window, slot=1, *, background=False):
        return await original(window, slot)

    monkeypatch.setattr(Login, "messages", messages)
    monkeypatch.setattr(personal, "CONNECTED_SECONDS", .045)
    d = Inbox(create())

    async def scan(page, nickname):
        return d.scan()

    async def wait(page, nickname):
        assert page

    async def rotate(page, nickname):
        return page not in d.protected and not page.busy

    async def open_chat(page, nickname, key, *, automatic, allowed, expected_unread):
        assert automatic and allowed() and page not in d.protected
        texts, page.item, recent = d.events.pop(key)
        assert recent and len(texts) == expected_unread
        d.clicks.append(key)
        page.peer = key
        page.events.clear()
        for text in texts:
            page.add(text)
        page.thread = secrets.token_hex(16)

    class Reader:
        def __init__(self, page, nickname, *, picked_key, picked_count):
            self.page = page
            self.peer_key = page.peer
            self.send = page.send
            assert picked_key == self.peer_key
            self.offset = len(page.events) - picked_count

        async def snapshot(self):
            frame = await self.page.snapshot()
            return dict(frame, events=frame["events"][self.offset:], item_id=self.page.item)

        async def close(self):
            pass

    for name, func in dict(discover=scan, wait_inbox=wait, can_rotate=rotate,
                           open_unread=open_chat, Reader=Reader).items():
        monkeypatch.setattr(live_page, name, func)
    yield d


def test_automatic_first_reply_is_scoped_and_same_buyer_can_continue(inbox):
    d, a = inbox, inbox.a
    d.push("prior", "旧问题")
    d.start()
    assert not d.clicks
    d.push("prior", "旧问题", "材质")
    until(lambda: a.state()["sent"] == 1)
    tab = a.window.pages[1]
    assert d.clicks == ["prior"] and tab.sent == ["纯棉材质。"]
    assert "旧问题" not in str(a.state())
    tab.add("再说一遍")
    until(lambda: a.state()["sent"] == 2)
    assert tab.sent[-1] == tab.sent[0]
    s = ok(a.post("takeover_all"))
    assert not s["reception"]["enabled"] and s["status"] == "human"
    assert a.post("auto").status_code == 409
    assert a.post("resume").status_code == 409


def test_two_specs_only_clarify_once_and_count_price_rounds(inbox):
    d, a = inbox, inbox.a
    other = d.sibling("蓝色 / 大号")
    d.start()
    d.push("one", "蓝色还有吗", "两件能便宜吗")
    until(lambda: a.state()["sent"] == 1)
    tab = a.window.pages[1]
    assert tab.sent == [live_experts.CLARIFY]
    tab.add("大号")
    until(lambda: a.state()["sent"] == 2)
    assert a.state()["product_id"] == other["id"] and a.state()["qty"] == 2
    assert "198.00" in tab.sent[-1] and live_experts.STOCK_NOTE in tab.sent[-1]
    for i, expected in enumerate(("188.00", "186.00", "186.00"), 3):
        tab.add("再便宜点")
        until(lambda: a.state()["sent"] == i)
        assert expected in tab.sent[-1]
    tab.add("请帮我退款")
    until(lambda: a.state()["status"] == "human")
    assert tab.attempts == 5


def test_ambiguity_does_not_loop(inbox):
    d, a = inbox, inbox.a
    d.sibling("蓝色")
    d.start()
    d.push("one", "材质如何")
    until(lambda: a.state()["sent"] == 1)
    a.window.pages[1].add("你猜")
    until(lambda: a.state()["status"] == "human")
    assert a.window.pages[1].attempts == 1


def test_manual_sibling_disables_clarification(inbox):
    d, a = inbox, inbox.a
    d.sibling("另一款", "manual")
    d.start()
    d.push("one", "材质如何")
    until(lambda: a.state()["status"] == "human")
    assert a.window.pages[1].attempts == 0


def test_draft_is_confirmable_but_cannot_be_promoted_to_auto(inbox):
    d, a = inbox, inbox.a
    d.entries[0]["mode"] = "draft"
    d.start()
    d.push("one", "材质")
    until(lambda: a.state()["can_send"])
    assert a.state()["managed"] and not a.state()["can_auto"]
    assert a.post("auto").status_code == 409
    assert not a.window.pages[1].attempts
    assert ok(a.post("send"))["sent"] == 1


def test_review_unknown_items_stale_dates_and_duplicate_candidates(inbox):
    d, a = inbox, inbox.a
    d.start()
    d.push("old", "材质", recent=False)
    d.push("other-product", "材质", item="777")
    until(lambda: a.state()["reception"]["review"] == 2)
    assert d.clicks == ["other-product"]
    d.push("other-product", "材质")
    d.push("new", "材质")
    until(lambda: len(d.clicks) == 2 and a.state()["sent"] == 1)
    assert d.clicks[-1] == "new"
    assert "other-product" not in str(a.state())


def test_pending_delay_cannot_survive_configuration_change(inbox):
    d, a = inbox, inbox.a
    d.start(delay=12)
    d.push("one", "材质")
    until(lambda: a.state()["draft"])
    row = ok(a.client.get("/api/readonly/" + a.key + "/mappings"))[0]
    ok(a.client.post("/api/readonly/mapping/remove",json=dict(
        **a.product,account_id=a.key,account_version=1,mapping_version=row["mapping_version"])))
    until(lambda: not a.state()["reception"]["enabled"])
    assert not a.window.pages[1].attempts
    assert a.state()["status"] in ("lost", "human")


def test_three_busy_slots_queue_fourth_and_only_rotate_untouched(inbox, monkeypatch):
    d, a = inbox, inbox.a
    d.start()
    for slot in (1, 2, 3):
        d.push("buyer"+str(slot), "材质")
        until(lambda: a.state(slot)["sent"] == 1)
    ok(a.post("takeover", 1))
    d.protected.add(a.window.pages[2])
    d.push("buyer4", "材质")
    until(lambda: a.state()["reception"]["waiting"] == 1)
    assert len(d.clicks) == 3
    monkeypatch.setattr(reception, "IDLE_SECONDS", 0)
    until(lambda: len(d.clicks) == 4 and len(a.window.pages[3].sent) == 2)
    assert a.state(1)["status"] == "human" and len(a.window.pages[2].sent) == 1


def test_config_requires_owner_and_current_mappings(inbox):
    d, a = inbox, inbox.a
    assert d.set(entries=[]).status_code == 422
    assert d.set(entries=d.entries*2).status_code == 409
    assert d.set(entries=[d.entries[0] | {"product_id": "b"*32}]).status_code == 409
    assert d.set(revision=42).status_code == 409
    assert d.set(delay=31).status_code == 422
    d.start()
    assert a.post("undiscover").status_code == 409
    assert d.set(revision=0).status_code == 409
    off = ok(a.post("unreception",reception=dict(revision=1,delay_seconds=0,entries=[])))
    assert not off["reception"]["enabled"]
    assert off["discovery"]["enabled"]


def test_unknown_echo_quarantines_one_chat(inbox):
    d, a = inbox, inbox.a
    d.start()
    tab = a.window.pages[1]
    tab.receipt = lambda text: None
    d.push("first", "材质")
    until(lambda: a.state()["status"] == "lost")
    assert a.state()["reception"]["review"] == 1
    d.push("next", "材质")
    until(lambda: a.state(2)["sent"] == 1)
    assert tab.attempts == 1 and d.clicks == ["first", "next"]


def test_takeover_cancels_a_late_start_even_before_first_grant(inbox):
    ok(inbox.a.post("takeover_all"))
    assert inbox.set(revision=0).status_code == 409
    assert not inbox.a.state()["reception"]["enabled"]


def test_stop_from_a_stale_tab_still_preempts_delayed_send(inbox):
    inbox.start(delay=8)
    inbox.push("one", "材质")
    until(lambda: inbox.a.state()["draft"])
    off = ok(inbox.a.post("unreception", reception=dict(revision=0, entries=[])))
    assert not off["reception"]["enabled"] and off["status"] == "human"
    assert not off["draft"] and not inbox.a.window.pages[1].attempts


def test_partial_variant_does_not_bypass_manual_sibling():
    items = [dict(id="a", variant="红色"), dict(id="b", variant="红色 / 大号")]
    assert live_experts.match(items, "红色多少钱") == ""
    assert live_experts.match(items, "红色大号多少钱") == "b"


def test_unknown_variant_will_not_inherit_a_previous_quote():
    items = [dict(id="a", variant="基础版"), dict(id="b", variant="专业版")]
    assert live_experts.match(items, "再便宜点", "a") == "a"
    with pytest.raises(ValueError):
        live_experts.match(items, "旗舰版多少钱", "a")


def test_combine_product_price_and_delivery_without_double_bargain(inbox):
    inbox.start()
    inbox.push("one", "什么材质", "两件多少钱", "怎么发货")
    until(lambda: inbox.a.state()["sent"] == 1)
    reply, = inbox.a.window.pages[1].sent
    assert "198.00" in reply and "纯棉材质" in reply and "快递" in reply


def test_late_buyer_replies_do_not_trigger_an_old_delayed_message(inbox):
    inbox.start(delay=2)
    inbox.push("one", "材质")
    until(lambda: inbox.a.state()["draft"])
    inbox.a.window.pages[1].add("退款")
    until(lambda: inbox.a.state()["status"] == "human")
    assert not inbox.a.state()["draft"] and not inbox.a.window.pages[1].attempts


@pytest.mark.parametrize("text", ["-3件", "一件还是两件", "0件", "101个", "2.5件", "两箱"])
def test_ambiguous_quantity_never_guessed(text):
    with pytest.raises(ValueError):
        live_experts.quantity(text, 1)
