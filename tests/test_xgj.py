"""Synthetic app and transport only. No test can send a request to the provider."""
import hashlib
import json
import logging
import time
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from fish import xgj


ACCOUNT = "a" * 32
ORDER = "1234567890"
EID = "demo-eid=="
NOW = 1700000000
STORE = dict(authorize_id=101, user_identity=EID, is_valid=True,
             authorize_expires=NOW + 1800, valid_end_time=NOW + 2400)
TOTALS = dict(order_status=12, refund_status=0, total_amount=1600, pay_amount=1600,
              refund_amount=0, pay_time=NOW - 10, update_time=NOW - 5)
GOODS = dict(item_id=200, product_id=300, sku_id=400, quantity=2, price=800)


def detail():
    return dict(TOTALS, order_no=ORDER, seller_eid=EID, receiver_name="PRIVATE",
                buyer_nick="PRIVATE", goods=dict(GOODS, title="PRIVATE"))


@pytest.fixture(autouse=True)
def mock(monkeypatch):
    for name, value in dict(READ_ONLY="1", PROFILE=ACCOUNT, APP_KEY="1234",
                            APP_SECRET="x" * 24, AUTHORIZE_ID="101", SELLER_EID=EID).items():
        monkeypatch.setenv("FISH_XGJ_" + name, value)
    monkeypatch.setattr(xgj, "time", SimpleNamespace(time=lambda: NOW, monotonic=lambda: 1))
    state = SimpleNamespace(calls=[], data={"list": [STORE]}, status=200, raw=None,
                            headers={"Content-Type": "application/json; charset=UTF-8"})

    def respond(request):
        state.calls.append(request)
        if isinstance(state.raw, Exception):
            raise state.raw
        data = state.data(request) if callable(state.data) else state.data
        content = state.raw if state.raw is not None else json.dumps(
            dict(code=0, msg="PRIVATE", data=data)).encode()
        return httpx.Response(state.status, headers=state.headers, stream=httpx.ByteStream(content))

    def make_transport(**options):
        assert options == {"trust_env": False, "retries": 0}
        return httpx.MockTransport(respond)

    monkeypatch.setattr(httpx, "HTTPTransport", make_transport)
    return state


def test_requests_are_signed_once_with_exact_body_and_no_identity_leaks(mock, caplog):
    caplog.set_level(logging.DEBUG)
    assert xgj.configured(ACCOUNT) and not mock.calls
    assert xgj.authorize(ACCOUNT) == NOW + 1800
    mock.data = detail()
    assert xgj.order(ACCOUNT, ORDER) == TOTALS | GOODS
    assert len(mock.calls) == 2
    for request, path, content in zip(mock.calls, ("user/authorize/list", "order/detail"),
                                      (b"{}", b'{"order_no":"1234567890"}')):
        assert request.method == "POST"
        assert str(request.url).split("?")[0] == "https://open.goofish.pro/api/open/" + path
        assert request.content == content
        assert all(0 < seconds <= 5 for seconds in request.extensions["timeout"].values())
        assert "Cookie" not in request.headers and "Authorization" not in request.headers
        parts = (b"1234", hashlib.md5(content).hexdigest().encode(), str(NOW).encode(), b"x" * 24)
        expected = hashlib.md5(b",".join(parts)).hexdigest()
        assert parse_qs(request.url.query.decode()) == dict(
            appid=["1234"], timestamp=[str(NOW)], sign=[expected])
        assert expected not in caplog.text and "x" * 24 not in str(request.url)
    assert all(marker not in caplog.text for marker in ("PRIVATE", ORDER, EID, "appid=", "x" * 24))


def test_one_order_via_real_router_and_mock_transport(client, mock, monkeypatch):
    def post(path, body):
        response = client.post("/api/" + path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    a = post("assist/accounts", dict(name="单店演练", channel="partner", expires="2099-01-01",
             checks=dict.fromkeys(("products", "orders", "refunds"), "documented"),
             scope="示例类目", reference="材料-A"))
    p = post("assist/products", dict(account_id=a["id"], name="示例商品", variant="大",
            delivery="parcel", price=800, floor=None, shipping=0, stock=3))
    monkeypatch.setenv("FISH_XGJ_PROFILE", a["id"])
    auth = dict(account_id=a["id"], account_version=a["version"])
    now = int(time.time())
    shops = dict(list=[STORE | dict(authorize_expires=now + 90, valid_end_time=now + 120)])
    mock.data = shops
    assert post("readonly/connect", auth)["connected"]
    # The transport receives two fresh account checks around each lookup.
    mock.data = lambda request: detail() if request.url.path.endswith("/detail") else shops
    result = post("readonly/lookup", auth | dict(product_id=p["id"], version=p["version"],
                  order_no=ORDER, provider_product="300", provider_item="200", provider_sku="400"))
    assert result["matched"] and result["paid"] == 1600
    assert "PRIVATE" not in str(result) and ORDER not in str(result)
    assert [r.url.path.rsplit("/",1)[-1] for r in mock.calls] == ["list","list","detail","list"]
    assert not post("readonly/disconnect", auth)["connected"]


@pytest.mark.parametrize("key,value", [
    ("READ_ONLY", "true"), ("PROFILE", "b" * 32), ("APP_KEY", " 1234"),
    ("APP_SECRET", "x" * 23 + "\n"), ("AUTHORIZE_ID", "-1"), ("SELLER_EID", " "),
])
def test_config_invalid_or_missing_fails_before_transport(mock, monkeypatch, key, value):
    name = "FISH_XGJ_" + key
    monkeypatch.setenv(name, value)
    assert not xgj.configured(ACCOUNT)
    with pytest.raises(xgj.Unavailable):
        xgj.order(ACCOUNT, ORDER)
    monkeypatch.delenv(name)
    assert not xgj.configured(ACCOUNT)
    with pytest.raises(xgj.Unavailable):
        xgj.authorize(ACCOUNT)
    assert not mock.calls


def test_rejects_wrong_profiles_malformed_numbers_and_other_paths(mock):
    for number in (ORDER + "&extra=1", 1234567890, "１２３４５６７８９０", "", "1" * 33):
        with pytest.raises(xgj.Unavailable):
            xgj.order(ACCOUNT, number)
    with pytest.raises(xgj.Unavailable):
        xgj.authorize("b" * 32)
    with pytest.raises(xgj.Unavailable):
        xgj._fetch(xgj._config(ACCOUNT), "/unexpected", {})
    assert not mock.calls


def test_dedicated_shop_and_both_expiries_required(mock):
    mock.data = dict(list=[STORE | dict(valid_end_time=NOW + 3)])
    assert xgj.authorize(ACCOUNT) == NOW + 3
    for rows in ([], [STORE, STORE], [STORE, dict(authorize_id=102)], [None], None):
        mock.data = dict(list=rows)
        with pytest.raises(xgj.Unavailable):
            xgj.authorize(ACCOUNT)
    for override in (dict(user_identity="another"), dict(authorize_id=999), dict(is_valid=1),
                     dict(authorize_expires=NOW), dict(valid_end_time=NOW - 1),
                     dict(authorize_id="101"), dict(valid_end_time=NOW * 1000)):
        mock.data = dict(list=[STORE | override])
        with pytest.raises(xgj.Unavailable):
            xgj.authorize(ACCOUNT)


def test_order_rejects_mismatches_unknown_statuses_and_missing_or_coerced_fields(mock):
    for override in (dict(order_no=1234567890), dict(order_no=ORDER + "1"),
                     dict(seller_eid="other"), dict(order_status=2), dict(refund_status=7),
                     dict(pay_amount=True), dict(total_amount=-1), dict(pay_time="0"),
                     dict(goods=[]), dict(goods=GOODS | dict(sku_id=0)),
                     dict(goods=GOODS | dict(quantity=1.2)), dict(update_time=NOW * 1000)):
        mock.data = detail() | override
        with pytest.raises(xgj.Unavailable):
            xgj.order(ACCOUNT, ORDER)
    for key in (*TOTALS, *GOODS, "seller_eid", "order_no"):
        mock.data = detail()
        del (mock.data["goods"] if key in GOODS else mock.data)[key]
        with pytest.raises(xgj.Unavailable):
            xgj.order(ACCOUNT, ORDER)


def test_single_request_even_on_redirect_or_timeout_and_safe_errors(mock, caplog):
    caplog.set_level(logging.DEBUG)
    for status, raw in [(302, None), (403, None), (429, None), (500, None),
                        (200, httpx.ReadTimeout("PRIVATE")), (200, b"PRIVATE"),
                        (200, b'{"code":1,"msg":"PRIVATE"}'),
                        (200, b'{"code":false,"data":{}}'),
                        (200, b'{"code":1,"code":0,"data":{}}'),
                        (200, b"x" * (xgj._MAX_BYTES + 1))]:
        mock.status, mock.raw = status, raw
        mock.headers["Location"] = "https://example.invalid/PRIVATE"
        mock.calls.clear()
        with pytest.raises(xgj.Unavailable) as exc:
            xgj.authorize(ACCOUNT)
        assert len(mock.calls) == 1
        assert not exc.value.__context__ and "PRIVATE" not in str(exc.value) + caplog.text


def test_rejects_delayed_or_oversized_responses(mock, monkeypatch):
    for key, value in (("content-type", "text/html"), ("content-encoding", "gzip"),
                       ("content-length", str(xgj._MAX_BYTES + 1))):
        mock.headers = {"Content-Type": "application/json", key: value}
        with pytest.raises(xgj.Unavailable):
            xgj.authorize(ACCOUNT)
    mock.headers = {"Content-Type": "application/json"}
    ticks = iter((1, 12))
    monkeypatch.setattr(xgj.time, "monotonic", lambda: next(ticks))
    with pytest.raises(xgj.Unavailable):
        xgj.authorize(ACCOUNT)
