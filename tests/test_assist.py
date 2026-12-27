"""Local advisory records must stay separate from simulation and live activity."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3

from fastapi.testclient import TestClient
import pytest

from fish import assist
from fish.main import create_app

BASE = "/api/assist"
ACCOUNT = dict(name="辅助测试一店", channel="official", checks={"products": "requested"}, expires="")
PRODUCT = dict(delivery="parcel", name="测试收纳袋", variant="大号", price=9900,
               floor=9000, shipping=600, stock=3, faq="纯棉材质")


def post(client, path, data):
    response = client.post(BASE + path, json=data)
    assert response.status_code == 200, response.text
    return response.json()


def make_product(client, name=ACCOUNT["name"], delivery="parcel"):
    account = post(client, "/accounts", dict(ACCOUNT, name=name))
    product = post(client, "/products", dict(PRODUCT, account_id=account["id"], delivery=delivery))
    return dict(account_id=account["id"], product_id=product["id"], version=1, qty=2)


def test_no_account_authorization_by_self_report(client):
    overview = client.get(BASE).json()
    keys = {row["key"] for row in overview["capabilities"]}
    assert {"products", "orders", "refunds", "inbox", "reply", "price", "delivery", "shipping"} == keys
    assert overview["accounts"] == overview["products"] == []
    for channel in ("local", "official", "partner"):
        data = dict(ACCOUNT, name=channel, channel=channel, checks=dict.fromkeys(keys, "documented"))
        account = post(client, "/accounts", data)
        assert account["checks"] == data["checks"] and account["updated_at"]
        assert client.post(BASE+"/accounts", json=data).status_code == 409
    status = client.get(BASE).json()
    assert not status["live_enabled"] and all(not c["enabled"] for c in status["capabilities"])
    for extra in ({"live_enabled": True}, {"blocked": False}, {"checks": {"reply": "authorized"}},
                  {"checks": {"unknown": "pending"}}, {"expires": "2024-02-31"}, {"version": 1},
                  {"channel": "private"}, {"name": "  "}, {"name": "  测" * 40}):
        assert client.post(BASE+"/accounts", json=ACCOUNT | extra).status_code == 422


def test_materials_are_references_only_and_expire_on_beijing_midnight(client):
    today = datetime.now(timezone(timedelta(hours=8))).date()
    notes = dict(ACCOUNT, reference="材料-A1", edition="v1.2", scope="家居收纳",
                 expires=today.isoformat())
    post(client, "/accounts", notes)
    account = client.get(BASE).json()["accounts"][0]
    assert account["renew_soon"] and not account["expired"]
    assert [account[k] for k in ("scope","edition","reference")] == ["家居收纳","v1.2","材料-A1"]
    for changes in (dict(reference="C:/private"), dict(edition="https://example.org"),
                    dict(scope="Cookie:demo")):
        assert client.post(BASE+"/accounts",json=notes | changes).status_code == 422


@pytest.mark.parametrize("delivery", ["text", "card", "api", "parcel", "service"])
def test_offline_rehearsal_is_stateless(client, tmp_path, delivery):
    args = make_product(client, delivery=delivery)
    before = client.get(BASE).json()
    archive = client.get("/api/backup").json()["tables"]
    text = "辅助咨询临时输入，如何发货"
    draft = post(client, "/draft", dict(args, text=text))
    assert draft["reply"] and not draft["handoff"]
    rehearsal = post(client, "/rehearse", args)
    assert not rehearsal["blocked"] and rehearsal["total"] == 20400 and rehearsal["steps"]
    assert post(client, "/rehearse", dict(args, qty=4))["blocked"]
    assert client.get(BASE).json() == before
    assert client.get("/api/backup").json()["tables"] == archive
    assert text.encode() not in (tmp_path / "assist.db").read_bytes()
    assert ACCOUNT["name"] not in client.get("/api/state").text


def test_private_data_and_invalid_operations_never_reach_storage(client, tmp_path):
    args = make_product(client)
    product = dict(PRODUCT, account_id=args["account_id"], variant="小号")
    for sensitive in ("test@example.org", "13900000000", "验证码是000000", "Cookie:demo",
                      "收货地址：仅供演练", "https://example.org", "卡密：DEMO", "0" * 17 + "X",
                      "sessionid=sample", "a=demo; b=example", "卡号：仅作示例"):
        for path, data in [("/accounts", dict(ACCOUNT, name=sensitive)),
                           ("/products", dict(product, faq=sensitive)),
                           ("/draft", dict(args, text=sensitive))]:
            response = client.post(BASE + path, json=data)
            assert response.status_code == 422 and sensitive not in response.text
        assert sensitive.encode() not in (tmp_path / "assist.db").read_bytes()
    for extra in ({"stock": -1}, {"delivery": "unknown"}, {"floor": 9901}, {"floor": 0},
                  {"price": "123"}, {"stock": False}, {"shipping": -1}, {"stock": 1.5},
                  {"faq": "示" * 501}, {"send": True}, {"id": args["product_id"]}):
        assert client.post(BASE + "/products", json=product | extra).status_code == 422
    for extra in ({"qty": 0}, {"qty": 101}, {"qty": True}, {"qty": "2"}, {"send": True}):
        assert client.post(BASE + "/rehearse", json=args | extra).status_code == 422
    assert post(client, "/products", dict(product, floor=None))["floor"] is None


def test_draft_handles_shipping_but_never_confirms_payment_or_refund(client):
    args = dict(make_product(client), qty=1)
    offer = post(client, "/draft", dict(args, text="92包邮可以吗？"))
    assert offer["total"] == 9800 and not offer["handoff"] and "底价" not in offer["reply"]
    for text in ("已付款，快发货", "退款"):
        response = post(client, "/draft", dict(args, text=text))
        assert response["handoff"] and not response["reply"] and response["total"] is None


def test_sent_price_only_reused_in_matching_context_without_storage(client, tmp_path):
    args = make_product(client)
    other = make_product(client, "另一店")
    text = "再便宜点吧，仅限当前会话"
    sent = dict(args, account_version=1, topic="price", total=19000)
    before = client.get(BASE).json()
    assert post(client, "/draft", dict(args, text=text, sent=sent))["total"] == 19000
    assert post(client, "/draft", dict(args, text=text))["total"] == 19500
    assert client.get(BASE).json() == before
    assert text.encode() not in (tmp_path / "assist.db").read_bytes()
    assert text not in client.get("/api/backup").text
    for change in (dict(account_version=2), dict(version=2), dict(qty=1),
                   dict(account_id=other["account_id"]), dict(product_id=other["product_id"])):
        assert client.post(BASE+"/draft", json=dict(args, text=text, sent=sent | change)).status_code == 409
    for change in (dict(total=True), dict(total="19000"), dict(history=["raw"]), dict(topic="unknown")):
        assert client.post(BASE+"/draft", json=dict(args, text=text, sent=sent | change)).status_code == 422
    forged = post(client, "/draft", dict(args, text=text, sent=sent | dict(total=18599)))
    assert forged["handoff"] and not forged["reply"]


def test_disguised_private_details_rejected_before_drafting(client):
    args = make_product(client)
    for text in ("test @ example .org", "验 证 码 是 0 0 0 0 0 0", "电 话 1 3 9 0000 0000",
                 "https : / / example.org", "１ ３ ９－００００－００００", "底\u200b价", "token = demo"):
        response = client.post(BASE + "/draft", json=dict(args, text=text))
        assert response.status_code == 422 and text not in response.text


def test_cross_account_and_stale_edits_fail_closed(client):
    a = make_product(client)
    b = make_product(client, "辅助测试二店")
    other = dict(a, account_id=b["account_id"])
    update = dict(PRODUCT, account_id=a["account_id"], id=a["product_id"], version=1)
    remove = BASE + f"/products/{a['product_id']}/remove"
    for path, data in [
        (BASE+"/draft", dict(other, text="如何发货")),
        (BASE+"/rehearse", other),
        (BASE+"/products", dict(update, account_id=b["account_id"])),
        (remove, dict(account_id=b["account_id"], version=1)),
    ]:
        assert client.post(path, json=data).status_code == 404
    assert client.post(BASE+"/products", json=dict(PRODUCT, account_id=a["account_id"])).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda p: client.post(BASE+"/products", json=dict(update, price=p)),
                                  [9500, 9700]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert client.post(BASE+"/rehearse", json=a).status_code == 409
    assert client.post(remove, json=dict(account_id=a["account_id"], version=1)).status_code == 409
    assert client.post(remove, json=dict(account_id=a["account_id"], version=2)).status_code == 200
    assert client.get(BASE).json()["products"][0]["id"] == b["product_id"]
    assert post(client, f"/accounts/{b['account_id']}/remove", {"version": 1})["ok"]
    assert client.get(BASE).json()["products"] == []


def test_expiry_account_pause_and_global_pause(client):
    a = make_product(client)
    b = make_product(client, "辅助测试二店")
    path = f"/accounts/{a['account_id']}/risk"
    post(client, path, {"version": 1, "blocked": True})
    assert client.post(BASE + path, json={"version": 1, "blocked": False}).status_code == 409
    assert client.post(BASE + "/rehearse", json=a).status_code == 409
    assert not post(client, "/rehearse", b)["blocked"]
    update = dict(ACCOUNT, id=a["account_id"], expires="2000-01-01")
    assert client.post(BASE+"/accounts", json=dict(update, version=1)).status_code == 409
    account = post(client, "/accounts", dict(update, version=2))
    assert account["expired"] and account["blocked"]
    post(client, path, {"version": 3, "blocked": False})
    assert client.post(BASE + "/draft", json=dict(a, text="有货吗")).status_code == 409
    assert client.post(BASE+path.replace("/risk", "/remove"), json={"version": 1}).status_code == 409
    account = post(client, "/accounts", dict(update, version=4, expires="2999-01-01"))
    assert not account["expired"] and not account["blocked"]
    post(client, "/pause", {"paused": True})
    assert client.get(BASE).json()["paused"] and assist.is_paused()
    for target in (a, b):
        assert client.post(BASE + "/rehearse", json=target).status_code == 409
        assert client.post(BASE + "/draft", json=dict(target, text="有货吗")).status_code == 409
    post(client, "/pause", {"paused": False})
    assert not post(client, "/rehearse", a)["blocked"]


def test_assist_db_is_independent_of_simulation_and_survives_restart(tmp_path):
    headers = {"X-Requested-With": "fish"}
    login = dict(password="synthetic-admin-login")
    with TestClient(create_app(tmp_path, workers=False), headers=headers) as c:
        assert c.get(BASE).status_code == 401
        assert c.post(BASE + "/accounts", json=ACCOUNT).status_code == 401
        c.post("/api/setup", json=login).raise_for_status()
        old = c.get("/api/backup").content
        make_product(c)
        current = c.get(BASE).json()
        assert ACCOUNT["name"] not in c.get("/api/backup").text
        c.post("/api/reset", json={"confirm": "RESET"}).raise_for_status()
        assert c.get(BASE).json() == current
        c.post("/api/restore", content=old).raise_for_status()
        assert c.get(BASE).json() == current
        c.post("/api/unfreeze", json={}).raise_for_status()
        post(c, "/pause", {"paused": True})
    with TestClient(create_app(tmp_path, workers=False), headers=headers) as c:
        c.post("/api/login", json=login).raise_for_status()
        assert c.get(BASE).json() == dict(current, paused=True)


def test_incompatible_assist_db_does_not_reset_controls(tmp_path):
    assist.start(tmp_path)
    path = tmp_path / "assist.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE controls SET paused=1")
        conn.execute("PRAGMA user_version=2")
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match="数据版本不兼容"):
        assist.start(tmp_path)
    assert path.read_bytes() == original
