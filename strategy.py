"""观察样本、虚拟账本及日线策略。三个路径都不向持仓、券商或交易接口写入。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal

import market
import reports
from research import completed
from storage import amount


def candidates(db):
    # 只认盯盘模块留下的实际提醒。日线高低点不能证明分钟量价曾同时满足。
    records = []
    for study in db.recent_studies():
        events = db.study_events(study["id"])
        for row in study["items"]:
            c = row["code"]
            label,when = events.get(c,("",""))
            buy = row["side"]=="buy"
            triggered = buy and label=="量价满足 · 人工复核" and row.get("qty",0)>0
            records.append(dict(row, id=f'p{study["id"]}.{c}',source="本地计划",title=study["title"],
                                created=study["created"],window=f'{study["day"]} {study["start"]}–{study["end"]}',
                                when=when,view="看多" if triggered else "观察",status=label or (
                                    "无触发记录" if buy else "持仓观察")))
    for report in db.research_log():
        for row in report["items"]:
            records.append(dict(row,id=report["id"]+"."+row["code"],created=report["created"],
                                title=report["title"],source=report["source"],when=report["created"],
                                status="模型判断",side="ai"))
    # 同一模型同日对同一标的只计首次明确方向，反复追问不增加样本。
    seen = set()
    for item in sorted(records,key=lambda x:(x["created"],x["id"])):
        item["eligible"] = item["view"] in ("看多","看空")
        if item["eligible"]:
            signature = (item["source"],item["when"][:10],item["code"])
            if signature in seen:
                item.update(eligible=False,status="同日重复")
            seen.add(signature)
    return sorted(records,key=lambda x:x["created"],reverse=True)


def horizon(start, calendar):
    day = date.fromisoformat(start[:10])
    dates = []
    for _ in range(35):
        day += timedelta(days=1)
        opened = market.trading_day(day,calendar)
        if opened is None:
            break
        if opened:
            dates.append(str(day))
            if len(dates)==5:
                break
    return dates


def evaluate(item, chart, calendar, day):
    days = horizon(item["when"],calendar)
    if not days:
        return dict(note="日历待核对")
    if days[0]>day:
        return dict(note="等待下一交易日")
    if not chart:
        return dict(note="待更新日线")
    bars = {r[0]:r for r in completed(chart,day)}
    if days[0] not in bars:
        return dict(note="基准日缺失")
    base = bars[days[0]][1]
    out = dict(day=days[0],base=base,mode=chart["mode"],source=chart.get("source","腾讯行情"),note="等待第 5 日")
    for n in (1,5):
        if len(days)<n:
            out["note"] = "日历待核对"
            break
        if days[n-1]>day:
            break
        if any(d not in bars for d in days[:n]):
            out["note"] = "日线不完整"
            break
        close = bars[days[n-1]][2]
        out["r"+str(n)] = round((close/base-1)*100,4)
        out["win"+str(n)] = close>base if item["view"]=="看多" else close<base
        if n==5:
            out.update(note="已到期",end=days[4],
                       adverse=round((min(bars[d][4] for d in days)/base-1)*100,2))
    return out


def review(items, charts, calendar, day, saved):
    complete = {}
    for item in items:
        if not item["eligible"]:
            continue
        result = saved.get(item["id"]) or evaluate(item,charts.get(item["code"]),calendar,day)
        if "r5" in result:
            complete[item["id"]] = result
        item["outcome"] = result
    return complete


def fetch_charts(codes,calendar=None):
    def fetch(code):
        try:
            return market.candles(code,calendar)
        except Exception:
            return None
    with ThreadPoolExecutor(4) as pool:
        return {code:chart for code,chart in zip(codes,pool.map(fetch,codes)) if chart}


def capital(raw):
    value = amount(raw,"模拟本金")
    if not 10000<=value<=10000000000:
        raise ValueError("请输入 100 至 1 亿元之间的模拟本金")
    return value


def stock(raw):
    code = market.code_of(raw)
    if not reports.main_board(code) or code in market.BENCH:
        raise ValueError("请使用已支持的沪深主板股票代码")
    return code


def fee(gross, plan, sell):
    # 费用统一用分，沿用操作计划的佣金、过户费、卖出印花税示例。
    variable = (gross*round(plan["commission"]*100)+999999)//1000000
    return max(round(plan["minimum"]*100),variable)+(gross+99999)//100000+((gross+1999)//2000 if sell else 0)


def start_account(raw):
    initial = capital(raw)
    return dict(initial=initial,cash=initial,positions={},history=[],realized=0,revision=0)


def paper_change(book, req, at, plan):
    if not book or book["revision"]!=req.get("revision"):
        raise ValueError("请刷新模拟账户后再操作")
    code = stock(req["code"])
    price = amount(req.get("price"),"模拟价格",precision=2)
    qty = req.get("qty")
    if (type(qty) is not int or not 100<=qty<=1000000 or qty%100 or
            not 0<price<=10000000 or req.get("side") not in ("buy","sell")):
        raise ValueError("请核对买卖方向、正数价格和 100 股整数倍数量")
    today = str(at.date())
    if book["history"] and today<book["history"][0]["created"][:10]:
        raise ValueError("请核对本机日期，不能倒序记账")
    pos = book["positions"].get(code,dict(qty=0,cost=0,locked=0,day=today))
    if pos["day"]!=today:
        pos = dict(pos,day=today,locked=0)
    sell = req["side"]=="sell"
    gross = price*qty
    fees = fee(gross,plan,sell)
    net = (gross if sell else -gross)-fees
    realized = None
    if book["cash"]+net<0:
        raise ValueError("模拟现金不足，已计入费用")
    if sell:
        if qty>pos["qty"]-pos["locked"]:
            raise ValueError("模拟可卖数量不足，当日买入次日才可卖")
        cost = (pos["cost"]*qty+pos["qty"]//2)//pos["qty"]
        realized = net-cost
        pos = dict(pos,qty=pos["qty"]-qty,cost=pos["cost"]-cost)
    else:
        pos = dict(pos,qty=pos["qty"]+qty,locked=pos["locked"]+qty,cost=pos["cost"]-net)
    entry = dict(created=at.isoformat(timespec="seconds"),code=code,price=price,side=req["side"],
                 qty=qty,fees=fees,net=net,realized=realized)
    return dict(book,positions={**book["positions"],code:pos},cash=book["cash"]+net,
                realized=book["realized"]+(realized or 0),revision=book["revision"]+1,history=[entry,*book["history"]])


def valuation(book, quotes, today):
    if not book:
        return None
    rows = []
    for code,p in book["positions"].items():
        if p["qty"]:
            q = quotes.get(code)
            value = (q["price"]*p["qty"]+50)//100 if q else None
            rows.append(dict(code=code,qty=p["qty"],cost=p["cost"],
                             free=p["qty"]-(p["locked"] if today==p["day"] else 0),
                             value=value,quote=q["time"] if q else "",source=q["source"] if q else ""))
    total = book["cash"]+sum(p["value"] for p in rows) if all(p["value"] is not None for p in rows) else None
    return dict(book,positions=rows,history=book["history"][:60],assets=total)


def parameters(req):
    args = dict(code=stock(req["code"]),initial=capital(req["initial"]),kind=req.get("kind"))
    for key,lo,hi in (("fast",2,40),("slow",5,100),("period",20,160),("slip",0,100)):
        x = req.get(key)
        if type(x) is not int or not lo<=x<=hi:
            raise ValueError("请检查策略窗口、回测天数和滑点范围")
        args[key] = x
    if args["fast"]>=args["slow"] or args["kind"] not in ("ma","breakout"):
        raise ValueError("请确认策略并让短窗口小于长窗口")
    return args


def backtest_window(args, rows):
    # 桌面和公开工具共用同一段样本，避免诊断缺口时多算或漏算预热日。
    warmup = args["slow"]+int(args["kind"]=="breakout")
    return rows[-(args["period"]+warmup):],warmup


def backtest(args, chart, day, plan, calendar=None):
    rows,warmup = backtest_window(args,completed(chart,day))
    slow,fast = args["slow"],args["fast"]
    start = warmup
    if len(rows)-start<20:
        raise ValueError("暂无足够的已收盘日线，请缩短长窗口或更换标的")
    # 突破策略的前一日还要向前取 slow 根，预热期同样不能跳过缺口。
    issue = market.daily_issue(rows,day,calendar or {})
    if issue:
        raise ValueError(issue)
    cash = initial = peak = args["initial"]
    size = paid = wins = exits = fees = skipped = 0
    drawdown = 0
    trades,curve = [],[]
    for i in range(start,len(rows)):
        # 信号只看前一交易日及更早的完整 K 线，次日开盘按不利滑点模拟。
        history = rows[i-slow:i]
        if args["kind"]=="ma":
            buy = sum(r[2] for r in history[-fast:])*slow>sum(r[2] for r in history)*fast
            sell = not buy
        else:
            buy = history[-1][2]>max(r[3] for r in rows[i-slow-1:i-1])
            sell = history[-1][2]<min(r[4] for r in rows[i-fast-1:i-1])
        date_,op,close = rows[i][:3]
        if (buy and not size) or (sell and size):
            # 仅使用今开与昨收作保守的跳空过滤，不读取当日高低价决定能否开盘成交。
            gap = op/history[-1][2]-1
            if (not size and gap>=.098) or (size and gap<=-.098):
                skipped += 1
            else:
                side = "sell" if size else "buy"
                # 价格单位万分之一元。滑点按万分比双向计，费用与账本使用相同口径。
                unit = market.scale(Decimal(str(op))*(10000+(-args["slip"] if size else args["slip"])),1)
                qty = size or (cash//unit)*100
                if not size:
                    lo,hi = 0,qty//100
                    while lo<hi:
                        mid = (lo+hi+1)//2
                        if unit*mid+fee(unit*mid,plan,False)<=cash:
                            lo = mid
                        else:
                            hi = mid-1
                    qty = lo*100
                if qty:
                    gross = unit*(qty//100)
                    cost = fee(gross,plan,bool(size))
                    fees += cost
                    profit = None
                    if size:
                        cash += gross-cost
                        profit = gross-cost-paid
                        wins += int(profit>0)
                        exits += 1
                        size = 0
                    else:
                        paid = gross+cost
                        cash -= paid
                        size = qty
                    trades.append(dict(signal=history[-1][0],day=date_,side=side,qty=qty,price=unit,
                                       fees=cost,profit=profit))
        equity = cash+market.scale(close)*(size//100)
        peak = max(peak,equity)
        drawdown = max(drawdown,(1-equity/peak)*100)
        curve.append(dict(day=date_,value=round((equity/initial-1)*100,3),
                          base=round((close/rows[start][1]-1)*100,3)))
    return dict(args=args,mode=chart["mode"],source=chart.get("source","腾讯行情"),warmup=warmup,
                curve=curve,fees=fees,trades=trades,drawdown=round(drawdown,2),
                exits=exits,wins=wins,size=size,skipped=skipped,commission=plan["commission"],minimum=plan["minimum"])
