"""Bounded, local advice for personal reception. No network or order writes."""
import re

from . import advice, duty_rules, live_reply

_SHORT = re.compile(r"大号|中号|小号|加大码|大码|中码|小码|[红橙黄绿青蓝紫黑白灰粉棕]色")
_DIMENSION = re.compile(r"[/|·、,，\s]+")
_NEGATE = re.compile(r"不要|不是|不想|排除|除了|换|改成|别选|或是|还是|对比")
_OTHER_SPEC = re.compile(r"型号|规格|尺码|尺寸|颜色|版本|[\w]{1,10}(?:版|型|码|号|色)|[a-z]+\d+|\d+(?:gb|tb)")
_STOCK = re.compile(r"库存|有货|现货|还有吗|还在吗")
_QUOTE = re.compile(r"价格|报价|多少钱|优惠|便宜|怎么卖|还价|少点|小刀")
CLARIFY = "请问您想了解商品页上的哪种规格？请发一下完整的颜色、尺寸或版本名称。"
STOCK_NOTE = "实际库存请以商品页可选数量为准。"


def quantity(text, fallback):
    """Only accept an unambiguous count; never infer quantity from a price."""
    clean = duty_rules._key(text)
    numbers = duty_rules._QUANTITY.findall(clean)
    if (len(numbers) > 1 or duty_rules._AMBIGUOUS.search(clean)
            or re.search(r"[.负零百\-]\d*件|[.负\-]\d+[套个份]|[各每]要?\d+[件个套份]", clean)):
        raise ValueError
    if not numbers:
        return fallback
    num = numbers[0].replace("两", "二")
    if num.isascii() and num.isdecimal():
        if len(num) > 3 or not 1 <= int(num) <= 100 or num.startswith("0"):
            raise ValueError
        return int(num)
    if len(num) == 1 and num in "一二三四五六七八九十":
        return "一二三四五六七八九十".index(num) + 1
    raise ValueError


def _parts(variant):
    parts = set()
    for word in _DIMENSION.split(variant):
        word = duty_rules._key(word)
        if not word:
            continue
        tags = _SHORT.findall(word)
        if tags and "".join(tags) == word:
            parts.update(tags)
        else:
            parts.add(word)
    return parts


def _names(text, part):
    if part.isascii():
        if part.isnumeric():
            return False
        return re.search(r"(?<![a-z0-9])" + re.escape(part) + r"(?![a-z0-9])", text) is not None
    return len(part) >= 2 and part in text


def match(products, text, previous=""):
    """Use all listing variants, even disabled ones. A partial label is not a SKU."""
    clean = duty_rules._key(text)
    if not products or _NEGATE.search(clean):
        raise ValueError
    labels = {p["id"]: _parts(p["variant"]) for p in products}
    parts = set().union(*labels.values())
    mentioned = {part for part in parts if _names(clean, part)}
    explicit = set(_SHORT.findall(clean))
    if any(not any(tag in part for part in parts) for tag in explicit):
        raise ValueError
    remainder = clean
    for word in sorted(mentioned, key=len, reverse=True):
        remainder = remainder.replace(word, "")
    if _OTHER_SPEC.search(remainder):
        raise ValueError
    if len(products) == 1:
        return products[0]["id"]
    if not mentioned:
        return previous
    candidates = [k for k, words in labels.items() if mentioned <= words]
    # A short label might also be an incomplete reference to a different SKU.
    if len(candidates) == 1 and labels[candidates[0]] == mentioned:
        return candidates[0]
    if not candidates:
        raise ValueError
    return ""


def advise(product, policy, text, qty, history, turns):
    """Route combined questions through the same reviewed public content and pricing guards."""
    if live_reply.risky_question(text) or product["stock"] < qty:
        return {"action": "handoff"}
    stock = bool(_STOCK.search(text))
    clean = _STOCK.sub("", text) if stock else text
    if stock and not clean.strip("。？?！!，, \n"):
        return duty_rules._result(history or {}, "reply", "库存核对", "", STOCK_NOTE)
    result = live_reply.decide(product, policy, clean, qty, history, turns)
    if result["action"] == "handoff" and stock and result.get("intent") == "未匹配":
        if _QUOTE.search(text):
            return result
        return duty_rules._result(history or {}, "reply", "库存核对", "", STOCK_NOTE)
    if result["action"] != "reply":
        return result
    details = []
    if result["intent"] == "价格咨询":
        for library in (policy.keywords, policy._shared):
            word = max((k for k in library if duty_rules._key(k.word) in duty_rules._key(clean)),
                       key=lambda k: len(k.word), default=None)
            if word:
                if word.reply and live_reply._public(word.reply):
                    details.append(word.reply)
                break
    elif result["intent"] in ("关键词", "通用关键词") and advice._FULFIL.search(clean):
        details.append(advice._DELIVERY[product["delivery"]][0])
    if stock:
        details.append(STOCK_NOTE)
    answer = " ".join([result["reply"], *details])
    return dict(result, reply=answer) if live_reply.safe_text(answer) else {"action": "handoff"}
