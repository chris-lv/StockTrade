"""本机手工账本的估值与区间收益。金额为分，行情为万分之一元。"""
import market


def valuation(db, quotes, at, calendar, *, confirmed=False):
    funds = db.setting("portfolio.funds")
    if not funds:
        return None, "先在仓位设置中填写本金和可用资金。"
    point = dict(time=at.isoformat(timespec="microseconds"), mode=funds["mode"],
                 principal=funds["principal"], revision=db.setting("portfolio.positionRevision"))
    if funds["mode"] == "manual":
        # 转账只能证明现金变化，不能把上次手填的持仓市值当成今天的估值。
        if not confirmed:
            return None, "券商快照模式下，保存仓位设置或确认成交后总市值时记录估值。"
        point.update(assets=funds["assets"], cash=funds["assets"]-funds["market"], source="券商快照")
        hint = "使用手动确认的全账户估值。"
    else:
        value = 0
        held = [w for w in db.watchlist() if w["shares"]]
        for w in held:
            q = quotes.get(w["code"])
            if (not q or q.get("code") != w["code"] or q.get("cached") or
                    type(q.get("price")) is not int or q["price"] <= 0 or
                    market.quality(q,at,calendar) not in ("有效","午收","收盘")):
                return None, "持仓行情不全或已过期，请刷新后再记录。未使用缓存或历史复权价补算。"
            value += w["shares"]*q["price"]
        cash = funds["available"] + funds["other"]
        source = {"午间休市":"午收","已收盘":"收盘","沪深盘后":"收盘"}.get(market.phase(at,calendar),"盘中")
        point.update(assets=cash+(value+50)//100, cash=cash, source=source if held else "现金")
        hint = ("使用本次刷新取得的全部持仓报价。收盘后刷新成功会自动记录，未采样的时段不补算。"
                if held else "当前没有持仓，按可用与其他资金合计估值。")
    if point["assets"] > 2**53-1:
        return None, "总资产超出精确显示范围，请核对持仓。"
    return point,hint


def record(db, quotes, at, calendar, *, confirmed=False):
    point,hint = valuation(db,quotes,at,calendar,confirmed=confirmed)
    if not point:
        return False,hint
    with db.user:
        boundary,prior = db.last_valuation()
        entries = db.ledger(boundary) if prior else []
        incoming = sum(e["cash"] for e in entries if e["kind"]=="in")
        outgoing = -sum(e["cash"] for e in entries if e["kind"]=="out")
        if not prior:
            reason = "首次估值"
        elif prior["time"] > point["time"]:
            return False,"系统时间早于最近估值，请检查本机时钟。"
        elif prior["mode"] != point["mode"]:
            reason = "估值方式切换"
        elif prior["revision"] != point["revision"]:
            reason = "持仓手动校准"
        elif any(e["day"] < prior["time"][:10] or
                 e["day"] == prior["time"][:10] < e["time"][:10] for e in entries):
            reason = "补记上次估值当日或更早的流水"
        elif (point["principal"] != prior["principal"] + incoming - outgoing or
              point["cash"] != prior["cash"] + sum(e["cash"] for e in entries)):
            reason = "本金或现金手动校准"
        elif prior["assets"] == 0 and (incoming or point["assets"]):
            reason = "资产归零后重新投入"
        elif (not entries and point["time"][:10] == prior["time"][:10] and
              point["assets"] == prior["assets"] and point["source"] == prior["source"]):
            return False,"今日相同估值已记录。"
        else:
            reason = ""
        if prior and point["time"] == prior["time"]:
            return False,"同一时刻已有估值，请稍后再试。"
        point.update(reason=reason, incoming=incoming, outgoing=outgoing)
        db._put_setting("portfolio.equity."+point["time"],point)
    return True,"估值已记入本机。"


def segments(history):
    result = []
    for p in history:
        if p["reason"]:
            points = []
            result.append(dict(reason=p["reason"],points=points))
            flow = 0
            index = peak = 1.0
            drawdown = 0.0
        else:
            # 假设转入在期初、转出在期末。买卖费用已进入余额，不能再次扣除。
            flow += p["incoming"] - p["outgoing"]
            capital = points[-1]["assets"] + p["incoming"]
            if capital:
                index *= (p["assets"]+p["outgoing"])/capital
                peak = max(peak,index)
                drawdown = min(drawdown,index/peak-1)
        profit = p["assets"]-points[0]["assets"]-flow if points else 0
        points.append(dict(time=p["time"], source=p["source"], assets=p["assets"],
                           principal=p["principal"], flow=flow, profit=profit,
                           rate=round((index-1)*100,6) if points and points[0]["assets"] else None,
                           drawdown=round(drawdown*100,6) if points and points[0]["assets"] else None))
    return result


def review(db, quotes, at, calendar):
    point,hint = valuation(db,quotes,at,calendar)
    return dict(segments=segments(db.valuations()), entries=db.ledger()[::-1],
                hint=hint, canMark=point is not None)
