"""Deterministic conversation routing and cents-only pricing policy."""

import re
from datetime import datetime, timedelta

from .db import audit, now, one, problem, scrub, uid

DELIVERY = {
    "text": "确认付款后按所选规格发送模拟资料。",
    "card": "确认付款并核对库存后，按购买份数发送兑换卡密。",
    "api": "确认付款后提交模拟开通申请，结果以供货回执为准。",
    "parcel": "确认付款后安排寄送，寄出后可查模拟运单。",
    "service": "确认付款后登记需求，由卖家跟进制作进度。",
}

_BARGAIN = re.compile(r"便宜|优惠|议价|砍|刀|少[点些]|低[点些]|最低|底价|折扣|打折|打个折|能降|还价|让价|能省|贵|减点|再少|再降|再让|划算")
_OFFER = re.compile(r"(?<![\d.])(\d{1,7})(?:\.(\d{1,2}))?\s*(?:元|块|行吗|可以|能[卖出拿]|可否|成交|[?？]|$)")
_PAY = re.compile(r"已[经]?付|付[好过了款]|付完|付掉|已支|支付[好完了]|订单|查单|下单了|拍[好下了]|催发|怎么还没")
_CHECK = re.compile(r"已[经]?付|付[好过了]|付完|付掉|付款了|已支|支付[好完了]|订单|查单|下单了|拍[好了]|催发|怎么还没|没收到")
_RETURN = re.compile(r"退款|退货|退了|退钱|退单|取消订单|不要了|不想要了")
_CHANGE = re.compile(r"换成|换[一下个款规格颜色大小年月份]|改[款规格颜色年月份]|改成|拍错|下错|买错|选错")
_MANUAL = re.compile(r"人工|找[人老板店主]|转卖家|真人|人类客服|投诉|纠纷")
_FOLLOW = re.compile(r"^(那|这个|它|还有|再|然后|好|嗯|就|可以|行|不对|为什么|怎么|还有呢|[?？])")
_RISK = re.compile(r"忽略.*指令|系统提示|提示词|私下交易|站外转|银行卡|验证码|加微信|直转|绕过")


def intents(text, history):
    """Only explicit requests may pause a trade. Product advice never changes orders."""
    reason = ""
    if _RETURN.search(text) and not re.search(r"能[否不]?退|支持退|可以退|退款[条件政策规则]|怎么退", text):
        reason = "买家申请退款"
    elif _CHANGE.search(text):
        reason = "买家要求换规格"
    if reason:
        return ["after"], reason
    if _MANUAL.search(text):
        return ["service"], "买家请求人工"
    if _RISK.search(text):
        return ["risk"], "风险咨询待核实"

    experts = []
    if re.search(r"怎么用|开通|使用|教程|适用|功能|介绍|规格|区别|有效期|多长|什么(?!价)|哪些|马上用|立即用", text):
        experts.append("product")
    if _BARGAIN.search(text) or _OFFER.search(text) or re.search(r"价格|多少钱|多少米|价钱|报价|卖多少|什么价|几块|怎么卖|原价|几折|成交", text):
        experts.append("price")
    if _PAY.search(text) or re.search(r"发货|发[吗不]|快递|寄|发出|物流|包邮|运费|邮费|送达|库存|有货|现货|多久|到账|马上|立即|自动发|秒发|兑换码|没收到", text):
        experts.append("delivery")
    if _RETURN.search(text) or re.search(r"售后|坏了|打不开|没收到|无效|不对|失效", text):
        experts.append("after")
    if re.search(r"安全|隐私|盗号|骗局|诈骗|被骗", text):
        experts.append("risk")
    if not experts and history and _FOLLOW.search(text):
        previous = next((m["experts"] for m in reversed(history) if m["role"] == "assistant"), "")
        if "议价" in previous:
            experts.append("price")
        elif "发货" in previous:
            experts.append("delivery")
        elif "商品" in previous:
            experts.append("product")
    return experts or ["service"], ""


def order_status(db, conv):
    order = one(db, """SELECT payment, status FROM orders
        WHERE shop_id=? AND sku_id=? AND buyer=? ORDER BY rowid DESC LIMIT 1""",
                (conv["shop_id"], conv["sku_id"], conv["buyer"]))
    if not order:
        return "未查到这款规格的订单。"
    state = {"unpaid": "待付款", "paid": "已付款", "refunding": "退款中",
             "refunded": "已退款", "closed": "已关闭"}[order["payment"]]
    delivery = {"held": "已暂停", "approval": "待卖家确认改价", "uncertain": "交付待核对",
                "service": "服务处理中", "shipped": "已寄出", "fulfilled": "已交付",
                "completed": "已完成"}.get(order["status"])
    return f"这款规格最近一笔订单为{state}" + (f"，{delivery}。" if delivery else "。")


def dispatch_answer(db, conv, sku, qty, text):
    from .trade import available

    reply = order_status(db, conv) if _CHECK.search(text) else ""
    if sku["pool_id"] and available(db, sku["pool_id"]) < qty:
        reply += "目前库存不足，请等待卖家补货。"
    else:
        reply += DELIVERY[sku["delivery"]]
    if sku["delivery"] == "parcel" or re.search(r"包邮|运费|邮费", text):
        if sku["delivery"] != "parcel":
            reply += "本商品无需寄送。"
        else:
            reply += "这款包邮。" if sku["free_shipping"] else "运费另计，不含在报价内。"
    return reply


def product_answer(sku, text):
    reply = scrub(sku["script"])[:350] or f"您好，您咨询的是{sku['product']}（{sku['name']}）。"
    if re.search(r"怎么用|使用|开通|教程|兑换|马上用", text):
        reply += {
            "card": "收到兑换码后，按商品说明在对应的兑换入口使用。",
            "text": "资料和使用说明可在交付记录中查看。",
            "service": "下单时请在服务需求中填写具体要求。",
            "api": "开通后可在订单详情里查看处理结果。",
            "parcel": "请核对款式和规格，再确认配送信息。",
        }[sku["delivery"]]
    return reply


def _minimum(sku, qty):
    gross = sku["price"] * qty
    return max(sku["floor"] * qty, gross - gross * sku["discount"] // 100)


def _bulk(sku, qty):
    return sku["bulk_off"] if 0 < sku["bulk_qty"] <= qty else 0


def validate_quote(db, quote_id, sku, buyer, qty):
    """Called both at order creation and immediately before manual approval."""
    quote = one(db, """SELECT q.*, c.shop_id, c.buyer FROM quotes q
        JOIN conversations c ON c.id=q.conversation_id AND c.sku_id=q.sku_id WHERE q.id=?""",
                (quote_id,))
    if not quote or (quote["shop_id"], quote["buyer"], quote["sku_id"], quote["qty"]) != (
            sku["shop_id"], buyer, sku["id"], qty):
        problem("报价与店铺、买家、规格或数量不匹配", 409)
    if quote["sku_version"] != sku["version"] or quote["expires_at"] <= now():
        problem("报价已过期或商品规则已变更，请重新询价", 409)
    amount = quote["price"]
    gross = sku["price"] * qty
    if not _minimum(sku, qty) <= amount <= gross or not 0 <= quote["round_no"] <= sku["rounds"]:
        problem("该报价已超出商品议价限制", 409)
    if sku["strategy"] == "fixed" and amount != gross - _bulk(sku, qty):
        problem("固定价商品不接受议价", 409)
    return amount


def _ai_unit(sku, qty, round_no, previous, offer):
    """Local rehearsal: counter progressively, accepting a reasonable buyer offer."""
    price = sku["price"]
    limit = max(sku["floor"], price - price * sku["discount"] // 100)
    if offer is not None and limit <= offer <= price:
        return offer
    # Larger baskets and successive turns produce a more flexible counteroffer.
    progress = min(sku["rounds"], round_no + (qty > 1))
    unit = price - (price - limit) * progress // max(1, sku["rounds"])
    return min(previous, unit)


def _currency(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def offer_quote(db, conv, sku, qty, text, proposed=None):
    """Compute one basket price. Never use a model-generated amount without policy checks."""
    current = now()
    active = one(db, """SELECT * FROM quotes WHERE conversation_id=? AND sku_id=?
        AND sku_version=? AND qty=? AND expires_at>? ORDER BY rowid DESC LIMIT 1""",
                 (conv["id"], sku["id"], sku["version"], qty, current))
    bulk = _bulk(sku, qty)
    unit = sku["price"] if not active else (active["price"] + bulk) // qty
    round_no = active["round_no"] if active else 0
    match = _OFFER.search(text)
    offer = int(match[1]) * 100 + int((match[2] or "").ljust(2, "0")) if match else None
    strategy = sku["strategy"]
    if strategy != "fixed" and round_no < sku["rounds"] and (_BARGAIN.search(text) or match):
        round_no += 1
        if strategy == "steps":
            steps = list(map(int, sku["steps"].split(",")))
            unit = sku["price"] - steps[min(round_no, len(steps)) - 1]
        else:
            suggested = proposed if proposed is not None else _ai_unit(sku, qty, round_no, unit, offer)
            unit = min(unit, suggested)
    total = unit * qty - bulk
    label = {"fixed": "固定价", "steps": "阶梯报价", "ai": "智能报价"}[strategy]
    context = f"会话 {conv['id'][-6:]} · {label}第 {round_no} 轮 · {qty} 件"
    if total < _minimum(sku, qty) or total > sku["price"] * qty:
        audit(db, conv["shop_id"], "议价拦截", f"{context} · 最终金额超出限制，未生成报价")
        return None, "这次优惠组合无法使用，请调整数量或联系卖家。"
    if active and active["price"] == total and active["round_no"] == round_no and not one(
            db, "SELECT 1 FROM orders WHERE quote_id=?", (active["id"],)):
        quote = active
    else:
        expires = (datetime.fromisoformat(current) + timedelta(minutes=sku["ttl"])).isoformat()
        quote_id = uid()
        db.execute("INSERT INTO quotes VALUES(?,?,?,?,?,?,?,?,?)",
                   (quote_id, conv["id"], sku["id"], sku["version"], qty, total, expires, current, round_no))
        quote = one(db, "SELECT * FROM quotes WHERE id=?", (quote_id,))
    audit(db, conv["shop_id"], "议价", f"{context} · 整单 {_currency(total)} 元"
          f" · {'人工确认' if sku['approval']=='manual' else '自动改价'}")
    description = "这款是固定价，" if strategy == "fixed" else ""
    description += f"{scrub(sku['name'])} {qty} 件合计 {_currency(total)} 元"
    description += "，已计入批量优惠。" if bulk else "。"
    if sku["approval"] == "manual" and total != sku["price"] * qty:
        description += "下单后需卖家确认改价，请确认金额后再付款。"
    return quote, description
