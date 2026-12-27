"""Read-only reconciliation against temporary databases and synthetic provider data."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Event
import time
from unittest.mock import Mock

import pytest

from fish import xgj


BASE = "/api/readonly"
CHECKS = dict.fromkeys(("products", "orders", "refunds"), "documented")
ACCOUNT = dict(name="演练一店", channel="partner", checks=CHECKS, scope="家居收纳",
               reference="材料-A1", expires="2099-12-31")
PRODUCT = dict(delivery="parcel", name="测试收纳袋", variant="大号", price=9900,
               floor=9000, shipping=600, stock=3, faq="纯棉材质")
MANUAL = dict(qty=2, expected=20400, paid=20400, payment="paid", refund="none", refunded=0)
AMOUNTS = dict(qty=2, expected=20400, paid=20400, refunded=0)
LOOKUP = dict(order_no="42" * 10, provider_product="31" * 6,
              provider_item="52" * 6, provider_sku="73" * 6)
LINK = {k:v for k, v in LOOKUP.items() if k != "order_no"}


@pytest.fixture(autouse=True)
def gateway(monkeypatch):
    # No configuration, credentials or transports from the host machine.
    now = int(time.time())
    order = dict(order_status=12, total_amount=20400, pay_amount=20400, pay_time=now - 60,
                 refund_status=0, refund_amount=0, product_id=int(LOOKUP["provider_product"]),
                 item_id=int(LOOKUP["provider_item"]), sku_id=int(LOOKUP["provider_sku"]),
                 quantity=2, price=9900, update_time=now - 30)
    monkeypatch.setattr(xgj, "configured", Mock(return_value=True))
    monkeypatch.setattr(xgj, "authorize", Mock(return_value=now + 3600))
    monkeypatch.setattr(xgj, "order", Mock(return_value=order))
    return xgj


def post(client, path, data):
    response = client.post(path, json=data)
    assert response.status_code == 200, response.text
    return response.json()


def profile(client, **overrides):
    account = post(client, "/api/assist/accounts", ACCOUNT | overrides)
    return dict(account_id=account["id"], account_version=account["version"])


def product(client, account):
    item = post(client, "/api/assist/products", dict(PRODUCT, account_id=account["account_id"]))
    return dict(product_id=item["id"], version=item["version"])


def status(client, account):
    response = client.get(BASE + "/" + account["account_id"])
    assert response.status_code == 200
    result = response.json()
    assert {"configured", "ready", "connected", "reasons", "expires", "checked_at"} <= result.keys()
    return result


def rejected(client, path, data):
    response = client.post(BASE + path, json=data)
    assert 400 <= response.status_code < 500, response.text
    assert "paid" not in response.json()


def mappings(client, account):
    response = client.get(f'{BASE}/{account["account_id"]}/mappings')
    assert response.status_code == 200
    return response.json()


def test_personal_link_without_provider_and_stale_write_protection(client, gateway, tmp_path):
    account = profile(client, channel="local", checks={}, scope="", reference="", expires="")
    other = profile(client, name="演练二店")
    item = product(client, account)
    body = account | item | dict(provider_item="9"*20, mapping_version=0)
    saved = post(client, BASE + "/mapping", body)
    assert saved["provider_item"] == "9"*20 and saved["provider_sku"] is None
    assert mappings(client, account) == [saved] and not mappings(client, other)
    for change in ({}, other, {"account_version": 2}, {"version": 2}):
        rejected(client, "/mapping", body | change)
    current = item | account | dict(mapping_version=saved["mapping_version"])
    rejected(client, "/mapping/remove", current | other)
    updated = post(client, BASE + "/mapping", current | LINK)
    rejected(client, "/mapping/remove", current)
    post(client, BASE + "/mapping/remove", current | dict(mapping_version=updated["mapping_version"]))
    assert not mappings(client, account)
    recreated = post(client, BASE + "/mapping", body)
    assert recreated["mapping_version"] > updated["mapping_version"]
    with closing(sqlite3.connect(tmp_path / "assist.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    post(client, "/api/assist/accounts/"+account["account_id"]+"/remove", dict(version=1))
    with closing(sqlite3.connect(tmp_path / "assist.db")) as conn:
        assert not conn.execute("SELECT * FROM listing_links").fetchall()
    gateway.authorize.assert_not_called()
    gateway.order.assert_not_called()


def test_mapping_validation_and_variant_uniqueness(client):
    account = profile(client)
    item = product(client, account)
    for changes in ({"provider_item":"01"}, {"provider_item":"https://www.goofish.com/item?id=1"},
                    {"provider_item":"9"*21}, {"provider_item":1}, {"provider_product":None},
                    {"provider_sku":None}, {"mapping_version":True}, {"order_no":LOOKUP["order_no"]}):
        rejected(client, "/mapping", account | item | LINK | changes)
    post(client, BASE + "/mapping", account | item | LINK)
    other = post(client, "/api/assist/products", PRODUCT | dict(account_id=account["account_id"], variant="小号"))
    request = account | dict(product_id=other["id"],version=other["version"])
    rejected(client, "/mapping", request | LINK)
    post(client, BASE + "/mapping", request | LINK | dict(provider_sku="2"))
    assert len(mappings(client, account)) == 2
    post(client, "/api/assist/products/"+item["product_id"]+"/remove",
         dict(account_id=account["account_id"],version=item["version"]))
    assert [m["product_id"] for m in mappings(client, account)] == [other["id"]]
    post(client, "/api/assist/pause", {"paused":True})
    rejected(client, "/mapping", request | LINK)
    rejected(client, "/mapping/remove", request | dict(mapping_version=mappings(client,account)[0]["mapping_version"]))


def test_saved_link_checked_before_and_after_single_query(client, gateway):
    account = profile(client)
    item = product(client, account)
    context = account | item
    saved = post(client, BASE + "/mapping", context | LINK)
    query = context | LOOKUP | dict(mapping_version=saved["mapping_version"])
    for change in ({"mapping_version":0}, {"provider_item":"5"}, {"provider_product":"8"}, {"provider_sku":"4"}):
        post(client, BASE + "/connect", account)
        rejected(client, "/lookup", query | change)
    gateway.order.assert_not_called()
    post(client, BASE + "/connect", account)
    assert post(client, BASE + "/lookup", query)["matched"]
    def edited(*_):
        post(client, BASE + "/mapping", context | LINK | dict(mapping_version=saved["mapping_version"],provider_item="1"))
        return gateway.order.return_value
    gateway.order.side_effect = edited
    rejected(client, "/lookup", query)
    assert not status(client,account)["connected"]
    updated = post(client, "/api/assist/products", PRODUCT | dict(account_id=account["account_id"],
        id=item["product_id"], version=item["version"], price=9950))
    post(client, BASE + "/connect", account)
    rejected(client, "/lookup", query | dict(provider_item="1", version=updated["version"],
        mapping_version=mappings(client,account)[0]["mapping_version"]))
    assert gateway.order.call_count == 2


def test_adjusted_price_compares_amounts_and_protects_floor(client):
    account = profile(client, channel="local")
    item = product(client, account)
    context = account | item | MANUAL
    changes = dict(agreed_price=9500, freight=0, discount=400, confirmed=True, expected=18600, paid=18600)
    body = context | changes
    result = post(client,BASE+"/compare",body)
    assert result["matched"] and result["baseline"] == 20400
    assert result["pricing"] == dict(unit=9500,freight=0,discount=400,calculated=18600)
    for change in (dict(confirmed=False),dict(confirmed=1),dict(agreed_price=0),dict(discount=19001),
                   dict(discount=-1),dict(freight=-1),dict(freight=20_000_000_000)):
        rejected(client,"/compare",body | change)
    for change in (dict(agreed_price=9000,discount=1,freight=600,paid=18599,expected=18599),
                   dict(discount=401,expected=18599,paid=18599),dict(agreed_price=8999,discount=0,freight=602,
                   expected=18600,paid=18600),dict(refunded=1),dict(refund="pending"),dict(paid=18599),
                   dict(expected=20400,paid=20400),dict(agreed_price=9901,expected=19402,paid=19402)):
        review = post(client,BASE+"/compare",body|change)
        assert not review["matched"] and review["issues"]
    assert post(client,BASE+"/compare",context|dict(discount=1,confirmed=True,
        expected=20399,paid=20399))["matched"]
    updated = post(client,"/api/assist/products",PRODUCT | dict(account_id=account["account_id"],
        id=item["product_id"],version=item["version"],floor=None))
    assert not post(client,BASE+"/compare",body|dict(version=updated["version"]))["matched"]


@pytest.mark.parametrize("missing", [
    {"channel": "local"}, {"channel": "official"}, {"expires": ""}, {"expires": "2000-01-01"},
    {"scope": ""}, {"reference": ""},
    *[{"checks": CHECKS | {key: "requested"}} for key in CHECKS],
])
def test_incomplete_read_permissions_never_leave_machine(client, gateway, missing):
    account = profile(client, **missing)
    state = status(client, account)
    assert not state["ready"] and not state["connected"] and state["reasons"]
    rejected(client, "/connect", account)
    rejected(client, "/lookup", account | product(client, account) | LOOKUP)
    gateway.authorize.assert_not_called()
    gateway.order.assert_not_called()


def test_explicit_connection_required_even_with_documented_permissions(client, gateway):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    gateway.configured.return_value = False
    state = status(client, account)
    assert not state["configured"] and not state["ready"] and not state["connected"]
    rejected(client, "/connect", account)
    rejected(client, "/lookup", request)
    gateway.configured.return_value = True
    assert status(client, account)["ready"]
    rejected(client, "/lookup", request)
    gateway.authorize.assert_not_called()
    state = post(client, BASE + "/connect", account)
    assert state["connected"] and state["checked_at"] and state["expires"]
    gateway.authorize.assert_called_once_with(account["account_id"])
    assert status(client, account)["connected"]
    assert not post(client, BASE + "/disconnect", account)["connected"]
    assert not status(client, account)["connected"]
    rejected(client, "/lookup", request)
    gateway.order.assert_not_called()


def test_manual_comparison_is_local_and_does_not_change_simulation(client, gateway):
    gateway.configured.return_value = False
    account = profile(client, channel="local", checks={}, scope="", reference="", expires="")
    request = account | product(client, account) | MANUAL
    before = client.get("/api/backup").json()["tables"]
    profiles = client.get("/api/assist").json()
    result = post(client, BASE + "/compare", request)
    assert result["source"] == "manual" and result["matched"] and not result["issues"]
    assert result["checked_at"] and result["baseline"] == 20400
    assert {key: result[key] for key in AMOUNTS} == AMOUNTS
    assert result["payment"] == "已付款" and result["refund"] == "未申请"
    for changes in (dict(paid=20399), dict(paid=20399, expected=20399), dict(refunded=20401),
                    dict(refund="pending"), dict(payment="unknown"),
                    dict(refund="done", refunded=20400), dict(payment="closed", paid=0),
                    dict(payment="unpaid", paid=0), dict(refund="unknown")):
        review = post(client, BASE + "/compare", request | changes)
        assert not review["matched"] and review["issues"]
    assert client.get("/api/backup").json()["tables"] == before
    assert client.get("/api/assist").json() == profiles
    gateway.authorize.assert_not_called()
    gateway.order.assert_not_called()


def test_invalid_amounts_quantities_and_identifiers_rejected_locally(client, gateway):
    account = profile(client)
    context = account | product(client, account)
    for changes in (dict(qty=0), dict(qty=101), dict(qty=True), dict(expected="20400"),
                    dict(paid=20400.0), dict(refunded=-1), dict(expected=-1), dict(paid=-1),
                    dict(payment="confirmed"), dict(refund="successful"), dict(send=True)):
        assert client.post(BASE + "/compare", json=context | MANUAL | changes).status_code == 422
    post(client, BASE + "/connect", account)
    for changes in (dict(order_no="1" * 9), dict(order_no="1" * 33), dict(order_no="９" * 12),
                    dict(order_no=1234567890), dict(provider_product=""), dict(provider_item="2" * 21),
                    dict(provider_sku="sku-7"), dict(account_version=True), dict(deliver=True)):
        response = client.post(BASE + "/lookup", json=context | LOOKUP | changes)
        assert response.status_code == 422 and LOOKUP["order_no"] not in response.text
    gateway.order.assert_not_called()


def test_cross_shop_stale_version_and_risk_blocks(client, gateway):
    account = profile(client)
    other = profile(client, name="演练二店")
    item = product(client, account)
    post(client, BASE + "/connect", account)
    assert not status(client, other)["connected"]
    post(client, BASE + "/connect", other)
    for context in (other | item, account | item | {"version": 2},
                    account | item | {"account_version": 2}):
        rejected(client, "/lookup", context | LOOKUP)
        rejected(client, "/compare", context | MANUAL)
    post(client, "/api/assist/accounts/" + account["account_id"] + "/risk",
         dict(version=account["account_version"], blocked=True))
    blocked = account | {"account_version": account["account_version"] + 1}
    rejected(client, "/connect", blocked)
    rejected(client, "/lookup", blocked | item | LOOKUP)
    rejected(client, "/compare", blocked | item | MANUAL)
    request = other | product(client, other)
    post(client, "/api/assist/pause", {"paused": True})
    rejected(client, "/lookup", request | LOOKUP)
    rejected(client, "/compare", request | MANUAL)
    gateway.order.assert_not_called()


def test_online_lookup_redacts_order_and_does_not_persist_identifiers(client, gateway, tmp_path, caplog):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    post(client, BASE + "/connect", account)
    before = client.get("/api/assist").json()
    result = post(client, BASE + "/lookup", request)
    gateway.order.assert_called_once_with(account["account_id"], LOOKUP["order_no"])
    assert result["source"] == "xgj" and result["matched"] and not result["issues"]
    assert result["checked_at"] and result["baseline"] == 20400
    assert {key: result[key] for key in AMOUNTS} == AMOUNTS
    assert result["payment"] == "待发货" and result["refund"] == "未申请"
    assert client.get("/api/assist").json() == before
    assert not client.get("/api/state").json()["orders"]
    output = [str(result), caplog.text, client.get("/api/state").text,
              client.get("/api/backup").text, str(status(client, account))]
    for name in ("assist.db", "fish.sqlite3"):
        path = tmp_path / name
        assert path.is_file()
        with closing(sqlite3.connect(path)) as conn:
            output.extend(conn.iterdump())
    for canary in LOOKUP.values():
        assert canary not in "\n".join(output)


@pytest.mark.parametrize("key", ["provider_product", "provider_item", "provider_sku"])
def test_mismatched_provider_mapping_returns_no_financial_data(client, gateway, key):
    account = profile(client)
    request = account | product(client, account) | LOOKUP | {key: "9"}
    post(client, BASE + "/connect", account)
    response = client.post(BASE + "/lookup", json=request)
    gateway.order.assert_called_once()
    assert response.status_code == 409
    assert LOOKUP["order_no"] not in response.text and "20400" not in response.text


@pytest.mark.parametrize("change,matched", [
    (dict(order_status=21), True), (dict(order_status=22), True),
    (dict(order_status=11, pay_amount=0, pay_time=0), False),
    (dict(order_status=23, refund_status=5, refund_amount=20400), False),
    (dict(order_status=24), False), (dict(order_status=999), False),
    (dict(refund_status=1), False), (dict(refund_status=999), False),
    (dict(pay_time=0), False), (dict(pay_amount=20399), False),
    (dict(price=9800), False), (dict(update_time=1), False),
])
def test_online_payment_evidence_and_refund_state(client, gateway, change, matched):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    post(client, BASE + "/connect", account)
    gateway.order.return_value.update(change)
    result = post(client, BASE + "/lookup", request)
    assert result["matched"] is matched and bool(result["issues"]) is not matched


def test_expired_authorization_blocks_order_request(client, gateway):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    state = post(client, BASE + "/connect", account)
    assert 0 < state["expires"] - state["checked_at"] <= 900
    gateway.authorize.return_value = int(time.time()) - 1
    rejected(client, "/lookup", request)
    gateway.order.assert_not_called()
    assert not status(client, account)["connected"]


def test_failed_reauthorization_after_read_discards_order_and_disconnects(client, gateway):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    post(client, BASE + "/connect", account)
    gateway.authorize.side_effect = [int(time.time()) + 300, xgj.Unavailable("授权已失效")]
    response = client.post(BASE + "/lookup", json=request)
    gateway.order.assert_called_once()
    assert response.status_code == 502 and LOOKUP["order_no"] not in response.text
    assert "20400" not in response.text and not status(client, account)["connected"]


def test_provider_fault_and_excess_values_never_reach_client(client, gateway, caplog):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    post(client, BASE + "/connect", account)
    gateway.order.return_value.update(quantity=101, pay_amount=2**56)
    assert client.post(BASE + "/lookup", json=request).status_code == 409
    post(client, BASE + "/connect", account)
    gateway.order.side_effect = RuntimeError("private-data-canary")
    response = client.post(BASE + "/lookup",json=request)
    assert response.status_code == 502 and not status(client, account)["connected"]
    assert "private-data-canary" not in response.text + caplog.text


def test_logout_resets_connection(client, gateway):
    account = profile(client)
    post(client, BASE + "/connect", account)
    post(client, "/api/logout", {})
    assert client.get(BASE+"/"+account["account_id"]).status_code == 401
    post(client, "/api/login", {"password":"only-for-unit-tests"})
    assert not status(client, account)["connected"]


@pytest.mark.parametrize("action", ["pause", "disconnect"])
def test_in_flight_order_discarded_if_access_revoked(client, gateway, action):
    account = profile(client)
    request = account | product(client, account) | LOOKUP
    post(client, BASE + "/connect", account)
    started, release = Event(), Event()

    def delayed(*_):
        started.set()
        assert release.wait(8)
        return gateway.order.return_value

    gateway.order.side_effect = delayed
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, BASE + "/lookup", json=request)
        try:
            assert started.wait(5)
            assert client.post(BASE + "/lookup", json=request).status_code == 409
            if action == "pause":
                post(client, "/api/assist/pause", {"paused": True})
            else:
                post(client, BASE + "/disconnect", account)
        finally:
            release.set()
        response = future.result()
    assert 400 <= response.status_code < 500
    assert "20400" not in response.text and LOOKUP["order_no"] not in response.text
