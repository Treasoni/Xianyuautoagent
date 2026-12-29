"""End-to-end local adapter contracts. No platform access or durable credentials."""
from concurrent.futures import ThreadPoolExecutor
import time
from types import SimpleNamespace

import pytest

from fish import fulfillment
from test_duty import desk, ok


@pytest.fixture
def shop(desk, monkeypatch):
    d = desk
    clock = SimpleNamespace(now=int(time.time()))
    clock.time = lambda: clock.now
    monkeypatch.setattr(fulfillment, "time", clock)
    d.clock = clock
    d.api = "/api/duty/fulfillment/"

    def setup(kind="card", price_mode="auto", delivery_mode="auto"):
        if kind != "card":
            d.item = ok(d.owner.post("/api/assist/products", json=dict(
                account_id=d.id, name="商品", variant=kind, price=9900, floor=9000, stock=3,
                shipping=0, delivery=kind)))
            d.base["product_id"] = d.item["id"]
            d.rule.update(product_id=d.item["id"], codes=[], delivery_text="测试内容" if kind == "text" else "")
        d.start(auto_delivery=False)
        d.link = dict(provider_item="111", provider_product="222", provider_sku="333")
        mapping = ok(d.owner.post("/api/readonly/mapping", json=d.base | d.link))
        d.settings = dict(**d.base, revision=0, rule_revision=1, mapping_version=mapping["mapping_version"],
                          price_mode=price_mode, delivery_mode=delivery_mode)
        ok(d.owner.post(d.api + "settings", json=d.settings))
        d.grant, = ok(d.post("trade-catalog", pay=True))
        d.order = dict(**d.event, **d.link, account_id=d.id, product_id=d.item["id"], permit=d.grant["permit"],
                       capability=kind, operation="delivery", order_ref="test-platform-order", status="awaiting_dispatch",
                       due=9900, paid=9900, paid_at=clock.now, shipping=0, single_sku=True, refund="none", refunded=0)

    def check(**changes):
        body = dict(**d.order, checked_at=clock.now)
        return d.post("trade-check", body | changes, pay=True)

    def price(**changes):
        body = dict(operation="price", capability="reprice", status="unpaid", paid=0, paid_at=0)
        return check(**(body | changes))

    def ack(unit, outcome="done", total=9900, **changes):
        body = dict(id=unit["id"], order_ref=d.order["order_ref"], checked_at=clock.now, outcome=outcome,
                    result_total=total)
        return d.post("trade-ack", body | changes, pay=True)

    def review(row, **changes):
        data = dict(**d.base, id=row["id"], revision=row["revision"], decision="approve", verified=True,
                    target=row["target"])
        return d.owner.post(d.api + "decision", json=data | changes)

    d.configure, d.check, d.price, d.unit_ack, d.review = setup, check, price, ack, review
    d.view = lambda: ok(d.owner.get(d.api + d.id + "/" + d.item["id"]))
    d.query = lambda: ok(d.post("trade-status", dict(order_ref=d.order["order_ref"]), pay=True))
    return d


def test_disabled_by_default_and_strict_credential_boundaries(shop):
    d = shop
    assert ok(d.post("trade-catalog", pay=True)) == []
    for action in ("trade-catalog", "trade-check", "trade-status", "trade-ack"):
        assert d.post(action).status_code == 401
        assert d.owner.post(d.path + action).status_code == 401
    d.configure(price_mode="off")
    assert d.price().status_code == 409
    for key, value in dict(account_id="a"*32, product_id="b"*32, binding="c"*32, permit="d"*32, sku="other",
                           provider_item="112", provider_product="223", provider_sku="334", capability="parcel",
                           checked_at=1).items():
        assert d.check(**{key: value}).status_code == 409
    assert d.check(qty=True).status_code == d.check(qty=0).status_code == 422
    assert d.query() == []
    assert d.owner.post(d.api+"settings", json=d.settings).status_code == 409
    assert ok(d.check())["action"] == "deliver"


@pytest.mark.parametrize("kind", ["card", "text", "api", "service", "parcel"])
def test_five_kinds_are_one_shot_per_unit_and_never_expose_payload_in_status(shop, kind):
    d = shop
    d.configure(kind)
    d.order.update(qty=2, due=19800, paid=19800)
    first = ok(d.check())
    assert first["action"] == "deliver" and first["delivery"] == kind
    a, b = first["units"]
    assert a["piece"] == 1 and b["piece"] == 2 and a["id"] != b["id"]
    if kind == "card":
        assert [a["content"], b["content"]] == ["DEMO-001", "DEMO-002"]
    elif kind == "text":
        assert a["content"] == b["content"] == "测试内容"
    else:
        assert all(set(u) == {"id", "piece"} for u in first["units"])
    assert ok(d.check())["status"] == "pending"
    assert d.unit_ack(a, total=19800, order_ref="other-order").status_code == 404
    assert d.unit_ack(a).status_code == 409
    assert ok(d.unit_ack(a, total=19800))["status"] == "pending"
    assert ok(d.unit_ack(b, "unknown"))["status"] == "unknown"
    assert d.unit_ack(b, total=19800).status_code == 409
    assert ok(d.check())["action"] == "status"
    row, = d.query()
    assert [u["status"] for u in row["units"]] == ["done", "unknown"]
    assert not any(v in str([row, d.view()]) for v in ("DEMO-", "测试内容", "test-platform-order", d.grant["permit"]))
    assert d.unit_ack(b, total=19800, reconciled=True).status_code == 409
    d.clock.now += 1
    assert ok(d.unit_ack(b, total=19800, reconciled=True))["status"] == "done"
    assert ok(d.unit_ack(b, total=19800))["status"] == "done"
    assert d.unit_ack(b, "failed").status_code == 409
    assert d.overview()["deliveries"][0]["status"] == "sent"
    assert d.check(qty=1, due=9900, paid=9900).status_code == 409


def test_outstanding_allocations_reduce_stock_for_new_orders_and_price_changes(shop):
    d = shop
    d.configure("parcel")
    assert ok(d.check(qty=3, due=29700, paid=29700))["action"] == "deliver"
    assert ok(d.price(order_ref="next-price"))["status"] == "held"
    assert ok(d.check(order_ref="next-delivery"))["status"] == "held"


def test_instruction_deadline_never_outlives_approval_or_snapshot(shop):
    d = shop
    d.configure(delivery_mode="approval")
    start = d.clock.now
    assert d.check(checked_at=start - 60).status_code == 409
    assert d.check(checked_at=start + 1).status_code == 409
    assert ok(d.check())["status"] == "approval"
    ok(d.review(d.view()["tasks"][0]))
    d.clock.now += 119
    assert ok(d.check())["expires_at"] == start + 120


def test_concurrent_checks_return_one_payload_and_old_route_cannot_bypass(shop):
    d = shop
    d.configure()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: ok(d.check()), range(2)))
    assert sorted(r["action"] for r in results) == ["deliver", "status"]
    delivery = d.overview()["deliveries"][0]
    assert d.ack(delivery, pay=True).status_code == 409
    unit = d.query()[0]["units"][0]
    assert ok(d.unit_ack(unit, "failed"))["status"] == "failed"
    assert ok(d.check())["action"] == "status"
    assert d.overview()["rules"][0]["available"] == 2
    ok(d.save(auto_delivery=True, revision=1, codes=[]))
    grant, = ok(d.post("catalog", pay=True))
    assert d.paid(binding=grant["binding"], order_ref=d.order["order_ref"]).status_code == 409


@pytest.mark.parametrize("bad", [
    {"status": "unpaid"}, {"status": "shipped"}, {"refund": "pending"}, {"refunded": 1},
    {"single_sku": False}, {"paid": 1}, {"paid_at": 0}, {"shipping": 1},
    {"due": 1}, {"qty": 2}, {"qty": 4, "due": 39600, "paid": 39600},
])
def test_bad_snapshot_never_spends_or_delivers_on_replay(shop, bad):
    shop.configure()
    assert ok(shop.check(**bad))["status"] == "held"
    assert shop.query()[0]["units"] == []
    assert shop.overview()["rules"][0]["available"] == 3


def test_price_needs_confirmed_quote_and_matching_buyer_then_query_receipt(shop):
    d = shop
    d.configure()
    quote = ok(d.message())
    assert quote["total"] == 9600
    ok(d.ack(quote))
    d.clock.now = int(time.time())
    assert ok(d.price(thread="other", order_ref="other"))["status"] == "approval"
    result = ok(d.price())
    assert result["action"] == "reprice" and result["total"] == 9600
    assert ok(d.price())["action"] == "status"
    assert d.unit_ack(result["units"][0], total=9500).status_code == 409
    assert ok(d.unit_ack(result["units"][0], total=9600))["status"] == "done"
    assert ok(d.check(due=9600, paid=9600, paid_at=d.clock.now))["action"] == "deliver"
    assert len(d.query()) == 2


def test_manual_price_requires_reverification_and_does_not_bind_by_alias(shop):
    d = shop
    d.configure()
    assert ok(d.price())["status"] == "approval"
    task, = d.view()["tasks"]
    assert task["target"] == 0
    assert d.review(task, verified=False, target=9400).status_code == 409
    for invalid in (0, 8999, 9900, 10000):
        assert d.review(task, target=invalid).status_code == 422
    ok(d.review(task, target=9300))
    assert d.review(task, target=9300).status_code == 409
    assert d.price().status_code == 409
    d.clock.now += 2
    result = ok(d.price())
    assert result["total"] == 9300 and result["action"] == "reprice"
    assert ok(d.check(paid=9300, due=9300, paid_at=d.clock.now))["status"] == "held"


def test_same_confirmed_quote_cannot_discount_two_concurrent_orders(shop):
    d = shop
    d.configure()
    ok(d.ack(ok(d.message())))
    d.clock.now = int(time.time())
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda ref: ok(d.price(order_ref=ref)), ("order-a", "order-b")))
    assert sorted(r["action"] for r in results) == ["reprice", "status"]
    assert next(r for r in results if r["action"] == "status")["status"] == "held"


def test_pending_results_can_be_reconciled_while_paused_without_new_operations(shop):
    d = shop
    d.configure()
    unit, = ok(d.check())["units"]
    ok(d.owner.post("/api/assist/pause", json={"paused": True}))
    assert d.check(order_ref="other").status_code == 409
    assert d.query()[0]["status"] == "pending"
    assert ok(d.unit_ack(unit, "unknown"))["status"] == "unknown"
    d.clock.now += 3
    assert ok(d.unit_ack(unit, "unknown"))["status"] == "unknown"
    assert d.unit_ack(unit, checked_at=d.clock.now-1, reconciled=True).status_code == 409
    d.clock.now += 1
    assert ok(d.unit_ack(unit, reconciled=True))["status"] == "done"
    assert d.query()[0]["status"] == "done"


def test_approval_expiration_refund_and_rejection(shop):
    d = shop
    d.configure(delivery_mode="approval")
    assert ok(d.check())["status"] == "approval"
    ok(d.review(d.view()["tasks"][0]))
    d.clock.now += 121
    assert ok(d.check())["status"] == "approval"
    ok(d.review(d.view()["tasks"][0]))
    d.clock.now += 2
    assert ok(d.check(refund="pending"))["status"] == "held"
    d.order.update(order_ref="another")
    assert ok(d.check())["status"] == "approval"
    ok(d.review(d.view()["tasks"][0], decision="reject"))
    assert ok(d.check())["status"] == "held"


@pytest.mark.parametrize("change", ["link", "rule", "pause", "mode", "handoff"])
def test_changes_invalidate_transaction_before_issue(shop, change):
    d = shop
    d.configure(delivery_mode="approval")
    ok(d.check())
    ok(d.review(d.view()["tasks"][0]))
    d.clock.now += 2
    if change == "link":
        ok(d.owner.post("/api/readonly/mapping", json=d.base | d.link | dict(mapping_version=d.settings["mapping_version"])))
    elif change == "rule":
        ok(d.save(auto_delivery=False, revision=1, codes=[]))
    elif change == "pause":
        for paused in (True, False):
            ok(d.owner.post("/api/assist/pause", json=dict(paused=paused)))
    elif change == "mode":
        ok(d.owner.post(d.api+"settings", json=d.settings | dict(revision=1, delivery_mode="off")))
    else:
        ok(d.post("takeover", dict(thread=d.order["thread"])))
        assert ok(d.check())["status"] == "held"
        return
    assert d.check().status_code == 409
    assert d.query()[0]["units"] == []
