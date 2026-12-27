"""Exercise the real assistant database, without a network or simulator."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import sqlite3

from fastapi import HTTPException
import pytest

from fish import assist, db, duty_stock as stock


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "directory", tmp_path, raising=False)
    monkeypatch.setattr(db, "serial", 0)
    assist.start(tmp_path)
    with closing(sqlite3.connect(tmp_path / "assist.db")) as conn:
        conn.executescript(stock.SCHEMA)
    return assist.save_account(assist.Account(name="值守测试", channel="local"))["id"]


def product(shop, kind="card", qty=3):
    return assist.save_product(assist.Product(account_id=shop, name="演练商品", variant=kind,
                                             delivery=kind, price=100, shipping=0, stock=qty))


def apply(fn, *args):
    with assist._tx(write=True) as conn:
        return fn(conn, *args)


def rejected(status, fn, *args):
    with pytest.raises(HTTPException) as error:
        apply(fn, *args)
    assert error.value.status_code == status
    return error.value.detail


def test_text_replacement_keeps_summary_private_and_limits_cumulative_quantity(shop):
    item = product(shop, "text")
    rejected(422, stock.save, item, "", [], True)
    apply(stock.save, item, "旧内容", [], False)
    apply(stock.save, item, "新内容\n第二行", [], True)
    apply(stock.save, item, "", [], True)
    assert apply(stock.summary, item["id"]) == {"has_text": True, "available": 0}
    first = apply(stock.reserve, item, "first", 2, "")
    assert first == dict(action="deliver", id=first["id"], delivery="text", contents=["新内容\n第二行"])
    assert apply(stock.reserve, item, "second", 2, "")["action"] == "review"
    sent = apply(stock.ack, shop, first["id"], True)
    assert sent["status"] == "sent"
    assert apply(stock.ack, shop, first["id"], True) == sent
    rejected(409, stock.ack, shop, first["id"], False)
    assert apply(stock.reserve, item, "third", 1, "")["action"] == "deliver"
    assert apply(stock.reserve, item, "fourth", 1, "")["action"] == "review"
    assert "新内容" not in str(apply(stock.recent, shop))
    with assist._tx() as conn:
        assert assist._get_product(conn, shop, item["id"]) == item


def test_cards_no_partial_allocation_or_release_even_on_failed_ack(shop):
    item = product(shop, qty=2)
    rejected(422, stock.save, item, "", [], True)
    apply(stock.save, item, "", ["模拟甲"], True)
    assert apply(stock.reserve, item, "low", 2, "")["action"] == "review"
    assert apply(stock.summary, item["id"])["available"] == 1
    apply(stock.save, item, "", ["模拟乙", "模拟丙"], True)
    apply(stock.save, item, "", [], True)
    assert apply(stock.reserve, item, "low", 2, "")["action"] == "duplicate"
    first = apply(stock.reserve, item, "full", 2, "")
    assert first == dict(action="deliver", id=first["id"], delivery="card", contents=["模拟甲", "模拟乙"])
    assert apply(stock.recent, shop)[0]["status"] == "pending"
    rejected(404, stock.ack, "another", first["id"], True)
    rejected(404, stock.ack, shop, "not-a-receipt", True)
    failed = apply(stock.ack, shop, first["id"], False)
    assert failed["status"] == "failed"
    assert apply(stock.ack, shop, first["id"], False) == failed
    rejected(409, stock.ack, shop, first["id"], True)
    assert apply(stock.reserve, item, "full", 2, "")["action"] == "duplicate"
    assert apply(stock.reserve, item, "another", 1, "")["action"] == "review"
    assert apply(stock.summary, item["id"]) == {"has_text": False, "available": 1}
    with assist._tx() as conn:
        assert conn.execute("SELECT COUNT(content) FROM duty_cards").fetchone()[0] == 1
    assert "模拟" not in str(apply(stock.recent, shop))


def test_delete_recreate_and_restart_do_not_reset_replay_guards(shop):
    item = product(shop)
    other = product(shop, "text")
    apply(stock.save, other, "测试资料", [], True)
    apply(stock.save, item, "", ["已分配", "未分配"], True)
    order = hashlib.sha256(b"synthetic-order").hexdigest()
    delivery = apply(stock.reserve, item, order, 1, "")
    assert apply(stock.reserve, other, order, 1, "")["action"] == "duplicate"
    for sku in [item, other]:
        assist.remove_product(sku["id"], assist.ProductChange(account_id=shop, version=1))
        assert apply(stock.summary, sku["id"]) == {"has_text": False, "available": 0}
    with closing(sqlite3.connect(db.directory / "assist.db")) as conn:
        conn.executescript(stock.SCHEMA)
    new = product(shop)
    rejected(409, stock.save, new, "", ["已分配"], True)
    apply(stock.save, new, "", ["未分配"], True)
    assert apply(stock.reserve, new, order, 1, "")["action"] == "duplicate"
    assert apply(stock.summary, new["id"])["available"] == 1
    assert apply(stock.ack, shop, delivery["id"], True)["status"] == "sent"
    assert order not in str(apply(stock.recent, shop))


def test_review_is_terminal_and_history_is_bounded(shop):
    item = product(shop)
    apply(stock.save, item, "", ["测试内容"], True)
    for index in range(34):
        result = apply(stock.reserve, item, str(index), 1, f"待核对 {index}")
        assert result == {"action": "review", "reason": f"待核对 {index}"}
    assert apply(stock.reserve, item, "0", 1, "")["action"] == "duplicate"
    assert apply(stock.summary, item["id"])["available"] == 1
    history = apply(stock.recent, shop)
    assert len(history) == 30 and history[0]["reason"] == "待核对 33"
    assert all(set(row) == {"id", "product_id", "status", "qty", "reason"} for row in history)
    assert apply(stock.recent, "another") == []
    rejected(409, stock.ack, shop, history[0]["id"], True)


def test_delivery_type_and_import_validation(shop):
    for kind in ["parcel", "api", "service"]:
        item = product(shop, kind)
        apply(stock.save, item, "", [], False)
        rejected(422, stock.save, item, "", [], True)
        assert apply(stock.reserve, item, kind, 1, "")["action"] == "review"
    text = product(shop, "text")
    cards = product(shop)
    rejected(422, stock.save, text, "", ["测试"], False)
    rejected(422, stock.save, cards, "测试", [], False)
    rejected(422, stock.save, text, "文" * 501, [], True)
    apply(stock.save, text, "文" * 500, [], True)
    for bad in ["", "   ", "码" * 121, "多\n行", "换\r行", "零\u200b宽", "另\u2028行"]:
        rejected(422, stock.save, cards, "", ["其他", bad], False)
    for raw in ["Cookie: 演练", "Authorization: Bearer 示例", "appsecret=演练", "ｔｏｋｅｎ：示例"]:
        assert raw not in rejected(422, stock.save, cards, "", [raw], True)
        assert raw not in rejected(422, stock.save, text, raw, [], False)
    rejected(409, stock.save, cards, "", ["重复", " 重复 "], True)
    batch = [f"演练-{i}" for i in range(200)]
    rejected(422, stock.save, cards, "", batch + ["多余"], True)
    assert apply(stock.summary, cards["id"])["available"] == 0
    apply(stock.save, cards, "", batch, True)
    rejected(409, stock.save, cards, "", ["码" * 120, batch[-1]], True)
    assert apply(stock.summary, cards["id"])["available"] == 200
    apply(stock.save, cards, "", ["码" * 120], True)


@pytest.mark.parametrize("same_order", [False, True])
def test_concurrent_last_card_and_rollback(shop, same_order):
    item = product(shop)
    apply(stock.save, item, "", ["最后一张"], True)
    with pytest.raises(RuntimeError):
        with assist._tx(write=True) as conn:
            assert stock.reserve(conn, item, "first", 1, "")["action"] == "deliver"
            raise RuntimeError("模拟事务未提交")
    assert apply(stock.summary, item["id"])["available"] == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(apply, stock.reserve, item, key, 1, "")
                for key in ["first", "first" if same_order else "second"]]
    outcomes = [job.result()["action"] for job in jobs]
    assert sorted(outcomes) == ["deliver", "duplicate" if same_order else "review"]
    assert apply(stock.summary, item["id"])["available"] == 0
