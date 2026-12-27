"""Personal wizard through the actual ASGI routes, with synthetic terminal and ERP."""
import json
import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import launcher
from fish import readonly, xgj
from fish.main import create_app


ROOT = "/api/readonly"
HEADERS = {"X-Requested-With": "fish"}
NOW = 1_900_000_000
APP = xgj.Application("4" * 14, "synthetic-only-" + "z" * 8)
ORDER = "8" * 15
OWNER = dict(password="only-for-unit-tests")
SHOP = dict(authorize_id=int("7" * 10 + "4321"), user_identity="test-merchant-only", is_valid=True,
            user_nick="星合成测试店", authorize_expires=NOW + 3000, valid_end_time=NOW + 2400)
DETAIL = dict(order_no=ORDER, seller_eid=SHOP["user_identity"], receiver_name="synthetic-recipient",
              goods=dict(product_id=101, item_id=202, sku_id=303, price=9900, quantity=1),
              total_amount=10500, pay_amount=10500, refund_amount=0, pay_time=NOW - 100,
              update_time=NOW - 50, order_status=12, refund_status=0)


@pytest.fixture(autouse=True)
def erp(monkeypatch):
    for key in list(os.environ):
        if key.startswith("FISH_XGJ_"):
            monkeypatch.delenv(key)
    state = SimpleNamespace(calls=[], stores=[SHOP.copy()], now=NOW, hook=None)
    clock = SimpleNamespace(time=lambda: state.now, monotonic=lambda: 0)
    monkeypatch.setattr(readonly, "time", clock)
    monkeypatch.setattr(xgj, "time", clock)

    def respond(request):
        path = request.url.path
        state.calls.append(path)
        assert request.url.params["appid"] == APP.appid
        assert json.loads(request.content) == ({} if path == xgj._SHOPS else {"order_no": ORDER})
        if state.hook:
            state.hook(path)
        value = {xgj._SHOPS: {"list": state.stores}, xgj._DETAIL: DETAIL}[path]
        payload = json.dumps(dict(code=0, data=value)).encode()
        return httpx.Response(200, headers={"Content-Type": "application/json"}, stream=httpx.ByteStream(payload))

    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(respond))
    return state


def post(c, url, data):
    response = c.post(url, json=data)
    assert response.status_code == 200, response.text
    return response.json()


def profile(c, name="向导测试店", **changes):
    fields = dict(channel="partner", name=name, scope="演练", expires="2099-01-01",
                  checks=dict.fromkeys(("products", "orders", "refunds"), "documented"), reference="TEST")
    shop = post(c, "/api/assist/accounts", fields | changes)
    return dict(account_id=shop["id"], account_version=shop["version"])


def lookup(c, ref):
    product = post(c, "/api/assist/products", dict(account_id=ref["account_id"], name="测试商品",
                   variant="默认", delivery="parcel", price=9900, shipping=600, stock=2))
    mapping = dict(ref, product_id=product["id"], version=product["version"],
                   provider_product="101", provider_item="202", provider_sku="303")
    version = post(c, ROOT + "/mapping", mapping)["mapping_version"]
    return dict(mapping, mapping_version=version, order_no=ORDER)


def status(c, ref):
    return c.get(ROOT + "/" + ref["account_id"]).raise_for_status().json()


def identify(c, ref):
    return post(c, ROOT + "/identify", dict(ref, confirm=True))


def bind(c, ref):
    ticket = identify(c, ref)["ticket"]
    return post(c, ROOT + "/bind", dict(ref, confirm=True, ticket=ticket))


@pytest.fixture
def guided(tmp_path):
    with TestClient(create_app(tmp_path, workers=False, personal_app=APP), headers=HEADERS) as c:
        post(c, "/api/setup", OWNER)
        yield c


def test_terminal_to_lookup_drops_identifiers_and_never_uses_environment(erp, tmp_path, monkeypatch, caplog, capsys):
    (tmp_path / "index.html").touch()
    monkeypatch.setattr(launcher, "web_root", lambda: tmp_path)
    monkeypatch.setattr(launcher, "data_path", lambda: tmp_path)
    monkeypatch.setattr(launcher.sys, "argv", ["launcher.py", "--personal", "--no-browser"])
    for stream in (launcher.sys.stdin, launcher.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    entries = iter((APP.appid, APP.secret))
    monkeypatch.setattr(launcher.getpass, "getpass", lambda prompt: next(entries))
    launched = []
    monkeypatch.setattr(launcher.uvicorn, "run", lambda app, **opts: launched.append((app, opts)))
    launcher.main()
    (app, options), = launched
    assert options["host"] == "127.0.0.1" and not options["access_log"]
    assert not any(k.startswith("FISH_XGJ_") for k in os.environ)
    with TestClient(app, headers=HEADERS, base_url="http://127.0.0.1") as c:
        assert c.post(ROOT + "/identify", json={}).status_code == 401
        post(c, "/api/setup", OWNER)
        ref = profile(c)
        query = lookup(c, ref)
        assert status(c, ref)["can_identify"] and not erp.calls
        candidate = identify(c, ref)
        assert candidate["nickname"] == "星•••店" and candidate["suffix"] == "4321"
        assert candidate["confirm_before"] == NOW + 120 and candidate["expires"] == NOW + 2400
        assert not status(c, ref)["connected"]
        bound = post(c, ROOT + "/bind", dict(ref, ticket=candidate["ticket"], confirm=True))
        assert bound["connected"] and bound["expires"] == NOW + 900
        report = post(c, ROOT + "/lookup", query)
        assert report["matched"] and report["paid"] == 10500 and report["source"] == "xgj"
        assert erp.calls == [xgj._SHOPS] * 3 + [xgj._DETAIL, xgj._SHOPS]
        views = [c.get("/api/" + path).raise_for_status().text
                 for path in ("assist", "assist/vault", "state", "backup", "audit")]
        post(c, ROOT + "/disconnect", ref)
        assert not status(c, ref)["connected"]
    output = capsys.readouterr()
    exported = json.dumps([views, candidate, bound, report], ensure_ascii=False)
    visible = exported + caplog.text + output.out + output.err + repr(APP)
    disk = b"".join(path.read_bytes() for path in tmp_path.iterdir() if path.is_file())
    for value in (APP.secret, APP.appid, ORDER, str(SHOP["authorize_id"]), SHOP["user_identity"],
                  SHOP["user_nick"], DETAIL["receiver_name"]):
        assert value not in visible and value.encode() not in disk
    assert candidate["ticket"].encode() not in disk


@pytest.mark.parametrize("block", ["host", "pipe", "conflict", "invalid"])
def test_console_rejects_unsafe_input_before_starting(erp, monkeypatch, block):
    monkeypatch.setattr(launcher.sys.stdin, "isatty", lambda: block != "pipe")
    monkeypatch.setattr(launcher.sys.stderr, "isatty", lambda: True)
    if block == "conflict":
        monkeypatch.setenv("FISH_XGJ_READ_ONLY", "1")
    replies = iter(["invalid", "bad"] if block == "invalid" else [])
    monkeypatch.setattr(launcher.getpass, "getpass", lambda prompt: next(replies))
    with pytest.raises(SystemExit):
        launcher.personal_credentials("0.0.0.0" if block == "host" else "127.0.0.1")
    assert not erp.calls


def test_no_console_app_never_identifies_even_if_profile_documented(client, erp):
    ref = profile(client)
    assert not status(client, ref)["personal"]
    assert client.post(ROOT + "/identify", json=dict(ref, confirm=True)).status_code == 409
    assert not erp.calls


def test_missing_scope_or_explicit_confirmation_prevents_queries(guided, erp):
    c = guided
    incomplete = profile(c, checks={})
    assert c.post(ROOT + "/identify", json=dict(incomplete, confirm=True)).status_code == 409
    ref = profile(c, name="另一店")
    assert c.post(ROOT + "/identify", json=dict(ref, confirm=False)).status_code == 409
    assert c.post(ROOT + "/connect", json=ref).status_code == 409
    assert c.post(ROOT + "/lookup", json=lookup(c, ref)).status_code == 409
    assert not erp.calls


def test_identification_requires_enough_information_to_check(guided, erp):
    ref = profile(guided)
    erp.stores[0].update(user_nick="短", authorize_id=123)
    response = guided.post(ROOT + "/identify", json=dict(ref, confirm=True))
    assert response.status_code == 409 and "ticket" not in response.json()
    assert not status(guided, ref)["connected"]
    erp.stores[0]["authorize_id"] = SHOP["authorize_id"]
    candidate = identify(guided, ref)
    assert candidate["suffix"] == "4321" and candidate["nickname"] == "已隐藏"


def test_disconnecting_does_not_allow_silent_switch_to_another_remote_store(guided, erp):
    ref = profile(guided)
    bind(guided, ref)
    post(guided, ROOT + "/disconnect", ref)
    erp.stores[0]["user_identity"] = "changed-seller"
    result = guided.post(ROOT + "/identify", json=dict(ref, confirm=True))
    assert result.status_code == 409 and "ticket" not in result.json()
    assert not status(guided, ref)["connected"]


@pytest.mark.parametrize("event", ["expired", "session", "disconnect", "pause", "different", "replaced"])
def test_pending_ticket_cannot_migrate_or_replay(guided, erp, event):
    c = guided
    ref = profile(c)
    body = dict(ref, confirm=True, ticket=identify(c, ref)["ticket"])
    if event == "expired":
        erp.now += 120
    elif event == "session":
        post(c, "/api/login", OWNER)
    elif event == "disconnect":
        post(c, ROOT + "/disconnect", ref)
    elif event == "pause":
        for value in (True, False):
            post(c, "/api/assist/pause", {"paused": value})
    elif event == "different":
        body.update(profile(c, name="另一店"))
    else:
        identify(c, ref)
    before = list(erp.calls)
    assert c.post(ROOT + "/bind", json=body).status_code == 409
    assert not status(c, ref)["connected"] and erp.calls == before


@pytest.mark.parametrize("event", ["logout", "session", "expired", "pinned", "pause"])
def test_grant_cannot_be_reused_outside_approved_context(guided, erp, event):
    c = guided
    ref = profile(c)
    query = lookup(c, ref)
    bind(c, ref)
    if event == "pinned":
        post(c, ROOT + "/disconnect", ref)
        other = profile(c, name="另一店")
        assert not status(c, other)["can_identify"]
        assert c.post(ROOT + "/identify", json=dict(other, confirm=True)).status_code == 409
    elif event == "expired":
        erp.now += 900
    elif event == "pause":
        post(c, "/api/assist/pause", {"paused": True})
    else:
        if event == "logout":
            post(c, "/api/logout", {})
        post(c, "/api/login", OWNER)
    assert not status(c, ref)["connected"]
    assert c.post(ROOT + "/lookup", json=query).status_code == 409
    assert erp.calls == [xgj._SHOPS] * 2


@pytest.mark.parametrize("stage", ["bind", "before-order", "after-order", "revoked"])
def test_changed_provider_drops_pending_or_in_flight_result(guided, erp, stage):
    c = guided
    ref = profile(c)
    query = lookup(c, ref)
    if stage == "bind":
        body = dict(ref, ticket=identify(c, ref)["ticket"], confirm=True)
        erp.stores[0]["authorize_id"] += 1
        result = c.post(ROOT + "/bind", json=body)
    else:
        bind(c, ref)
        if stage == "before-order":
            erp.stores[0]["user_identity"] = "changed-seller"
        else:
            def change(path):
                if path == xgj._DETAIL:
                    if stage == "revoked":
                        erp.stores[0]["is_valid"] = False
                    else:
                        erp.stores[0]["user_identity"] = "changed-seller"
            erp.hook = change
        result = c.post(ROOT + "/lookup", json=query)
    assert result.status_code == 502 and "paid" not in result.text and ORDER not in result.text
    assert (xgj._DETAIL in erp.calls) == (stage in ("after-order", "revoked"))
    assert not status(c, ref)["connected"]
