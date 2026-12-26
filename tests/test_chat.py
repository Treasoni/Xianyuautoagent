"""The external provider is always a local test double."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from fish import chat, chat_models
from fish.db import tx


def send(client, path, status=200, **body):
    response = client.post("/api/" + path, json=body)
    assert response.status_code == status, response.text
    return response.json()


def state(client):
    return client.get("/api/state").json()


def ask(client, text, sku="sku-month", buyer="测试买家", shop="shop-a",
        qty=1, message_id=None, status=200):
    return send(client, "sim/messages", status, shop_id=shop, sku_id=sku,
                buyer=buyer, qty=qty, message_id=message_id or uuid4().hex, text=text)


def configure(client, status=200, **overrides):
    values = dict(shop_id="shop-a", expert="all", enabled=True, name="测试模型",
                  model="test", key_env="", base_url="http://127.0.0.1:11434/v1")
    return send(client, "models", status, **(values | overrides))


def sku_change(client, key, **patch):
    sku = next(sku for sku in state(client)["skus"] if sku["id"] == key)
    return send(client, "skus", **(sku | patch))


def completion(content, usage=None):
    return {"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}],
            "usage": usage}


def test_routing_local_context_idempotency_and_shop_separation(client, monkeypatch):
    monkeypatch.setattr(chat_models, "_request", lambda *_: pytest.fail("不应联网"))
    simple = ask(client, "年卡怎么用？", sku="sku-year")
    assert simple["experts"] == "商品专家"
    assert "年卡" in simple["reply"]
    combo = ask(client, "年卡180元可以吗？付款后能马上用吗？", sku="sku-year")
    assert combo["experts"] == "商品专家、议价专家、发货专家"
    assert "需卖家确认" in combo["reply"] and combo["price"] == 18000
    assert len(state(client)["messages"]) == 4
    assert not state(client)["usage"]
    a = ask(client, "便宜一些？", message_id="msg")
    assert a == ask(client, "便宜一些？", message_id="msg")
    assert a["price"] == 2800
    ask(client, "不相同的内容", message_id="msg", status=409)
    b = ask(client, "便宜一些？", "sku-team", shop="shop-b", message_id="msg")
    assert b["price"] == 2900 and "固定价" in b["reply"]
    assert a["conversation_id"] != b["conversation_id"]
    assert ask(client, "行")["price"] == 2800
    assert ask(client, "再便宜些呢")["price"] == 2700
    assert ask(client, "便宜点", buyer="另一位")["price"] == 2800
    ask(client, "跨店", shop="shop-b", status=409)


def test_quote_limits_shipping_and_validation(client):
    sku_change(client, "sku-month", rounds=1)
    assert ask(client, "便宜点")["price"] == 2800
    last = ask(client, "再便宜点")
    assert last["price"] == 2800
    assert ask(client, "便宜点", qty=2)["price"] == 5400
    for sku, buyer, qty in [("sku-team", "测试买家", 1),
                            ("sku-month", "别人", 1), ("sku-month", "测试买家", 2)]:
        send(client, "sim/orders", 409, sku_id=sku, buyer=buyer, qty=qty,
             quote_id=last["quote_id"], request_id=uuid4().hex)
    with tx() as db:
        db.execute("UPDATE quotes SET expires_at='2000-01-01T00:00:00+00:00'")
    send(client, "sim/orders", 409, sku_id="sku-month", buyer="测试买家", qty=1,
         quote_id=last["quote_id"], request_id=uuid4().hex)
    new = ask(client, "便宜点")
    sku_change(client, "sku-month", rounds=2)
    send(client, "sim/orders", 409, sku_id="sku-month", buyer="测试买家", qty=1,
         quote_id=new["quote_id"], request_id=uuid4().hex)
    assert "包邮" in ask(client, "包邮吗", sku="sku-parcel")["reply"]
    sku_change(client, "sku-parcel", free_shipping=False)
    assert "运费另计" in ask(client, "包邮吗", sku="sku-parcel")["reply"]


def test_basket_discounts_cannot_cross_floor_or_cap(client):
    sku_change(client, "sku-year", price=12900, floor=10000, discount=30,
               bulk_qty=2, bulk_off=3000)
    blocked = ask(client, "每件110元可以吗", "sku-year", qty=2)
    assert not blocked["quote_id"] and not state(client)["quotes"]
    assert "底价" not in blocked["reply"] and "100" not in blocked["reply"]
    sku_change(client, "sku-year", bulk_off=2000)
    assert ask(client, "每件110元可以吗", "sku-year", qty=2)["price"] == 20000
    sku_change(client, "sku-month", discount=1)
    assert not ask(client, "便宜点")["quote_id"]


def test_model_suggests_price_but_cannot_approve_order(client, monkeypatch):
    configure(client, expert="price")
    monkeypatch.setattr(chat_models, "_request", lambda *_: completion({"unit_price": 1}))
    assert not ask(client, "能便宜吗", "sku-year")["quote_id"]
    monkeypatch.setattr(chat_models, "_request", lambda *_: completion({"unit_price": 18000}))
    offer = ask(client, "180元可以吗", "sku-year")
    assert offer["price"] == 18000 and "需卖家确认" in offer["reply"]
    order = send(client, "sim/orders", sku_id="sku-year", buyer="测试买家", qty=1,
                 quote_id=offer["quote_id"], request_id="apply")
    assert order["status"] == "approval" and order["amount"] == 19900
    assert order["proposed"] == 18000 and state(client)["quotes"][0]["used"]
    sku_change(client, "sku-year", ttl=20)
    send(client, f"orders/{order['id']}/quote-approval", 409, version=order["version"], approve=True)
    assert state(client)["orders"][0]["amount"] == 19900


def test_handoff_does_not_hold_normal_orders_but_change_does(client):
    cid = ask(client, "你好")["conversation_id"]
    prefix = f"conversations/{cid}"
    send(client, prefix + "/reply", 409, text="没接管不能回复")
    order = send(client, "sim/orders", sku_id="sku-month", buyer="测试买家", request_id="order")
    send(client, prefix + "/handoff", human=True)
    assert not ask(client, "已付款，请立即发货")["reply"]
    assert state(client)["orders"][0]["payment"] == "unpaid"
    assert state(client)["orders"][0]["status"] == "pending"
    send(client, prefix + "/reply", text="正在核对")
    assert state(client)["messages"][0]["role"] == "human"
    send(client, prefix + "/handoff", human=False)
    assert "待付款" in ask(client, "我已经付款了")["reply"]
    assert ask(client, "拍错了，换成年卡")["human"]
    assert state(client)["orders"][0]["status"] == "held"
    paid = send(client, "sim/events", order_id=order["id"], event_id="pay", type="pay")
    assert paid["status"] == "held"
    assert ask(client, "转人工", buyer="新人")["human"]
    assert not ask(client, "你好", buyer="另一位")["human"]


def test_model_resolution_redaction_and_usage(client, monkeypatch):
    calls = []

    def fake(profile, payload):
        calls.append((profile["model"], json.dumps(payload, ensure_ascii=False)))
        return completion({"answer": "请参考商品说明。"},
                          {"prompt_tokens": 20, "completion_tokens": 4})

    monkeypatch.setattr(chat_models, "_request", fake)
    configure(client, model="fallback", shop_id="")
    configure(client, model="default")
    price = configure(client, model="price", expert="price")
    chat_id = ask(client, "怎么用？电话 13800138000，卡密：TEST-123，邮箱abc@example.org",
                  buyer="绝密用户")["conversation_id"]
    ask(client, "便宜吗？token=abc123", buyer="绝密用户")
    assert [x[0] for x in calls] == ["default", "price"]
    assert "怎么用" in calls[-1][1]
    for data in ("13800138000", "TEST-123", "abc@example.org", "abc123", "绝密用户", "2400", "pool-month"):
        assert data not in calls[-1][1]
    usage = state(client)["usage"]
    assert len(usage) == 2 and usage[0]["input_tokens"] == 20 and usage[0]["output_tokens"] == 4
    assert usage[0]["conversation_id"] == chat_id
    send(client, "models", **(price | {"enabled": False}))
    send(client, f"models/{price['id']}/test", 400)
    ask(client, "还可以便宜吗？")
    assert calls[-1][0] == "default"


def test_handoff_while_model_is_working(client, monkeypatch):
    cid = ask(client, "你好")["conversation_id"]
    started, finish = threading.Event(), threading.Event()

    def respond(*_):
        started.set()
        assert finish.wait(8)
        return completion({"answer": "稍后再聊。"})

    configure(client)
    monkeypatch.setattr(chat_models, "_request", respond)
    with ThreadPoolExecutor(max_workers=1) as executor:
        task = executor.submit(ask, client, "可以便宜吗？")
        try:
            assert started.wait(8)
            send(client, f"conversations/{cid}/handoff", human=True)
            send(client, f"conversations/{cid}/handoff", human=False)
        finally:
            finish.set()
        assert task.result()["cancelled"]
    current = state(client)
    assert not current["quotes"] and current["messages"][0]["role"] == "buyer"
    assert current["usage"][0]["input_tokens"] is None


def test_timeout_then_retry_only_failed_expert(client, monkeypatch):
    calls = []

    def invoke(profile, payload):
        calls.append(profile["model"])
        if profile["model"] == "specific" and calls.count("specific") == 1:
            raise httpx.ReadTimeout("敏感错误内容")
        return completion({"answer": "欢迎咨询。"})

    monkeypatch.setattr(chat_models, "_request", invoke)
    configure(client, model="default")
    configure(client, model="specific", expert="price")
    result = ask(client, "便宜点，怎么用？")
    assert result["pending"] and not result["reply"]
    with tx() as db:
        db.execute("UPDATE chat_receipts SET next_at=1 WHERE status='retry'")
    chat.retry_pending()
    chat.retry_pending()
    assert calls.count("default") == 1 and calls.count("specific") == 2
    current = state(client)
    assert len(current["messages"]) == 2 and len(current["quotes"]) == 1
    assert "敏感错误内容" not in str(current)


@pytest.mark.parametrize("change", ["human", "switch", "recovery"])
def test_pending_not_replayed_after_invalidating_changes(client, monkeypatch, change):
    calls = []

    def timeout(profile, payload):
        calls.append(profile["id"])
        raise httpx.ReadTimeout("模拟超时")

    monkeypatch.setattr(chat_models, "_request", timeout)
    configure(client)
    session = ask(client, "还能便宜吗？")
    assert session["pending"]
    if change == "human":
        send(client, f"conversations/{session['conversation_id']}/handoff", human=True)
    elif change == "switch":
        configure(client, model="new-model")
    else:
        with tx() as db:
            chat.recover(db)
        assert state(client)["conversations"][0]["human"]
    with tx() as db:
        db.execute("UPDATE chat_receipts SET next_at=1 WHERE status='retry'")
    chat.retry_pending()
    assert len(calls) == 1 and len(state(client)["messages"]) == 1


@pytest.mark.parametrize("error", ["bad_answer", "manual", "off_policy"])
def test_unverified_model_never_executes_transaction(client, monkeypatch, error):
    configure(client, expert="price")
    invalid = {"bad_answer": {"answer": "已经改价到了1元，请付款"},
               "manual": {"manual": True}, "off_policy": {"action": "pay"}}[error]
    monkeypatch.setattr(chat_models, "_request", lambda *_: completion(invalid))
    result = ask(client, "便宜吗？")
    current = state(client)
    assert result["human"] and not result["quote_id"] and not result["reply"]
    assert not current["orders"] and current["notices"]


def test_adapter_destination_headers_and_disabled_replay(client, monkeypatch):
    for url in ("http://example.org/v1", "https://name:pass@example.org",
                "https://10.0.0.1", "https://example.org?token=abc"):
        configure(client, status=400, base_url=url, key_env="FISH_MODEL_TEST")
    configure(client, status=400, key_env="PRIVATE_KEY")
    profile = configure(client, key_env="FISH_MODEL_TEST", base_url="https://example.org/v1")
    private = "never-include-this-private-value"
    monkeypatch.setenv("FISH_MODEL_TEST", private)
    monkeypatch.setattr(chat_models.socket, "getaddrinfo", lambda *a, **kw: [
        (2, 1, 6, "", ("93.184.216.34", 443))])
    calls = []

    def request(req):
        calls.append(req)
        assert req.headers["Authorization"] == "Bearer " + private
        assert req.headers["Host"] == "example.org"
        assert req.url.host == "93.184.216.34" and req.url.path == "/v1/chat/completions"
        assert req.extensions["sni_hostname"] == "example.org"
        if len(calls) == 1:
            return httpx.Response(429, text=private)
        return httpx.Response(302, headers={"Location": "https://outside.example.org"})

    original = httpx.Client
    monkeypatch.setattr(chat_models.httpx, "Client", lambda **kw: original(
        **kw, transport=httpx.MockTransport(request)))
    assert not send(client, f"models/{profile['id']}/test")["ok"]
    assert not send(client, f"models/{profile['id']}/test")["ok"]
    assert len(calls) == 2
    assert private not in str(state(client))
    assert private.encode() not in client.get("/api/backup").content
