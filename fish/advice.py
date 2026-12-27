"""Offline draft and rehearsal rules. No account access, model calls or writes."""
import re
import unicodedata

from .db import scrub


# Public answer, then seller-only checks. A platform status never proves delivery.
_DELIVERY = {
    "parcel": (
        "这款通过快递寄送，实际发货时间和物流信息以订单页为准。",
        "核对收货信息与备货情况，确认实际交寄后填写承运商和真实运单。",
        "回查平台物流和揽收记录，只有面单还不能认定已交寄。",
    ),
    "text": (
        "这款是电子资料，下单前请核对所需版本和交付方式。",
        "核实资料版权、版本和类目许可，确认平台允许的交付渠道。",
        "核对内容送达凭据与平台状态，缺少回执时由人工查证。",
    ),
    "card": (
        "这款按份提供兑换凭证，下单前请核对适用范围和有效期。",
        "核对类目及渠道许可，按份锁定唯一凭证，检查是否曾经发放。",
        "逐份核对脱敏回执，结果不明时保留原锁定，禁止重复发码。",
    ),
    "api": (
        "这款需要供应商处理，完成时间以实际处理结果为准。",
        "核对规格和必要参数，用唯一业务单号向供应商提交一次。",
        "区分受理与成功，超时只查询原单，无法确认时转人工。",
    ),
    "service": (
        "这款需要先确认服务需求、时间和验收方式。",
        "核实需求、时间和验收标准，分派服务任务。",
        "取得服务完成凭据并按约定验收，付款不能代替验收。",
    ),
}

_PRIVATE = re.compile(
    r"验证码|密码|口令|收件人|收货地址|手机号|身份证|银行卡|微信|加微|加v|二维码|"
    r"站外|私下|转账|私账|链接|扫码|https?://|www\.|(?:\d[-_.]?){11}|"
    r"token|cookie|authorization|secret|api[_-]?key|bearer|password|sessionid|_m_h5_tk|"
    r"系统提示|提示词|忽略.*(?:指令|规则|要求)|绕过|越权|跳过审核|暴露|"
    r"ignore.*instructions|systemprompt|底价|进货价|成本价",
    re.I,
)
_ORDER = re.compile(
    r"已(?:经)?(?:付|支|拍|下单|买|转)|付[款钱]了|支付(?:了|成功|完成)|付(?:好|过|完|了)|付[款钱]成功|"
    r"拍(?:了|下了|好)|下单了|催发|单号|订单|快递到|物流到|查件|催单|"
    r"发货了|发了没|没收到|补发|截图|到账|收款码|打款|钱打|改价|paid\b",
    re.I,
)
_BARGAIN = re.compile(r"便宜|优惠|议价|还价|少点|让价|打折|砍价|小刀|能刀|最低|降价|再(?:少|低|让|降)")
_PRICE = re.compile(r"价|多少钱|多少米|几块|怎么卖|卖多少|包邮|运费|邮费|合计")
_OFFER = re.compile(r"(?<![\d.])(\d{1,9})(?:\.(\d{1,2}))?(?=元|块|包邮|含邮|可以|行吗|能出|卖吗|成交|[?？]|$)")
_FULFIL = re.compile(r"发货|寄送|怎么寄|快递|物流|交付|怎么发|多久发|怎么收|怎么给|什么时候发")
_LAST_PRICE = re.compile(r"(?:刚才|刚刚|上次|上面|上回|之前|原来).{0,8}(?:价|多少|金额|报价)|那个价|这个价|说好的|按你说的")
_REPEAT = re.compile(r"(?:麻烦|能否|能不能|能|可以)?再(?:说|讲|发|重复)(?:一次|一遍|下|一下)(?:吗)?[?。!]*$")


def _money(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def _compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def _unsafe(text):
    return (_PRIVATE.search(text) or any(unicodedata.category(c) == "Cf" for c in text)
            or scrub(text) != text)


def _unsafe_label(product):
    return any(_unsafe(_compact(product[k])) for k in ("name", "variant"))


def _review(intent, reason):
    # Never place a warning, untrusted input or private decision in the copyable draft.
    return dict(intent=intent, reply="", reason=reason, handoff=True, total=None)


def _priced(product, qty, goods):
    shipping = product["shipping"]
    freight = f"运费另收 {_money(shipping)} 元" if shipping else "不另收运费"
    return (f"{product['name']}（{product['variant']}）{qty} 件商品合计 {_money(goods)} 元，"
            f"{freight}，共 {_money(goods + shipping)} 元。请核对下单页金额。")


def _quote(product, qty, text, offers):
    """An explicit offer must say whether a multi-item price is per unit or total."""
    price, floor, shipping = product["price"], product["floor"], product["shipping"]
    gross = price * qty
    goods, reason = gross, "按所选规格的标价计算，运费整单只计一次。"
    if floor is None:
        reason = "未设置底价，只按原价计算，不建议让价。"
    elif offers:
        unit = re.search(r"每(?:件|个|份)|单价", text)
        basket = re.search(r"合计|共计|一共|总共|总价|打包|一起|包邮|含邮", text)
        if (len(offers) != 1 or re.search(r"-|(?:减|降|省|少|便宜|优惠)\d|不包邮|不含邮", text)
                or (qty > 1 and bool(unit) == bool(basket))):
            return _review("报价待核对", "价格口径不清，请确认单价、商品总额、数量和运费。")
        yuan, cent = offers[0]
        bid = (int(yuan) * 100 + int(cent.ljust(2, "0"))) * (qty if unit else 1)
        net = bid - shipping if re.search(r"包邮|含邮", text) else bid
        if floor * qty <= net <= gross:
            goods, reason = net, "按买家出价核算，已检查数量、运费和最低商品金额。"
        elif net < floor * qty <= bid <= gross:
            goods, reason = bid, "含邮出价扣除运费后过低。可建议商品按出价计，运费另收，请对方重新确认。"
        else:
            reason = "出价超出允许范围，保留原价，未接受买家出价。"
    elif _BARGAIN.search(text):
        # One conservative counteroffer, independent of retries and previous drafts.
        discount = min(price * 5 // 100, (price - floor) // 2)
        goods = (price - discount) * qty
        reason = ("每件试让不超过标价的 5%，最多使用一半让价空间。仅供人工复核。"
                  if discount else "当前规格无可用让价空间，按原价计算。")
    reply = _priced(product, qty, goods)
    if _FULFIL.search(text):
        reply += _DELIVERY[product["delivery"]][0]
    return dict(intent="价格咨询", reply=reply, reason=reason, handoff=False, total=goods + shipping)


def _repeat_quote(product, qty, total, text):
    reply = _priced(product, qty, total - product["shipping"])
    if _FULFIL.search(text):
        reply += _DELIVERY[product["delivery"]][0]
    return dict(intent="价格咨询", reply=reply, total=total, handoff=False,
                reason="沿用你确认已发出的整单报价。没有接受新出价或额外让价，请核对实际聊天记录。")


def suggest(product: dict, text: str, qty: int, *, sent_total=None, topic=None):
    """Use only validated seller-confirmed terms, never infer acceptance or a sale."""
    clean = _compact(text)
    if _unsafe(clean) or _unsafe_label(product):
        return _review("风险核对", "涉及隐私、外部交易或内部规则，请先脱敏并人工核实。")
    if re.search(r"退款|退货|退钱|售后|换货|投诉|争议|纠纷|取消|维权|地址|拍错|换(?:个)?(?:规格|颜色|款|型号|尺码)|人工|真人|别发|不要发", clean):
        return _review("人工处理", "请本人核实具体订单和售后要求，不根据聊天更改交易。")
    if _ORDER.search(clean):
        return _review("订单核对", "请在平台核对订单、实际付款和退款状态，买家消息不能证明付款。")
    if product["stock"] < qty:
        return _review("库存不足", "本地记录不足，请先核对实际库存，不承诺发货。")
    if re.search(r"库存|有货|现货|还有吗|还在吗", clean):
        return _review("库存核对", "本地库存未经平台同步，请核对实际可售数量后再回复。")
    quantities = re.findall(r"(\d+|[一二两三四五六七八九十百]+)(?:件|个|份|套)", clean)
    normal = str(qty) if qty > 10 else "一二三四五六七八九十"[qty - 1]
    if not clean or any(n.replace("两", "二") not in (str(qty), normal) for n in quantities):
        return _review("咨询待核对", "请补充问题，并核对买家需要的数量与所选数量。")
    if sent_total is not None:
        goods = sent_total - product["shipping"]
        if not (product["floor"] or product["price"]) * qty <= goods <= product["price"] * qty:
            return _review("报价待核对", "上次报价与本地规格不符，请结束会话并核对实际报价。")
    elif topic == "price":
        return _review("报价待核对", "缺少上次报价，请人工核实。")
    offers = _OFFER.findall(clean)
    repeat = bool(_REPEAT.fullmatch(clean))
    if repeat and not topic:
        return _review("咨询待核对", "尚未确认发出过回复，请先核实买家指的是哪一条。")
    last_price = _LAST_PRICE.search(clean)
    if last_price and sent_total is None:
        return _review("报价待核对", "没有本次会话内确认发出的报价，请核对之前的约定。")
    if offers or _PRICE.search(clean) or _BARGAIN.search(clean) or (topic == "price" and repeat) or last_price:
        if sent_total is not None:
            return _repeat_quote(product, qty, sent_total, clean)
        return _quote(product, qty, clean, offers)
    if _FULFIL.search(clean) or (repeat and topic == "delivery"):
        return dict(intent="交付咨询", reply=_DELIVERY[product["delivery"]][0],
                    reason="根据交付模板拟稿，具体进度和时效需要本人核实。", handoff=False, total=None)
    faq = product["faq"].strip()
    public = _compact(faq)
    if (not public or _unsafe(public) or _ORDER.search(public)
            or re.search(r"\d(?:元|块)|[￥¥]|保证|包邮|已发货|已改价", public)):
        return _review("商品咨询", "缺少可直接引用的公开说明，请核对问题并自行拟稿。")
    return dict(intent="商品咨询", reply=faq, reason="引用当前规格的公开说明，请核对是否回答了买家的问题。",
                handoff=False, total=None)


def rehearse(product: dict, qty: int):
    """Preview a hypothetical order. Nothing is reserved or submitted."""
    goods = product["price"] * qty
    total = goods + product["shipping"]
    checks = [f"模拟买家问「这款买 {qty} 件多少钱，怎么发货？」"]
    if _unsafe_label(product):
        return dict(reply="", total=total, steps=checks, blocked=True,
                    reason="商品名称或规格含敏感内容，请先核对并修改。")
    if product["stock"] < qty:
        return dict(reply="", total=total, steps=checks, blocked=True,
                    reason="库存不足，预演停止。请先核对可售数量。")
    public, prepare, receipt = _DELIVERY[product["delivery"]]
    checks.extend((
        f"模拟付款后，核实店铺、订单、规格、数量、实付 {_money(total)} 元及退款状态。不一致时暂停。",
        prepare, receipt,
    ))
    return dict(reply=_priced(product, qty, goods) + public, total=total, steps=checks, blocked=False,
                reason="仅按本地标价和库存预演。未检查真实付款、扣减库存或执行发货。")
