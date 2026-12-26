"""End-to-end tests against disposable, authenticated simulation stores."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from fish import trade
from fish.db import tx


def post(client, path, **data):
    r = client.post("/api/" + path, json=data)
    assert r.status_code == 200, r.text
    return r.json()


def state(client):
    return client.get("/api/state").json()


def by_id(client, key, record_id):
    return next(r for r in state(client)[key] if r["id"] == record_id)


def place(client, sku="month", *, buyer="小红", qty=1, **kw):
    return post(client, "sim/orders", sku_id="sku-" + sku, buyer=buyer, qty=qty,
                request_id=kw.pop("request_id", uuid4().hex), **kw)


def event(client, order, event_type, **kw):
    return post(client, "sim/events", order_id=order["id"], type=event_type,
                event_id=kw.pop("event_id", uuid4().hex), **kw)


def review(client, order, action, **kw):
    return post(client, f"orders/{order['id']}/review", action=action, version=order["version"], **kw)


def detail(client, order):
    return client.get("/api/orders/" + order["id"]).json()


def configure(client, sku_id, **changes):
    sku = by_id(client, "skus", sku_id)
    return post(client, "skus", **{**sku, **changes})


def expect_conflict(client, path, **kw):
    r = client.post("/api/" + path, json=kw)
    assert r.status_code == 409, r.text


def test_refund_before_payment_cannot_dispatch_or_invent_a_payment(client):
    early = event(client, place(client), "refund", event_id="early")
    assert early["payment"] == "refunding" and early["status"] == "held"
    expect_conflict(client, "sim/events", order_id=early["id"], event_id="late", type="pay")
    closed = review(client, early, "refund")
    assert closed["payment"] == "closed" and not detail(client, closed)["units"]
    expect_conflict(client, "sim/events", order_id=early["id"], event_id="late", type="pay")
    other = review(client, event(client, place(client), "refund"), "reject_refund")
    assert other["payment"] == "unpaid" and not other["paid_amount"]
    held = event(client, other, "pay")
    assert held["status"] == "held" and not detail(client, held)["units"]
    assert review(client, held, "resume")["status"] == "fulfilled"


def test_low_stock_follows_all_bound_shops_and_resolves_after_restock(client):
    def notices():
        return [x for x in state(client)["notices"] if x["kind"]=="低库存" and not x["resolved"]]
    assert not notices()
    event(client, place(client, qty=6), "pay")
    assert {x["shop_id"] for x in notices()} == {"shop-a", "shop-b"}
    event(client, place(client, "team"), "pay")
    assert len(notices()) == 2 and all("仅剩 1 件" in x["detail"] for x in notices())
    post(client, "pools/pool-month/stock", qty=10)
    assert not notices()


def test_order_and_event_keys_are_bound_to_payload(client):
    order = place(client, request_id="new")
    assert place(client, request_id="new") == order
    expect_conflict(client, "sim/orders", sku_id="sku-month", buyer="另一个买家",
                    qty=1, request_id="new")
    paid = event(client, order, "pay", event_id="first")
    assert event(client, order, "pay", event_id="first") == paid
    assert event(client, order, "pay") == paid
    expect_conflict(client, "sim/events", order_id=order["id"], event_id="first", type="refund")
    assert by_id(client, "pools", "pool-month")["used"] == 1
    assert len(detail(client, paid)["units"]) == 1


def test_two_shops_race_for_last_code_then_only_missing_order_recovers(client):
    pool = post(client, "pools", name="单件共享")
    for sku_id in ("sku-month", "sku-team"):
        configure(client, sku_id, pool_id=pool["id"])
    path = f"pools/{pool['id']}/stock"
    post(client, path, codes=["ONLY-ONE"])
    orders = [place(client, sku) for sku in ("month", "team")]
    sync = Barrier(2)

    def pay(order):
        sync.wait(timeout=5)
        return event(client, order, "pay")

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = sorted(workers.map(pay, orders), key=lambda o: o["status"])
    winner, waiting = results
    assert [winner["status"], waiting["status"]] == ["fulfilled", "held"]
    assert waiting["hold"] == "stock"
    assert detail(client, winner)["units"][0]["content"] == "ONLY-ONE"
    assert detail(client, waiting)["units"] == []
    assert "ONLY-ONE" not in client.get("/api/state").text
    expect_conflict(client, path, codes=["SECOND", "ONLY-ONE"])
    assert by_id(client, "pools", pool["id"])["available"] == 0
    restocked = post(client, path, codes=["SECOND"])
    assert (restocked["used"], restocked["reserved"]) == (2, 0)
    assert detail(client, waiting)["units"][0]["content"] == "SECOND"
    assert not any(n["order_id"] == waiting["id"] and not n["resolved"]
                   for n in state(client)["notices"])


def test_partial_stock_not_reserved_and_manual_hold_survives_restock(client):
    order = place(client, "year", qty=4)
    short = event(client, order, "pay")
    assert short["hold"] == "stock" and detail(client, short)["units"] == []
    paused = review(client, short, "pause", reason="需要确认规格")
    post(client, "pools/pool-year/stock", qty=1)
    with tx() as db:
        trade.recover(db)
    assert detail(client, paused)["order"]["hold"] == "manual"
    assert by_id(client, "pools", "pool-month")["available"] == 8
    completed = review(client, paused, "resume")
    assert completed["status"] == "fulfilled"
    assert len({unit["content"] for unit in detail(client, completed)["units"]}) == 4


@pytest.mark.parametrize("sku", ["month", "text", "api"])
def test_missing_receipt_never_dispatches_again(client, sku):
    order = place(client, sku)
    lost = event(client, order, "timeout")
    assert lost["status"] == "uncertain"
    initial = detail(client, order)["units"]
    assert initial[0]["status"] == "reserved"
    expect_conflict(client, f"orders/{order['id']}/review", action="resume", version=lost["version"])
    review(client, lost, "check")
    with tx() as db:
        trade.recover(db)
    assert event(client, order, "pay") == lost
    assert detail(client, order)["units"] == initial
    confirmed = review(client, lost, "confirm_delivered")
    assert confirmed["status"] == "fulfilled"
    after = detail(client, order)["units"]
    assert [(u["id"], u["status"]) for u in after] == [(initial[0]["id"], "used")]
    assert after[0]["content"]
    expect_conflict(client, f"orders/{order['id']}/review",
                    action="confirm_delivered", version=lost["version"])


@pytest.mark.parametrize("kind", ["pay", "timeout"])
def test_refund_after_possible_exposure_never_recycles_card(client, kind):
    order = event(client, place(client), kind)
    requested = event(client, order, "refund")
    assert requested["payment"] == "refunding"
    expect_conflict(client, f"orders/{order['id']}/review",
                    action="resume", version=requested["version"])
    refund = review(client, requested, "refund")
    assert refund["payment"] == "refunded"
    stock = by_id(client, "pools", "pool-month")
    assert (stock["available"], stock["reserved"], stock["used"]) == (7, 0, 1)
    expect_conflict(client, "sim/events", order_id=order["id"], type="pay", event_id="too-late")


def test_parcel_requires_payment_and_releases_only_before_shipping(client):
    old = place(client, "parcel")
    expect_conflict(client, "sim/events", order_id=old["id"], event_id="early", type="ship")
    paid = event(client, old, "pay")
    assert paid["status"] == "pending"
    assert by_id(client, "pools", "pool-parcel")["reserved"] == 1
    review(client, event(client, paid, "refund"), "refund")
    assert by_id(client, "pools", "pool-parcel")["available"] == 5
    paid = event(client, place(client, "parcel"), "pay")
    paused = review(client, paid, "pause")
    expect_conflict(client, "sim/events", order_id=paid["id"], type="ship", event_id="paused")
    ready = review(client, paused, "resume")
    assert len(detail(client, ready)["units"]) == 1
    shipped = event(client, ready, "ship", carrier="演练快递", tracking="SIM-42")
    assert shipped["status"] == "shipped" and shipped["tracking"] == "SIM-42"
    assert event(client, shipped, "complete")["status"] == "completed"
    assert by_id(client, "pools", "pool-parcel")["used"] == 1


def test_service_manual_confirmation_and_automatic_text_and_api(client):
    order = place(client, "service", requirements="浅蓝色背景")
    service = event(client, order, "pay")
    assert service["status"] == "service"
    assert detail(client, service)["order"]["requirements"] == "浅蓝色背景"
    expect_conflict(client, "sim/events", type="complete", order_id=order["id"], event_id="early")
    assert review(client, service, "complete", reason="已交稿")["status"] == "completed"
    assert detail(client, service)["units"][0]["content"] == "已交稿"
    for sku, label in [("text", "模拟讲义"), ("api", "模拟接口")]:
        paid = event(client, place(client, sku), "pay")
        assert paid["status"] == "fulfilled"
        assert label in detail(client, paid)["units"][0]["content"]


def test_hold_is_scoped_and_pay_during_change_needs_review(client):
    order = place(client)
    other = place(client, "team")
    with tx() as db:
        assert trade.hold_for_buyer(db, "shop-a", "sku-month", "小红", "买家提出更换规格") == 1
    assert event(client, other, "pay")["status"] == "fulfilled"
    paused = detail(client, order)["order"]
    changed = review(client, paused, "change", sku_id="sku-year")
    paid = event(client, changed, "pay")
    assert paid["status"] == "held" and paid["amount"] == 19900
    assert detail(client, paid)["units"] == []
    assert review(client, paid, "resume")["status"] == "fulfilled"
    assert by_id(client, "pools", "pool-year")["used"] == 1


def test_order_snapshot_and_invalid_payment_guard(client):
    order = place(client, "text")
    configure(client, "sku-text", content="改版资料")
    paused = event(client, order, "pay")
    assert paused["hold"] == "sku"
    review(client, paused, "resume")
    assert "模拟讲义" in detail(client, order)["units"][0]["content"]
    short = event(client, place(client), "pay", amount=1)
    assert short["hold"] == "amount"
    expect_conflict(client, f"orders/{short['id']}/review", action="resume", version=short["version"])
    assert not detail(client, short)["units"]
    closed = event(client, place(client), "close")
    expect_conflict(client, "sim/events", order_id=closed["id"], type="pay", event_id="late")


def test_recovery_quarantines_old_shortage_before_restock(client):
    held = event(client, place(client, "year", qty=4), "pay")
    uncertain = event(client, place(client), "timeout")
    backup = client.get("/api/backup")
    assert backup.status_code == 200
    restored = client.post("/api/restore", content=backup.content)
    assert restored.status_code == 200, restored.text
    post(client, "unfreeze")
    post(client, "pools/pool-year/stock", qty=1)
    assert detail(client, held)["order"]["hold"] == "restore"
    assert detail(client, held)["units"] == []
    assert detail(client, uncertain)["order"]["status"] == "uncertain"
    assert by_id(client, "pools", "pool-month")["reserved"] == 1


def request_special_price(client, buyer):
    quote = post(client, "sim/messages", shop_id="shop-a", sku_id="sku-year",
                 buyer=buyer, qty=1, text="180元可以吗", message_id=uuid4().hex)
    assert quote["price"] == 18000
    pending = place(client, "year", buyer=buyer, quote_id=quote["quote_id"])
    assert pending["amount"] == 19900 and pending["proposed"] == 18000
    assert pending["status"] == "approval"
    return pending


def test_price_approval_single_use_and_pay_during_approval(client):
    order = request_special_price(client, "买家甲")
    expect_conflict(client, "sim/orders", sku_id="sku-year", buyer="买家甲",
                    quote_id=order["quote_id"], request_id=uuid4().hex)
    path = f"orders/{order['id']}/quote-approval"
    approved = post(client, path, approve=True, version=order["version"])
    assert approved["amount"] == 18000 and approved["proposed"] == 0
    assert by_id(client, "skus", "sku-year")["price"] == 19900
    expect_conflict(client, path, approve=False, version=order["version"])
    assert event(client, approved, "pay")["status"] == "fulfilled"

    race = request_special_price(client, "买家乙")
    held = event(client, race, "pay")
    assert held["hold"] == "amount" and not detail(client, race)["units"]
    expect_conflict(client, f"orders/{race['id']}/quote-approval", approve=True, version=held["version"])
    resolved = review(client, held, "resume")
    assert resolved["status"] == "fulfilled" and resolved["amount"] == 19900
    assert resolved["proposed"] == 0

    stale = request_special_price(client, "买家丙")
    configure(client, "sku-year", floor=18100)
    expect_conflict(client, f"orders/{stale['id']}/quote-approval",
                    approve=True, version=stale["version"])


def test_uncertain_refund_dispute_and_frozen_hold_survive_replay(client):
    uncertain = event(client, place(client), "timeout", event_id="first")
    before = detail(client, uncertain)["units"]
    manual = review(client, place(client, "team"), "pause", reason="先核对")
    saved = client.get("/api/backup").content
    assert client.post("/api/restore", content=saved).is_success
    expect_conflict(client, "sim/events", order_id=manual["id"], type="pay", event_id="blocked")
    post(client, "unfreeze")
    assert event(client, manual, "pay")["status"] == "held"
    for action in ("pause", "change", "resume", "complete"):
        expect_conflict(client, f"orders/{uncertain['id']}/review", action=action,
                        version=uncertain["version"], sku_id="sku-team")
    pending = event(client, uncertain, "refund", event_id="dispute")
    rejected = review(client, pending, "reject_refund")
    assert rejected["status"] == "uncertain"
    assert event(client, rejected, "refund", event_id="dispute") == rejected
    assert event(client, rejected, "timeout", event_id="first") == rejected
    assert detail(client, rejected)["units"] == before


def test_historical_audit_and_notices_never_copy_delivery_codes(client):
    pool = post(client, "pools", name="卡密审计")
    sensitive = "private-redemption-string"
    post(client, "pools/" + pool["id"] + "/stock", codes=[sensitive])
    configure(client, "sku-month", pool_id=pool["id"])
    paused = review(client, place(client), "pause", reason=sensitive)
    paid = event(client, paused, "pay")
    sent = review(client, paid, "resume")
    assert detail(client, sent)["units"][0]["content"] == sensitive
    assert sensitive not in client.get("/api/audit/exports").text
    assert sensitive not in client.get("/api/audit").text
    assert sensitive not in str(state(client)["notices"])


@pytest.mark.parametrize("action", ["pay", "timeout"])
def test_rollback_never_reuses_cross_shop_codes_or_replays_spent_orders(client, action):
    old_pending = place(client, request_id="present-in-backup")
    saved = client.get("/api/backup").content
    delivered = event(client, old_pending, action)
    lost = event(client, place(client, "team", request_id="not-in-backup"), action)
    exposed = {detail(client, order)["units"][0]["content"] for order in (delivered, lost)}
    for _ in range(2):
        assert client.post("/api/restore", content=saved).is_success
        post(client, "unfreeze")
        snapshot = detail(client, old_pending)["order"]
        assert snapshot["hold"] == "history"
        expect_conflict(client, f"orders/{snapshot['id']}/review",
                        version=snapshot["version"], action="resume")
        expect_conflict(client, "sim/orders", sku_id="sku-team", buyer="小红", qty=1,
                        request_id="not-in-backup")
        assert by_id(client, "pools", "pool-month")["available"] == 6
    replacement = event(client, place(client, "team"), "pay")
    assert detail(client, replacement)["units"][0]["content"] not in exposed
    assert all(code not in client.get("/api/audit/exports").text for code in exposed)


def test_guard_protects_stock_added_after_legacy_snapshot(client):
    from fish.archive import encode
    from hashlib import sha256

    data = client.get("/api/backup").json()
    del data["tables"]["delivery_guard"], data["sha256"]
    data["sha256"] = sha256(encode(data)).hexdigest()
    pool = post(client, "pools", name="备份后新建")
    post(client, "pools/" + pool["id"] + "/stock", codes=["inventory-after-snapshot"])
    configure(client, "sku-month", pool_id=pool["id"])
    event(client, place(client), "pay")
    assert client.post("/api/restore", content=encode(data)).is_success
    post(client, "unfreeze")
    expect_conflict(client, "pools/pool-year/stock", codes=["inventory-after-snapshot"])
