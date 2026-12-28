"""Account-scoped, explicitly matched fallback replies for desktop and adapters."""
from concurrent.futures import ThreadPoolExecutor
import secrets
import time

from fastapi.testclient import TestClient
import pytest

from fish import assist, duty, duty_match, duty_rules, live_reply


LIBRARY = [
    dict(word="说明", reply="请查看商品详情。"),
    dict(word="使用说明", reply="请查看随附手册。"),
    dict(word="试用", reply=""),
]
POLICY = dict(keywords=[dict(word="材质", reply="棉布。")], welcome="您好。", steps=[200])


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


class Shop:
    def __init__(self, client, name):
        self.client = client
        self.id = ok(client.post("/api/assist/accounts", json=dict(name=name, channel="local")))["id"]
        self.profile = dict(account_id=self.id, account_version=1)
        self.product = ok(client.post("/api/assist/products", json=dict(
            account_id=self.id, name="资料", variant="入门版", delivery="text",
            price=9900, floor=9000, shipping=0, stock=3)))
        self.item = dict(product_id=self.product["id"], version=1)

    def status(self):
        return ok(self.client.get("/api/duty/" + self.id))

    def save(self, keywords=LIBRARY, revision=0, **changes):
        data = self.profile | dict(revision=revision, keywords=keywords) | changes
        return self.client.post("/api/duty/shared", json=data)

    def preview(self, text="使用说明", policy=POLICY, **changes):
        data = self.profile | self.item | dict(qty=1, policy=policy, messages=[text]) | changes
        return self.client.post("/api/duty/preview", json=data)

    def rule(self, revision=0, **changes):
        data = self.profile | self.item | dict(policy=POLICY, sku="demo", revision=revision,
                                                enabled=False, auto_delivery=False) | changes
        return self.client.post("/api/duty/rules", json=data)

    def runtime(self, policy=POLICY):
        active = duty_rules.Policy.model_validate(policy)
        with assist._tx() as conn:
            _, active._shared = duty.shared_keywords(conn, **self.profile)
        return active


@pytest.fixture
def shop(client):
    return Shop(client, "演练店")


def test_persistence_isolation_empty_revision_and_delete(shop, tmp_path):
    other = Shop(shop.client, "另一家")
    assert shop.status()["shared"] == dict(revision=0, stale=False, keywords=[])
    ok(shop.save())
    duty.init(tmp_path)
    assert shop.status()["shared"] == dict(revision=1, stale=False, keywords=LIBRARY)
    assert ok(shop.preview())["reply"] == LIBRARY[1]["reply"]
    assert ok(other.preview())["intent"] == "欢迎语"
    assert other.status()["shared"]["revision"] == 0
    assert shop.save([]).status_code == 409
    ok(shop.save([], revision=1))
    assert ok(shop.preview())["intent"] == "欢迎语"
    assert shop.status()["shared"] == dict(revision=2, stale=False, keywords=[])
    assert shop.save().status_code == 409
    ok(shop.save(revision=2))
    ok(shop.client.post("/api/assist/accounts/" + shop.id + "/remove", json=dict(version=1)))
    with assist._tx() as conn:
        assert duty.shared_keywords(conn, shop.id, 1) == (0, [])


def test_account_edit_requires_explicit_reconfirmation(shop):
    ok(shop.save())
    ok(shop.client.post("/api/assist/accounts", json=dict(id=shop.id, version=1, name="新名称", channel="local")))
    assert shop.save(revision=1).status_code == 409
    assert not shop.runtime()._shared
    shop.profile.update(account_version=2)
    assert shop.status()["shared"] == dict(revision=1, stale=True, keywords=LIBRARY)
    assert not shop.runtime()._shared
    assert ok(shop.preview())["intent"] == "欢迎语"
    ok(shop.save(revision=1))
    assert ok(shop.preview(shared_revision=2))["intent"] == "通用关键词"
    assert shop.preview(shared_revision=1).status_code == 409


@pytest.mark.parametrize("words", [
    [dict(word="Ａ Ｂ", reply=""), dict(word="ab", reply="")],
    [dict(word=" ", reply="")], [dict(word="姓名", reply="")],
    [dict(word="颜色", reply="今天到。")], [dict(word="颜色", reply="保证发货。")],
    [dict(word="颜色", reply="请加微-信")], [dict(word="颜色", reply="原价100元")],
    [dict(word=str(i), reply="") for i in range(21)],
])
def test_no_unsafe_or_ambiguous_library(shop, words):
    assert shop.save(words).status_code == 422
    assert shop.status()["shared"]["revision"] == 0


def test_policy_cannot_inject_or_export_account_rules(shop):
    ok(shop.save())
    for field in ("shared", "_shared"):
        inject = POLICY | {field: LIBRARY}
        assert shop.rule(policy=inject).status_code == 422
        assert shop.preview(policy=inject).status_code == 422
    ok(shop.rule())
    policy = shop.runtime()
    assert policy._shared
    assert policy.model_dump() == shop.status()["rules"][0]["policy"]
    assert not duty_rules.Policy.model_validate_json(policy.model_dump_json())._shared


def test_same_priority_in_live_and_trial_and_no_model_access(shop, monkeypatch):
    ok(shop.save())
    policy = POLICY | dict(model="local", keywords=[dict(word="使用", reply="规格说明。"),
                                                  dict(word="售前", reply="")])
    active = shop.runtime(policy)
    calls = []
    monkeypatch.setattr(duty_match, "select_keyword", lambda model, text, words: calls.append(words))
    for text, action, intent, reply in [
        ("使用说明", "reply", "关键词", "规格说明。"),
        ("售前说明", "silent", "关键词", ""),
        ("说明", "reply", "通用关键词", LIBRARY[0]["reply"]),
        ("试 用", "silent", "通用关键词", ""),
        ("说明，已经付款", "handoff", None, ""),
        ("别-发，说明", "handoff", None, ""),
        ("说明，帮我改一下价格", "handoff", None, ""),
        ("说明，便宜吗", "reply", "价格咨询", None),
    ]:
        for result in (ok(shop.preview(text, policy)), live_reply.decide(shop.product, active, text, 1, None, [])):
            assert result["action"] == action
            if intent:
                assert result["intent"] == intent
            if reply is None:
                assert result["total"] == 9700
            else:
                assert result["reply"] == reply
    assert not calls
    ok(shop.preview("还有其他颜色吗", policy))
    live_reply.decide(shop.product, active, "还有其他颜色吗", 1, None, [])
    assert calls == [["使用", "售前"], ["使用", "售前"]]


def test_concurrent_edits_and_inflight_preview_cannot_overwrite_changes(shop, monkeypatch):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(shop.save, [LIBRARY, LIBRARY[:1]]))
    assert sorted(r.status_code for r in responses) == [200, 409]

    def interrupt(*_):
        ok(shop.save([], revision=1))
        return 0

    monkeypatch.setattr(duty_match, "select_keyword", interrupt)
    assert shop.preview("普通咨询", POLICY | dict(model="local")).status_code == 409
    assert shop.status()["shared"]["revision"] == 2


def test_external_replies_require_fresh_review_without_revoking_delivery(shop, monkeypatch):
    local = TestClient(shop.client.app, client=("127.0.0.1", 1234), headers={"X-Requested-With": "fish"})
    tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
    for index, token in enumerate(tokens):
        monkeypatch.setenv(duty._env(shop.id, index), token)

    def post(path, data=None, payment=False):
        return local.post("/api/bridge/" + shop.id + "/" + path, json=data or {},
                          headers={"Authorization": "Bearer " + tokens[int(payment)]})

    def message(text, event):
        return post("messages", binding | dict(text=text, event_id=event, thread=event, qty=1, sent_at=int(time.time())))

    ok(shop.rule(enabled=True, auto_delivery=True, delivery_text="演练交付资料"))
    binding = ok(post("catalog"))[0]
    ok(shop.save([]))
    assert ok(post("catalog")) == [binding]
    ok(shop.save())
    assert ok(post("catalog")) == []
    assert ok(post("catalog", payment=True)) == [binding]
    assert message("说明", "a").status_code == 409
    assert shop.rule(revision=1, enabled=True, shared_revision=1).status_code == 409
    assert shop.rule(revision=2, enabled=True).status_code == 409
    assert shop.rule(revision=2, enabled=True, shared_revision=0).status_code == 409
    ok(shop.rule(revision=2, enabled=True, shared_revision=1, policy=POLICY | dict(model="local")))
    assert message("说明", "b").status_code == 409
    binding = ok(post("catalog"))[0]
    ok(shop.save(revision=1))
    assert ok(post("catalog")) == [binding]
    assert ok(message("使用说明", "c"))["reply"] == LIBRARY[1]["reply"]
    assert ok(message("试用", "d"))["action"] == "silent"
    assert ok(message("退款说明", "e"))["action"] == "handoff"

    def interrupt(*_):
        ok(shop.save([], revision=1))
        return 0

    monkeypatch.setattr(duty_match, "select_keyword", interrupt)
    assert message("普通咨询", "f").status_code == 409
    assert not ok(post("catalog"))
