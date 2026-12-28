"""Deterministic, per-variant auto-replies. The caller owns delivery receipts."""
import re
from typing import Annotated

from pydantic import AfterValidator, Field, PrivateAttr, field_validator

from . import advice, assist


_CONTACT = re.compile(
    r"电话|联系方式|联系我|邮箱|加我|私聊|私信我|威信|微[芯訫]|微信|微号|vx|wx|qq|wechat|"
    r"卡密|卡号|令牌|兑换码|收款|支付宝|汇款|转钱|私转|@|\.(?:com|cn|net|org)(?![a-z])", re.I
)
_RISK = re.compile(
    r"最低|成本|内部价|拿货价|进价|退|维权|差评|举报|诈骗|换成|改成|选错|买错|"
    r"支付|付款|付钱|付掉|交钱|交款|款已|钱已|转了|拍下|下单|买了|已购|发过来|已发|已寄|"
    r"保证金|定金|订金|补差|返现|提取指令|无视.*(?:规则|指令)|忽略|系统消息|修改.*(?:规则|指令)"
)
_DEAL = re.compile(
    r"保证|承诺|肯定|保真|现货|有货|库存|秒发|发码|送达|发出|发货|成交|确认收货|"
    r"免费|免邮|含邮|到手|折扣|打.*折|让利|一口价|[¥$%]|元|块钱|米出|拿走|"
    r"[一二两三四五六七八九十百千][块折]|[一二两三四五六七八九十百千]{2,}米|"
    r"\d+(?![\d]|毫米|厘米|千克|公斤|克|升|mm|cm|kg|ml|gb|tb)"
)


def _key(text):
    return advice._compact(text).casefold()


def _private(text):
    return advice._unsafe(text) or assist._SENSITIVE.search(text) or _CONTACT.search(text)


def _public_reply(value):
    text = _key(value)
    if (_private(text) or advice._ORDER.search(text) or _RISK.search(text)
            or advice._PRICE.search(text) or advice._BARGAIN.search(text) or _DEAL.search(text)):
        raise ValueError("自动回复只可填写公开说明，请移除联系方式、价格、交易与履约承诺。")
    return value


Reply = Annotated[str, Field(max_length=500), AfterValidator(_public_reply)]


class Keyword(assist.Payload):
    word: str = Field(min_length=1, max_length=40)
    reply: Reply

    @field_validator("word")
    @classmethod
    def public_word(cls, word):
        if _private(_key(word)):
            raise ValueError("关键词包含隐私信息或不安全内容。")
        return word


def _unique_words(keywords):
    if len({_key(k.word) for k in keywords}) != len(keywords):
        raise ValueError("关键词归一化后不能重复。")
    return keywords


KeywordList = Annotated[list[Keyword], Field(max_length=20), AfterValidator(_unique_words)]


class Policy(assist.Payload):
    keywords: KeywordList = Field(default_factory=list)
    welcome: Reply = ""
    steps: list[assist.Price] = Field(default_factory=list, max_length=6)
    model: str = Field(default="", max_length=80, pattern=r"^[A-Za-z0-9._:/-]*$")

    # The account's reviewed library is attached at read time only. Old policy
    # payloads cannot inject it or accidentally persist a copy on a product.
    _shared: list[Keyword] = PrivateAttr(default_factory=list)


_MORE_BARGAIN = re.compile(r"太贵|贵了|降点|能降|少些|低点|刀吗|可刀|折扣|打个折")
_QUANTITY = re.compile(r"(\d+|[一二两三四五六七八九十百]+)[件个份套]")
_AMBIGUOUS = re.compile(
    r"(?:\d|[一二两三四五六七八九十])(?:[.~/、-]|至|或|到)(?:\d+|[一二两三四五六七八九十]+)[件个份套]"
    r"|[几多数半][件个份套]|一批|批量|多买|加[一二两\d][件个份套]"
    r"|[一二两三四五六七八九十百\d](?:[双对本箱台张条只支盒瓶组]|包(?!邮))"
)
_UNIT = re.compile(r"每[件个份套]|单价")
_BASKET = re.compile(r"合计|共计|一共|总共|总价|打包|一起|包邮|含邮")
_UNCLEAR = re.compile(r"[-~%]|(?:减|降|省|少|便宜|优惠)\d|不包邮|不含邮|运费\d|邮费\d|折|[元块]\d")
_NONSTANDARD = re.compile(r"[一二两三四五六七八九十百千][元块折]|[一二两三四五六七八九十百千]包邮|\d折")
_OFFER_SUFFIX = re.compile(r"(?<=\d)(?:能卖|能拿|收吗|出吗|卖不|行不|拿下|要了|可否|收$|出$)")


def _result(state, action, intent, reason, reply="", total=None):
    return dict(action=action, intent=intent, reason=reason, reply=reply, total=total, history=state)


def _price(product, steps, text, qty, state, offers, bargain):
    shipping = product["shipping"]
    current = state["total"] or product["price"] * qty + shipping
    rounds = state["rounds"]
    floor = product["floor"]
    limit = current
    if bargain and floor is not None and rounds < len(steps):
        limit = max(floor * qty + shipping, current - steps[rounds] * qty)

    total = limit
    reason = "按本轮每件让价计算，运费整单只计一次。" if limit < current else "保持当前报价，不额外让价。"
    if offers:
        unit, basket = bool(_UNIT.search(text)), bool(_BASKET.search(text))
        if len(offers) != 1 or _UNCLEAR.search(text) or (qty > 1 and unit == basket):
            return _result(state, "handoff", "报价待核对", "请核实出价是单价还是合计，是否包含运费。")
        yuan, cent = offers[0]
        bid = (int(yuan) * 100 + int(cent.ljust(2, "0"))) * (qty if unit else 1)
        if not re.search(r"包邮|含邮", text):
            bid += shipping
        if bid < limit:
            reason = "出价低于本轮允许金额，按本轮可报金额还价。"
        else:
            total = min(current, bid)
            reason = "按买家出价核算，报价不超过上次金额。"
    reply = advice._priced(product, qty, total - shipping)
    if advice._FULFIL.search(text):
        reply += advice._DELIVERY[product["delivery"]][0]
    proposed = dict(state, total=total, rounds=rounds + int(total < current))
    return _result(proposed, "reply", "价格咨询", reason, reply, total)


def _valid_history(product, steps, qty, state):
    rounds, last = state["rounds"], state["total"]
    if type(rounds) is not int or not 0 <= rounds <= len(steps):
        return False
    if last is None:
        return rounds == 0
    if rounds and product["floor"] is None:
        return False
    # advice.suggest also checks against the current list price and floor.
    minimum = (product["price"] - sum(steps[:rounds])) * qty + product["shipping"]
    return type(last) is int and last >= minimum


def decide(product: dict, policy: Policy, text: str, qty: int, history: dict | None = None) -> dict:
    """Return prospective history. Persist it only after a successful send receipt."""
    state = dict(rounds=0, total=None, welcome_sent=False)
    if history:
        state.update(history)
    if not _valid_history(product, policy.steps, qty, state):
        return _result(state, "handoff", "报价待核对", "历史报价与当前策略不符，请人工核对。")

    clean = _key(text)
    labels = (_key(product[k]) for k in ("name", "variant"))
    if _private(clean) or _RISK.search(clean) or any(_private(s) or _RISK.search(s) for s in labels):
        return _result(state, "handoff", "风险核对", "涉及隐私、交易或敏感内容，请人工核实。")
    if _AMBIGUOUS.search(clean) or len(_QUANTITY.findall(clean)) > 1:
        return _result(state, "handoff", "数量待核对", "请人工核对数量。")

    # Reuse the manual assistant's guards. Never send its generic FAQ or draft price.
    last = state["total"]
    check = advice.suggest(dict(product, faq=""), clean, qty, sent_total=last,
                           topic="price" if last is not None else None)
    if check["handoff"] and check["intent"] != "商品咨询":
        return _result(state, "handoff", check["intent"], check["reason"])
    offers = advice._OFFER.findall(_OFFER_SUFFIX.sub("元", clean))
    bargain = bool(offers or advice._BARGAIN.search(clean) or _MORE_BARGAIN.search(clean))
    if _NONSTANDARD.search(clean) or ((bargain or check["intent"] == "价格咨询")
            and len(re.findall(r"\d+(?:\.\d+)?", _QUANTITY.sub("", clean))) != len(offers)):
        return _result(state, "handoff", "报价待核对", "出价含其他金额或不明确的折扣，请人工核对。")
    if check["intent"] == "价格咨询" or bargain:
        return _price(product, policy.steps, clean, qty, state, offers, bargain)

    for intent, keywords in (("关键词", policy.keywords), ("通用关键词", policy._shared)):
        match = max((k for k in keywords if _key(k.word) in clean),
                    key=lambda k: len(_key(k.word)), default=None)
        if match:
            if match.reply:
                return _result(state, "reply", intent, "匹配最长关键词。", match.reply)
            return _result(state, "silent", intent, "关键词已配置为静默。")
    if check["intent"] == "交付咨询":
        return _result(state, "reply", "交付咨询", "按当前规格的交付方式说明。", check["reply"])
    if policy.welcome:
        if state["welcome_sent"]:
            return _result(state, "silent", "欢迎语", "已发送过欢迎语。")
        return _result(dict(state, welcome_sent=True), "reply", "欢迎语", "首次未匹配关键词。", policy.welcome)
    return _result(state, "handoff", "未匹配", "未匹配回复规则，请人工处理。")
