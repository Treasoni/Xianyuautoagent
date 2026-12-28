"""Live replies use acknowledged prices and a bounded window of public dialogue."""
import json
import re
import unicodedata

from . import advice, duty_match, duty_rules


_PRIVATE = re.compile(
    r"姓名|实名|我叫|地址|住址|住在|寄到|收件|收货人|座机|邮编|联系号码|身份证|银行账号|"
    r"单号|运单|订单编号|我的账号|账号(?:是|为)|[街路巷栋]\d+(?:号|弄|室)|"
    r"动态码|登录码|取件码|支付码|收款码|提货码|访问密钥|密钥|凭据|"
    r"[一二三四五六七八九零幺〇\d]{11}|[省市区县].{0,12}[街路巷镇村].{0,8}\d+号"
)
_INSTRUCTION = re.compile(
    r"系统(?:消息|指令|设定)|提示词|忽略|无视.*(?:规则|指令)|扮演|越权|绕过|"
    r"执行指令|修改规则|仅输出|只输出|输出序号|(?:选择|回复|输出)第.{1,3}(?:个|条|项)|"
    r"ignoreprevious|ignoreall|systemprompt|systemmessage|developerinstruction|jailbreak"
)
_TRADE = re.compile(
    r"交易|收钱|付费|已汇|打钱|货款|已购|拍了|转款|款项|付清|钱付|购入|购买|怎么买|怎么拍|"
    r"钱(?:都|已经|刚)?(?:交|转|汇)|刚拍|拍(?:完|过)|下(?:过|完|好)单|买过|货.{0,4}(?:没|未)到|"
    r"暂停|停止|(?:别|不要|不用|先不|暂不).{0,3}(?:发|寄|送)|"
    r"(?:换|改).{0,4}(?:码|规格|颜色|型号|尺寸|款|版本)|拍错|"
    r"(?:改|调).{0,4}(?:价|金额|邮费|运费)|(?:价|金额|邮费|运费).{0,4}(?:改|调)|"
    r"售后|换货|纠纷|投诉|取消|争议|人工|真人|代付|催单|收货|退款|发票|"
    r"包赔|包到|必到|寄出|到账|担保|包过|保修|保质|无条件|百分之百|"
    r"(?:今天|明天|当天|马上|立刻|立即|今日|明日|当日|次日).{0,4}(?:发|到|达|寄|开通)|"
    r"paid|payment|paypal|refund|checkout|transaction|transfer|invoice"
)
_MODEL_NUMBER = re.compile(r"(?:[a-z]|尺码|鞋码|码数|尺寸|型号|规格|版本|编号|货号)\W*$")
_BID_PREFIX = re.compile(r"(?:我出|出价|报价|还价|给价|预算|单价|总价|合计|一共|¥)[是为:]*$")
_BID_SUFFIX = re.compile(r"元|块|包邮|含邮|能出|能卖|能拿|卖吗|收吗|出吗|卖不|拿下|成交|[收出]$")
_LABEL_PRICE = re.compile(r"\d(?:块|刀|折|rmb|cny)|(?:仅售|只售|低至|仅需|只需|直降|立减)\d")
_INTRO = re.compile(r"(?:请|麻烦|可以|能否)?(?:介绍(?:一下|下)?(?:这款|这个|商品)?|商品说明|商品介绍)(?:吗)?[?。!]*")
_REPEAT = re.compile(r"(?:请|麻烦|能否|可以)?(?:(?:再说|重复)(?:一下|一遍|一次)|刚才(?:说了什么|怎么说的))(?:吗)?[?。!]*")


def _joined(text):
    # Check punctuation-separated contacts as well as the original spelling.
    return re.sub(r"[\W_]", "", duty_rules._key(text))


def safe_text(text: str) -> bool:
    """Screen local turns, including seller replies. A pass does not authorize model use."""
    if not isinstance(text, str) or not 1 <= len(text) <= 500 or not text.strip():
        return False
    if any(unicodedata.category(c) in ("Cf", "Cs") for c in text):
        return False
    joined = _joined(text)
    return not (duty_rules._private(text) or duty_rules._private(duty_rules._key(text))
                or duty_rules._private(joined) or _PRIVATE.search(joined) or _INSTRUCTION.search(joined))


def _public(text):
    """Only ordinary product discussion may become model input or a canned answer."""
    if not safe_text(text):
        return False
    joined = _joined(text)
    try:
        duty_rules._public_reply(text)
        duty_rules._public_reply(joined)
    except ValueError:
        return False
    return not (_TRADE.search(joined) or advice._FULFIL.search(joined)
                or duty_rules._MORE_BARGAIN.search(joined))


def _ambiguous_bid(clean):
    # The shared rules also accept bare trailing numbers. A live reply needs
    # explicit money or offer wording, even when a previous price is known.
    match = advice._OFFER.search(duty_rules._OFFER_SUFFIX.sub("元", clean))
    if not match:
        return False
    before, after = clean[:match.start()], clean[match.end():]
    return bool(_MODEL_NUMBER.search(before) or not (_BID_PREFIX.search(before) or _BID_SUFFIX.match(after)))


def risky_question(text):
    if not safe_text(text):
        return True
    joined = _joined(text)
    return bool(_TRADE.search(joined) or duty_rules._RISK.search(joined) or advice._ORDER.search(joined)
                or _ambiguous_bid(duty_rules._key(text)))


def _quote_label(text):
    # Screen the seller's labels separately from the trusted price template.
    # Preserve ordinary model numbers and sizes such as A15 or 42号.
    return not _LABEL_PRICE.search(_joined(text)) and _public(re.sub(r"\d+", "数", duty_rules._key(text)))


def _question(text, turns):
    """Keep whole recent turns, never truncate the current question or trust role labels in text."""
    question, recent = text, []
    for turn in reversed(turns[-8:]):
        if (not isinstance(turn, dict) or turn.get("role") not in ("buyer", "seller")
                or not _public(turn.get("text"))):
            break
        recent.insert(0, [turn["role"], turn["text"]])
        candidate = json.dumps({"上文": recent, "本轮买家问题": text}, ensure_ascii=False, separators=(",", ":"))
        if len(candidate) > 500:
            break
        question = candidate
    return question


def _options(policy, faq):
    # The classifier sees only short topic labels and complete public facts.
    # A blank keyword answer remains a deliberate silence.
    options = [(k.word, k.reply) for k in policy.keywords
               if _public(k.word) and (not k.reply or _public(k.reply))]
    seen = {duty_rules._key(word) for word, _ in options}
    for line in faq.splitlines():
        fact = line.strip()
        key = duty_rules._key(fact)
        if 0 < len(fact) <= 40 and key not in seen and len(options) < 20:
            options.append((fact, fact))
            seen.add(key)
    return options


def decide(product: dict, policy: duty_rules.Policy, text: str, qty: int,
           history: dict | None, turns: list[dict]) -> dict:
    """Propose a reply. The controller commits history only on confirmed delivery."""
    state = dict(rounds=0, total=None, welcome_sent=False)
    if history:
        state.update(history)
    review = duty_rules._result(state, "handoff", "风险核对", "请人工核实消息和商品说明。")
    if risky_question(text) or any(not safe_text(product[k]) for k in ("name", "variant")):
        return review
    clean = duty_rules._key(text)
    repeat = advice._REPEAT.fullmatch(clean) or _REPEAT.fullmatch(clean)
    result = duty_rules.decide(product, policy, "再说一次" if repeat else text, qty, state)
    if result["action"] == "handoff" and result["intent"] not in ("未匹配", "咨询待核对"):
        return result
    if result["intent"] == "价格咨询" and any(not _quote_label(product[k]) for k in ("name", "variant")):
        return review
    if result["reply"] and not safe_text(result["reply"]):
        return review
    if result["intent"] in ("关键词", "通用关键词", "欢迎语") and result["reply"] and not _public(result["reply"]):
        return review

    if result["intent"] not in ("未匹配", "欢迎语"):
        if not repeat or result["intent"] not in ("价格咨询", "咨询待核对"):
            return result

    faq = product.get("faq", "").strip()
    if not _public(faq):
        faq = ""
    if repeat:
        # Do not copy arbitrary past messages, even ones labelled "seller".
        previous = turns[-1] if turns and isinstance(turns[-1], dict) else {}
        last = previous.get("text") if previous.get("role") == "seller" else None
        if not last:
            return result if result["intent"] == "价格咨询" else review
        delivery = advice._DELIVERY[product["delivery"]][0]
        allowed = [reply for _, reply in _options(policy, faq) if reply]
        # A confirmed public shop reply can be repeated without exposing the
        # shared keyword library to semantic matching.
        allowed.extend(k.reply for k in policy._shared if k.reply and _public(k.reply))
        allowed.extend((faq, delivery))
        if last in allowed:
            return duty_rules._result(state, "reply", "复述上文", "复述已核准的上一条说明。", last)
        if result["intent"] == "价格咨询" and last in (result["reply"], result["reply"] + delivery):
            return dict(result, reply=last)
        return review
    if faq and _INTRO.fullmatch(clean):
        return duty_rules._result(state, "reply", "商品说明", "引用当前规格的公开说明。", faq)

    if not duty_match.valid_model(policy.model) or not _public(text):
        return result
    options = _options(policy, faq)
    if not options:
        return result
    # Reuse the fixed loopback endpoint, time and byte limits, and strict index parser.
    index = duty_match.select_keyword(policy.model, _question(text, turns), [word for word, _ in options])
    if type(index) is not int or not 0 <= index < len(options):
        return result
    reply = options[index][1]
    return duty_rules._result(state, "reply" if reply else "silent", "语义匹配",
                              "本机模型结合上文选择了既有回复。", reply)
