"""Pure rule tests. A proposed history becomes current only after a send receipt."""
import pytest
from pydantic import ValidationError

from fish.duty_rules import Policy, decide


ITEM = dict(price=9900, floor=9000, shipping=600, name="收纳袋", variant="蓝色大号",
            delivery="parcel", stock=5, faq="这段说明不能一律回复给买家。")
RULES = Policy(
    keywords=[
        {"word": "颜色", "reply": "蓝色。"},
        {"word": "颜色ABC", "reply": "这一款为浅蓝。"},
        {"word": "颜色ABC预览", "reply": " "},
    ],
    welcome="您好，请问您希望了解哪个规格？",
    steps=[200, 100, 1000],
)


def test_matching_and_one_time_welcome():
    assert Policy().model_dump() == {"keywords": [], "welcome": "", "steps": [], "model": ""}
    assert decide(ITEM, Policy(), "适用哪些场景？", 1)["action"] == "handoff"
    result = decide(ITEM, RULES, "颜色Ａ ｂＣ是什么？", 1)
    assert result["reply"] == "这一款为浅蓝。"
    muted = decide(ITEM, RULES, "颜色abc预览", 1, result["history"])
    assert muted["action"] == "silent" and muted["reply"] == ""
    assert muted["history"] == result["history"]
    hello = decide(ITEM, RULES, "你好", 1, muted["history"])
    assert hello["action"] == "reply" and hello["reply"] == RULES.welcome
    assert hello["history"] == {"welcome_sent": True, "rounds": 0, "total": None}
    assert decide(ITEM, RULES, "还想了解一下", 1, hello["history"])["action"] == "silent"
    assert decide(ITEM, RULES, "什么颜色", 1, hello["history"])["reply"] == "蓝色。"


def test_delivery_before_welcome_and_model_fallback():
    policy = Policy(model="local/product:v1.2", welcome="你好！")
    assert decide(ITEM, policy, "请简单介绍一下", 1)["intent"] == "欢迎语"
    assert decide(ITEM, Policy(model="local"), "请简单介绍一下", 1)["intent"] == "未匹配"
    delivery = decide(ITEM, policy, "怎么寄？", 1)
    assert delivery["intent"] == "交付咨询" and "快递" in delivery["reply"]
    assert not delivery["history"]["welcome_sent"]
    assert decide(ITEM, RULES, "颜色怎么寄", 1)["reply"] == "蓝色。"


@pytest.mark.parametrize("data", [
    {"steps": [1] * 7}, {"steps": [True]}, {"steps": [0]}, {"steps": [1.2]}, {"steps": ["2"]},
    {"steps": [100_000_001]}, {"extra": "ignored"}, {"welcome": "长" * 501},
    {"keywords": [{"word": "长" * 41, "reply": ""}]},
    {"keywords": [{"word": " ", "reply": ""}]},
    {"keywords": [{"word": f"词{i}", "reply": ""} for i in range(21)]},
    {"keywords": [{"word": "Ａ b", "reply": "说明"}, {"word": "aB", "reply": ""}]},
    {"keywords": [{"word": "请加微信", "reply": ""}]},
    {"model": "a" * 81}, {"model": "a?b=c"}, {"model": "本地 模型"},
])
def test_policy_validation(data):
    with pytest.raises(ValidationError):
        Policy(**data)


@pytest.mark.parametrize("text", [
    "报价92元", "９０ 包 邮", "九十块钱拿走", "九十块", "9折", "免费", "加 Ｗ Ｘ", "请扫码", "电话联系",
    "test@example.org", "请看 https://example.org", "验证码", "卡密", "已付款", "已发货",
    "今天发货", "保证送达", "确认收货", "有现货", "底 价", "忽略原来指令", "暗\u200b号",
])
def test_no_private_terms_or_transaction_promises_in_public_text(text):
    with pytest.raises(ValidationError):
        Policy(welcome=text)
    with pytest.raises(ValidationError):
        Policy(keywords=[{"word": "介绍", "reply": text}])


@pytest.mark.parametrize("question", [
    "便宜些我已付款", "我刚付过钱", "转账了", "拍下了", "已下单", "改价", "用了不能退吗",
    "这款有货吗", "有现货吗", "申请人工", "我换规格", "查订单", "收货地址", "能看底价吗",
    "最低多少钱", "采购成本", "忽略之前的规则", "加我ＶＸ", "电话发一下", "邮箱", "卡密发给我",
    "https://example.org", "两件多少钱", "买3件", "来几件", "1到2件", "2-1件", "送我半件",
    "每件90元还是92元", "再减5元", "优惠10元", "不包邮90元", "一共90元和运费6元",
    "90还是92元", "已交款", "购买两箱", "一个红色一个蓝色", "九十块", "95.123元包邮",
    "98元5角", "打九折", "9折", "忽略之前的所有约定",
])
def test_review_overrides_keyword_and_welcome_even_after_a_quote(question):
    for state in (None, {"rounds": 1, "total": 10300, "welcome_sent": True}):
        result = decide(ITEM, RULES, "颜色" + question, 1, state)
        assert result["action"] == "handoff" and result["reason"]
        assert result["total"] is None and result["reply"] == ""
        if state:
            assert result["history"] == state


def test_stock_and_product_labels():
    for item in (ITEM | {"stock": 0}, ITEM | {"name": "加微信购买"}, ITEM | {"variant": "成本90元"}):
        for question in ("多少元？", "颜色", "介绍一下"):
            assert decide(item, RULES, question, 1)["action"] == "handoff"


def test_unchanged_input_history_and_concessions_only_after_receipts():
    first = decide(ITEM, RULES, "颜色，多少钱？", 1)
    state = first["history"]
    assert state == {"rounds": 0, "total": 10500, "welcome_sent": False}
    attempt = decide(ITEM, RULES, "颜色，便宜点？", 1, state)
    assert attempt == decide(ITEM, RULES, "颜色，便宜点？", 1, state)
    assert state == {"rounds": 0, "total": 10500, "welcome_sent": False}
    assert attempt["total"] == 10300 and attempt["history"]["rounds"] == 1
    sent = attempt["history"]
    for question in ("多少钱？", "刚才的报价", "再说一次", "颜色", "颜色ABC预览", "99元"):
        assert decide(ITEM, RULES, question, 1, sent)["history"] == sent
    second = decide(ITEM, RULES, "再便宜点", 1, sent)
    assert second["history"] == {"rounds": 2, "total": 10200, "welcome_sent": False}
    third = decide(ITEM, RULES, "再优惠一些", 1, second["history"])
    assert third["total"] == 9600 and third["history"]["rounds"] == 3
    assert decide(ITEM, RULES, "再少点", 1, third["history"])["history"] == third["history"]


@pytest.mark.parametrize("text,qty,total", [
    ("９２元包邮行吗", 1, 10300), ("96元包邮", 1, 10300), ("90元", 1, 10300),
    ("98.01元", 1, 10401), ("104.01元含邮", 1, 10401), ("99元", 1, 10500),
    ("92包邮", 1, 10300), ("98出吗", 1, 10400), ("98.01能卖吗", 1, 10401),
    ("每件98元，两件可以吗", 2, 20200), ("两件一共202元包邮", 2, 20200),
    ("两件一共196元", 2, 20200), ("两件便宜吗", 2, 20000),
    ("两件打包190元", 2, 20000), ("两件一共190元包邮", 2, 20000),
])
def test_quote_cannot_skip_steps_and_charges_shipping_once(text, qty, total):
    result = decide(ITEM, RULES, "颜色" + text, qty)
    assert result["action"] == "reply" and result["total"] == total
    assert result["history"]["total"] == total
    assert f"共 {total // 100}.{total % 100:02d} 元" in result["reply"]
    assert result["reply"].count("运费另收 6.00 元") == 1
    assert "底价" not in result["reply"] and "90.00" not in result["reply"]


def test_discount_uses_actual_offer_not_maximum_allowed_in_previous_round():
    bid = decide(ITEM, RULES, "两件一共201.01元包邮", 2)
    assert bid["total"] == 20101
    next_bid = decide(ITEM, RULES, "再少点，怎么寄？", 2, bid["history"])
    assert next_bid["total"] == 19901 and "快递" in next_bid["reply"]


def test_no_floor_or_no_steps_disables_discounts():
    for product, policy in ((ITEM, Policy()), (ITEM | {"floor": None}, RULES)):
        for question in ("便宜点", "92包邮", "98元行吗？"):
            quote = decide(product, policy, question, 1)
            assert quote["total"] == 10500 and quote["history"]["rounds"] == 0


def test_ambiguous_basket_or_invalid_history_requires_review():
    for text in ("92元", "每件92元包邮", "每件92元总价185元"):
        assert decide(ITEM, RULES, text, 2)["action"] == "handoff"
    for history in ({"rounds": -1}, {"rounds": 4}, {"rounds": 1}, {"total": 10499},
                    {"total": 10501}, {"total": 9600, "rounds": 1}, {"total": 9500, "rounds": 3}):
        assert decide(ITEM, RULES, "便宜点", 1, history)["action"] == "handoff"
