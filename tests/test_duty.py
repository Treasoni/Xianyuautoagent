"""End-to-end contracts for trusted local adapters, independently of the simulator."""
from concurrent.futures import ThreadPoolExecutor
import secrets
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from fish import duty, duty_match


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def desk(client, monkeypatch):
    class Desk:
        def __init__(self):
            self.owner = client
            self.account = ok(client.post("/api/assist/accounts", json=dict(name="书店",channel="local")))
            self.id = self.account["id"]
            self.item = ok(client.post("/api/assist/products", json=dict(
                account_id=self.id, name="课程", variant="普通版", price=9900, floor=9000,
                shipping=0, stock=3, delivery="card")))
            self.base = dict(account_id=self.id, account_version=1, product_id=self.item["id"], version=1)
            self.policy = dict(steps=[300,500,800], welcome="您好，请问需要什么帮助？",
                               keywords=[dict(word="材质",reply="使用棉布。")])
            self.rule = dict(**self.base, revision=0, sku="book", enabled=True, auto_delivery=True,
                             policy=self.policy, codes=["DEMO-001","DEMO-002","DEMO-003"])
            self.path = f"/api/bridge/{self.id}/"
            self.tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
            self.local = TestClient(client.app, client=("127.0.0.1", 51230),
                                    headers={"X-Requested-With": "fish"})
            for role, token in enumerate(self.tokens):
                monkeypatch.setenv(duty._env(self.id, role), token)

        def overview(self):
            return ok(self.owner.get("/api/duty/"+self.id))

        def save(self, **kwargs):
            return self.owner.post("/api/duty/rules", json=self.rule | kwargs)

        def post(self, path, payload=None, *, pay=False, headers=None):
            auth = {"Authorization": "Bearer " + self.tokens[int(pay)]}
            return self.local.post(self.path+path, json=payload or {}, headers=auth | (headers or {}))

        def start(self, **kwargs):
            ok(self.save(**kwargs))
            catalog = ok(self.post("catalog"))
            assert len(catalog)==1
            self.event = dict(**catalog[0], thread="chat-1", qty=1)
            return self.event

        def message(self, text="能优惠吗", event_id="m1", **overrides):
            data = dict(**self.event, event_id=event_id, text=text, sent_at=int(time.time()))
            return self.post("messages", data | overrides)

        def ack(self, result, success=True, *, pay=False):
            return self.post("delivery-ack" if pay else "reply-ack",
                             dict(id=result["id"],ok=success), pay=pay)

        def paid(self, **overrides):
            now = int(time.time())
            data = dict(**self.event, order_ref="provider-order-unique", checked_at=now, paid_at=now,
                        paid=9900, shipping=0, status="awaiting_dispatch",
                        single_sku=True, refund="none", refunded=0)
            return self.post("orders",data | overrides,pay=True)

    return Desk()


def test_bridge_is_disabled_by_default_and_scoped(desk,monkeypatch):
    d=desk
    assert d.overview()["delivery_ready"]
    assert d.owner.post(d.path+"catalog").status_code == 401
    assert d.owner.post(d.path+"catalog",headers={"Authorization":"Bearer "+d.tokens[0]}).status_code == 401
    assert d.post("catalog",headers={"Origin":"https://example.org"}).status_code == 401
    assert d.post("catalog",headers={"X-Forwarded-For":"127.0.0.1"}).status_code == 401
    assert d.post("messages",pay=True).status_code == d.post("orders").status_code == 401
    assert d.post("delivery-ack").status_code == d.post("reply-ack",pay=True).status_code == 401
    assert d.local.get("/api/duty/"+d.id).status_code == 401
    assert d.local.get("/api/state",headers={"Authorization":"Bearer "+d.tokens[0]}).status_code == 401
    assert ok(d.post("catalog")) == []
    monkeypatch.setenv(duty._env(d.id, True), d.tokens[0])
    assert not d.overview()["ready"] and not d.overview()["delivery_ready"]
    assert d.save().status_code == 409
    assert d.post("catalog").status_code == 401
    assert d.overview()["rules"]==[]
    ok(d.save(enabled=False,auto_delivery=False,sku=""))
    assert d.save().status_code == 409


def test_trial_never_produces_actions_or_spends_stock(desk):
    d=desk
    d.start()
    before=d.overview()
    trial=ok(d.owner.post("/api/duty/preview",json=dict(**d.base,qty=1,policy=d.policy,
                                                         messages=["能优惠吗","再便宜点"])))
    assert trial["total"]==9100 and trial["history"]["rounds"]==2
    assert before==d.overview()
    assert "DEMO-" not in str(before)
    assert d.tokens[0] not in str(before)
    assert d.tokens[1] not in str(before)
    assert d.message(sent_at=1).status_code==409
    assert d.message(sku="other").status_code==409
    assert d.message(binding="0"*32).status_code==409
    assert d.message(prior=trial["history"]).status_code==422


def test_conversation_commits_only_on_receipt_and_pays_quote(desk):
    d=desk
    d.start()
    first=ok(d.message())
    assert first["total"]==9600 and first["action"]=="reply"
    assert d.overview()["sessions"][0]["pending"]
    assert ok(d.message()) == dict(id=first["id"],action="duplicate",status="pending")
    assert d.message(event_id="m2").status_code==409
    ok(d.ack(first))
    ok(d.ack(first))
    assert d.ack(first,False).status_code==409
    second=ok(d.message(event_id="m2"))
    assert second["total"]==9100
    ok(d.ack(second))
    assert ok(d.message(event_id="m3",thread="chat-2"))["total"]==9600
    sent=ok(d.paid(paid=9100))
    assert sent["contents"]==["DEMO-001"]
    assert ok(d.paid(paid=9100))["action"]=="duplicate"
    assert d.overview()["deliveries"][0]["status"]=="pending"
    ok(d.ack(sent,pay=True))
    assert d.overview()["deliveries"][0]["status"]=="sent"
    assert d.overview()["rules"][0]["available"]==2
    assert "DEMO-" not in str(d.overview())
    assert ok(d.paid(paid=9100))["action"]=="duplicate"


def test_model_choice_revalidated_and_restricted(desk,monkeypatch):
    d=desk
    d.start(policy=d.policy|dict(model="local:latest"))
    calls=[]
    def choose(model,text,words):
        calls.append((model,text,words))
        return 0
    monkeypatch.setattr(duty_match,"select_keyword",choose)
    assert ok(d.message("我已经付款了"))["action"]=="handoff"
    assert ok(d.message("便宜吗",thread="two"))["total"]==9600
    assert not calls
    reply=ok(d.message("用什么做的",thread="three"))
    assert reply["reply"]=="使用棉布。"
    assert calls==[("local:latest","用什么做的",["材质"])]
    def interrupt(*_):
        ok(d.post("takeover",dict(thread="four")))
        return 0
    monkeypatch.setattr(duty_match,"select_keyword",interrupt)
    assert d.message("用什么做的",thread="four").status_code==409
    assert ok(d.message("用什么做的",thread="four"))["action"]=="handoff"


def test_operator_handoff_and_failures(desk):
    d=desk
    d.start()
    first=ok(d.message("你好"))
    ok(d.ack(first))
    assert ok(d.message("你好","m2"))["action"]=="silent"
    second=ok(d.message("请问材质","m3"))
    session=d.overview()["sessions"][0]
    payload=dict(account_id=d.id,account_version=1,id=session["id"],updated_at=session["updated_at"])
    def switch(human):
        return d.owner.post("/api/duty/handoff",json=payload|dict(human=human))
    ok(switch(True))
    assert switch(False).status_code==409
    ok(d.ack(second,False))
    assert ok(d.message(event_id="m4"))["action"]=="handoff"
    assert ok(d.paid())["action"]=="review"
    assert switch(False).status_code==409
    payload.update(updated_at=d.overview()["sessions"][0]["updated_at"])
    ok(switch(False))
    assert ok(d.message(event_id="m5"))["total"]==9600
    assert ok(d.paid(order_ref="pending"))["action"]=="review"


def test_shutdown_and_stale_bindings(desk):
    d=desk
    d.start()
    ok(d.save(revision=1,codes=[]))
    assert d.message().status_code==409
    d.event.update(ok(d.post("catalog"))[0])
    ok(d.owner.post("/api/assist/pause",json=dict(paused=True)))
    assert d.message().status_code==409 and d.paid().status_code==409
    ok(d.owner.post("/api/assist/pause",json=dict(paused=False)))
    assert not ok(d.post("catalog")) and not ok(d.post("catalog",pay=True))
    assert d.message().status_code==409 and d.paid().status_code==409
    ok(d.save(revision=3,codes=[]))
    d.event.update(ok(d.post("catalog"))[0])
    assert d.save(revision=4,sku="another",codes=[]).status_code==409
    assert d.owner.post("/api/assist/products",json=d.item|dict(variant="升级版")).status_code==409
    ok(d.owner.post("/api/assist/products",json=d.item|dict(price=12800)))
    assert d.overview()["rules"][0]["stale"]
    assert d.message().status_code==409 and d.paid().status_code==409


def test_only_a_confirmed_price_starts_or_refreshes_its_clock(desk,monkeypatch):
    d=desk
    d.start()
    now=int(time.time())
    monkeypatch.setattr(duty, "time", SimpleNamespace(time=lambda:now+5))
    first=ok(d.message())
    ok(d.ack(first))
    assert ok(d.paid(paid=9600,paid_at=now,checked_at=now+5))["action"]=="review"
    monkeypatch.setattr(duty, "time", SimpleNamespace(time=lambda:now+1750))
    answer=ok(d.message("材质","m2",sent_at=now+1750))
    ok(d.ack(answer))
    monkeypatch.setattr(duty, "time", SimpleNamespace(time=lambda:now+1810))
    assert ok(d.paid(paid=9600,paid_at=now+1808,checked_at=now+1810,order_ref="late"))["action"]=="review"
    assert ok(d.message("可以便宜吗","m3",sent_at=now+1810))["total"]==9600


def test_unpaid_deferrals_refund_barriers_and_concurrency(desk):
    d=desk
    d.start()
    assert d.paid(checked_at=0).status_code==409
    assert ok(d.paid(status="unpaid",paid=0,paid_at=0))["action"]=="wait"
    for idx,kwargs in enumerate([dict(refund="pending"),dict(paid=1),dict(shipping=1),
                                 dict(single_sku=False),dict(refunded=1),dict(status="shipped"),
                                 dict(status="closed"),dict(paid_at=0)]):
        ref=f"review-{idx}"
        assert ok(d.paid(order_ref=ref,**kwargs))["action"]=="review"
        assert ok(d.paid(order_ref=ref))["action"]=="duplicate"
    assert d.overview()["rules"][0]["available"]==3
    with ThreadPoolExecutor(max_workers=3) as executor:
        outcomes=list(executor.map(lambda _:ok(d.paid(qty=2,paid=19800)),range(3)))
    assert sorted(x["action"] for x in outcomes)==["deliver","duplicate","duplicate"]
    assert d.overview()["rules"][0]["available"]==1
    payload=next(x for x in outcomes if x["action"]=="deliver")
    ok(d.ack(payload,False,pay=True))
    assert d.ack(payload,pay=True).status_code==409
    assert ok(d.paid())["action"]=="duplicate"
    assert d.overview()["rules"][0]["available"]==1
