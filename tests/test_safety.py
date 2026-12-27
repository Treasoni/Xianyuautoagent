"""Exercise the persistent stop with local stores and fake transports only."""
import httpx
import pytest
from fastapi.testclient import TestClient

from fish import assist, chat, chat_models, db, notify, safety
from fish.main import create_app, run_tick


MODEL = dict(shop_id="shop-a", expert="all", enabled=True, name="模拟模型",
             model="test", key_env="", base_url="http://127.0.0.1:11434/v1")
CHANNEL = dict(kind="webhook", target_env="FISH_NOTIFY_SAMPLE", shop_id="shop-a",
               events="warn,critical", enabled=True)
INQUIRY = dict(shop_id="shop-a", sku_id="sku-month", buyer="测试买家",
               qty=1, message_id="pause-demo", text="还能便宜吗？")


def pause(client, value):
    result = client.post("/api/assist/pause", json={"paused": value})
    assert result.json() == {"ok": True}
    assert client.get("/api/state").json()["paused"] is value


def queue_notices(client, monkeypatch):
    monkeypatch.setenv(CHANNEL["target_env"], "https://example.invalid/test")
    client.post("/api/channels", json=CHANNEL).raise_for_status()
    with db.tx() as conn:
        for order in ("test-1", "test-2"):
            db.audit(conn, "shop-a", "自测", "模拟异常", order, "warn")
        assert conn.execute("SELECT count(*) FROM outbox WHERE status='pending'").fetchone()[0] == 2


def test_pause_blocks_simulator_writes_and_workers_until_resumed(client):
    ticks = []
    pause(client, True)
    pause(client, True)
    for path, data in (("sim/messages", INQUIRY), ("sim/orders", {}), ("sim/events", {}),
                       ("models", MODEL), ("channels", CHANNEL), ("reset", {})):
        assert client.post("/api/" + path, json=data).status_code == 409
    run_tick(lambda: ticks.append(1))
    assert not ticks
    state = client.get("/api/state").json()
    assert not state["messages"] and not state["orders"]
    pause(client, False)
    run_tick(lambda: ticks.append(1))
    assert ticks == [1]
    assert client.post("/api/sim/messages", json=INQUIRY).json()["reply"]


def test_cancelled_task_waiting_for_model_slot_never_sends(client, monkeypatch):
    class Slot:
        def acquire(self, timeout):
            safety.set_pause(True)
            safety.set_pause(False)
            return True

        def release(self):
            pass

    sent = []
    monkeypatch.setattr(chat_models, "_LIMIT", Slot())
    monkeypatch.setattr(chat_models, "_request", lambda *_: sent.append(True))
    client.post("/api/models", json=MODEL).raise_for_status()
    assert client.post("/api/sim/messages", json=INQUIRY).json()["cancelled"]
    assert sent == []


def test_late_model_reply_cannot_publish_after_resume(client, monkeypatch):
    def interrupted_request(*_):
        safety.set_pause(True)
        safety.set_pause(False)
        return {"choices": [{"message": {"content": '{"answer":"测试回复。"}'}}]}

    monkeypatch.setattr(chat_models, "_request", interrupted_request)
    client.post("/api/models", json=MODEL).raise_for_status()
    result = client.post("/api/sim/messages", json=INQUIRY).json()
    assert result["cancelled"] and not result["reply"]
    state = client.get("/api/state").json()
    assert not state["models"][0]["enabled"]
    assert len(state["messages"]) == 1 and not state["quotes"]


def test_late_notification_keeps_unknown_status_and_queue_is_cancelled(client, monkeypatch):
    queue_notices(client, monkeypatch)
    calls = []

    def interrupted_send(work, text):
        calls.append(work["id"])
        safety.set_pause(True)
        safety.set_pause(False)

    monkeypatch.setattr(notify, "send", interrupted_send)
    notify.dispatch()
    assert len(calls) == 1
    assert not client.get("/api/state").json()["channels"][0]["enabled"]
    with db.tx() as conn:
        statuses = conn.execute("SELECT status FROM outbox ORDER BY rowid")
        assert [row[0] for row in statuses] == ["unknown", "cancelled"]
        conn.execute("UPDATE channels SET enabled=1")
        conn.execute("UPDATE outbox SET next_at=1")
    notify.dispatch()
    assert len(calls) == 1


def test_restart_after_interrupted_pause_never_replays_retries(tmp_path, monkeypatch):
    def timeout(*_):
        raise httpx.ReadTimeout("模拟超时")

    def unexpected(*_):
        pytest.fail("恢复后不应重发旧任务")

    def session():
        return TestClient(create_app(tmp_path, workers=False), headers={"X-Requested-With": "fish"})

    credentials = {"password": "only-for-unit-tests"}
    monkeypatch.setattr(chat_models, "_request", timeout)
    monkeypatch.setattr(notify, "send", unexpected)
    with session() as client:
        client.post("/api/setup", json=credentials).raise_for_status()
        queue_notices(client, monkeypatch)
        client.post("/api/models", json=MODEL).raise_for_status()
        assert client.post("/api/sim/messages", json=INQUIRY).json()["pending"]
        # Simulate an interruption after the persistent flag but before queue cleanup.
        assist.save_pause(True)

    monkeypatch.setattr(chat_models, "_request", unexpected)
    with session() as client:
        client.post("/api/login", json=credentials).raise_for_status()
        state = client.get("/api/state").json()
        assert state["paused"] and not state["channels"][0]["enabled"]
        assert not state["models"][0]["enabled"]
        with db.tx(False) as conn:
            assert {r[0] for r in conn.execute("SELECT status FROM outbox")} == {"cancelled"}
            assert tuple(conn.execute("SELECT status,partial FROM chat_receipts").fetchone()) == (
                "cancelled", "{}")
        pause(client, False)
        with db.tx() as conn:
            conn.execute("UPDATE channels SET enabled=1")
            conn.execute("UPDATE models SET enabled=1")
            conn.execute("UPDATE outbox SET next_at=1")
            conn.execute("UPDATE chat_receipts SET next_at=1")
        chat.retry_pending()
        notify.dispatch()
