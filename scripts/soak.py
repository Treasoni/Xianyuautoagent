"""Offline two-shop rehearsal, e.g. python scripts/soak.py --hours 24.

The FastAPI lifespan (including periodic workers) is restarted on the same
disposable database. There is no option to select a production data directory.
"""

import argparse
import json
import math
import secrets
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fish.db import tx  # noqa: E402
from fish.main import create_app  # noqa: E402


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def post(client, route, **body):
    response = client.post("/api/" + route, json=body)
    check(response.status_code == 200, f"{route}: HTTP {response.status_code}")
    return response.json()


def verify_order(client, order_id, expected_unit=None):
    result = client.get("/api/orders/" + order_id)
    check(result.status_code == 200, "Order missing after payment or restart")
    detail = result.json()
    order = detail["order"]
    check(order["status"] == "fulfilled" and order["payment"] == "paid",
          "Paid order left pending")
    units = detail["units"]
    check(len(units) == 1 and units[0]["status"] == "used", "Expected one delivered unit")
    if expected_unit:
        check(units[0]["id"] == expected_unit, "Replaying a payment replaced its unit")
    return units[0]["id"]


def checkpoint(stats):
    """Inspect persisted outcomes without requesting the entire dashboard history."""
    with tx(False) as conn:
        def count(sql):
            return conn.execute(sql).fetchone()[0]

        total = count("SELECT count(*) FROM orders")
        used = count("SELECT count(*) FROM units WHERE status='used'")
        distinct = count("SELECT count(DISTINCT content) FROM units WHERE status='used'")
        deliveries = count("SELECT count(*) FROM audit_events WHERE kind='发货'")
        bad = count("""SELECT count(*) FROM (
            SELECT order_id FROM audit_events WHERE kind='发货'
            GROUP BY order_id HAVING count(*)>1)""")
        backlog = sum((
            count("SELECT count(*) FROM orders WHERE status<>'fulfilled'"),
            count("SELECT count(*) FROM units WHERE status='reserved'"),
            count("SELECT count(*) FROM chat_receipts WHERE status IN ('running','retry')"),
            count("SELECT count(*) FROM outbox WHERE status IN ('pending','running')"),
        ))
        stats.update(used_units=used, duplicate_deliveries=bad, backlog=backlog,
                     model_requests=count("SELECT count(*) FROM usage"),
                     notification_jobs=count("SELECT count(*) FROM outbox"))
        stats["max_checkpoint_backlog"] = max(stats["max_checkpoint_backlog"], backlog)
        check(total == used == distinct == deliveries == stats["orders"],
              "Orders, delivery events and unique stock units do not match")
        check(not bad and not backlog, "Outstanding tasks or duplicate delivery detected")
        check(not stats["model_requests"] and not stats["notification_jobs"],
              "Unexpected external jobs in local rehearsal")
        check(count("SELECT count(*) FROM messages") == total * 2,
              "Message replay created an extra conversation turn")
        check(count("SELECT count(*) FROM trade_events") == total * 2,
              "Event ledger does not match the submitted payment IDs")
    stats["checkpoints"] += 1


def transaction(client, stats):
    n = stats["orders"]
    shop, sku = ("shop-a", "sku-month") if n % 2 == 0 else ("shop-b", "sku-team")
    with tx(False) as conn:
        available = conn.execute("SELECT count(*) FROM units WHERE pool_id='pool-month' "
                                 "AND status='available'").fetchone()[0]
    if not available:
        post(client, "pools/pool-month/stock", qty=100)
    buyer = "模拟买家" + str((n // 2) % 16)
    message = dict(shop_id=shop, sku_id=sku, buyer=buyer, qty=1,
                   text="月卡可以便宜点吗？怎么发货？", message_id=f"m{n}")
    result = post(client, "sim/messages", **message)
    check(result.get("quote_id") and result["reply"], "Missing offline quote")
    check(post(client, "sim/messages", **message) == result, "Duplicate message changed quote")
    payload = dict(sku_id=sku, buyer=buyer, qty=1, quote_id=result["quote_id"], request_id=f"o{n}")
    order = post(client, "sim/orders", **payload)
    check(order["shop_id"] == shop and order["amount"] == result["price"],
          "Wrong shop or negotiated amount")
    check(post(client, "sim/orders", **payload)["id"] == order["id"], "Duplicate order created")
    payment = dict(order_id=order["id"], type="pay", event_id=f"p{n}")
    post(client, "sim/events", **payment)
    unit = verify_order(client, order["id"])
    post(client, "sim/events", **payment)
    post(client, "sim/events", **(payment | {"event_id": f"replay{n}"}))
    verify_order(client, order["id"], unit)
    stats["orders"] += 1
    stats["shops"][shop] += 1
    stats["payment_replays"] += 2
    return payment, unit


def rehearse(root, duration, stats):
    password = secrets.token_urlsafe(32)
    # Keep a day-long run compact. A short run uses the same path more often.
    interval = 10 if duration >= 3600 else 0.5
    restart_every = min(1800, max(5, duration / 4))
    deadline = time.monotonic() + duration
    next_restart = time.monotonic() + restart_every
    previous = None
    while time.monotonic() < deadline:
        start = time.monotonic()
        with TestClient(create_app(root), base_url="http://127.0.0.1",
                        headers={"X-Requested-With": "fish"}) as client:
            check(client.get("/api/health").json().get("simulation"), "Not a simulation")
            post(client, "login" if previous else "setup", password=password)
            if previous:
                payment, unit = previous
                post(client, "sim/events", **payment)
                verify_order(client, payment["order_id"], unit)
                stats["payment_replays"] += 1
                checkpoint(stats)
                stats["restarts"] += 1
                stats["max_recovery_ms"] = max(stats["max_recovery_ms"],
                                               round((time.monotonic() - start) * 1000))
            while True:
                begin = time.monotonic()
                previous = transaction(client, stats)
                elapsed = time.monotonic() - begin
                stats["slowest_order_ms"] = max(stats["slowest_order_ms"], round(elapsed * 1000))
                until = min(deadline, next_restart)
                wait = min(until - time.monotonic(), interval - elapsed)
                if wait > 0:
                    time.sleep(wait)
                if time.monotonic() >= until:
                    break
            checkpoint(stats)
        next_restart += restart_every


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("--hours", type=float)
    duration.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args()
    seconds = args.seconds if args.hours is None else args.hours * 3600
    if not math.isfinite(seconds) or seconds <= 0:
        parser.error("Duration must be a finite positive number")
    stats = dict(requested_seconds=seconds, orders=0, shops={"shop-a": 0, "shop-b": 0},
                 payment_replays=0, checkpoints=0, restarts=0, max_recovery_ms=0,
                 slowest_order_ms=0, max_checkpoint_backlog=0, passed=False)
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="fish-rehearsal-") as directory:
            rehearse(Path(directory), seconds, stats)
        check(stats["orders"] > 0, "No completed cases")
        stats["passed"] = True
    finally:
        stats["elapsed_seconds"] = round(time.monotonic() - started, 2)
        print(json.dumps(stats, indent=2), flush=True)


if __name__ == "__main__":
    main()
