"""本机简报复盘。条件变化、提醒记录和次日行情各自保留证据。"""
from datetime import datetime

import market
import reports
from research import completed
from strategy import horizon


def _recent(entries):
    # 保留每天首次触发的各类风险和失效原因，再补最近变化，避免频繁穿线撑大简报。
    first = {}
    for i,row in enumerate(entries):
        if row["signal"] or "重新生成" in row["label"] or "忽略" in row["label"]:
            first.setdefault((row["time"][:10],row["label"]),i)
    keep = set(first.values()) | set(range(max(0,len(entries)-8),len(entries)))
    return [entries[i] for i in sorted(keep)]


def observe(history, plan, at, quotes, calendar, samples=None):
    """在提醒冷却判断之前采集，每只证券只在状态切换或换日时保存。"""
    updated = history.copy()
    stamp = at.isoformat()
    for row in plan["items"]:
        code = row["code"]
        entries = history.get(code,[])
        if entries:
            last = entries[-1]
            if stamp<last["time"] or (stamp[:10]==last["time"][:10] and
                    last["label"]==row["status"] and last["signal"]==row["signal"]):
                continue
        point = dict(time=stamp,label=row["status"],signal=row["signal"])
        q = quotes.get(code)
        # 过期和非连续竞价报价不能作为本次盘中变化的依据。
        if (market.quality(q,at,calendar)=="有效" and
                market.phase(datetime.fromisoformat(q["time"]),calendar)=="连续竞价"):
            point.update(price=q["price"],quoteTime=q["time"],source=q.get("source",""))
        # 只摘录本轮信号实际用到的已完成分钟窗口，不从后来的日线还原。
        sample = (samples or {}).get(code)
        if row["signal"] and row["side"]=="buy" and sample and sample["previous"]>0:
            point["window"] = dict(start=sample["start"],end=sample["end"],
                low=sample["minimum"],high=sample["maximum"],
                ratio=round(sample["last"]/sample["previous"],4))
        updated[code] = _recent([*entries,point])
    return updated


def signal_codes(history, events):
    observed = {c for c,rows in history.items() if any(r["signal"] for r in rows)}
    return observed | {c for c,rows in events.items() if rows}


def _next(code, anchor, at, calendar, cutoff, chart):
    result = dict(anchor=anchor,day="")
    if not anchor:
        return dict(result,note="无信号或提醒记录")
    days = horizon(anchor,calendar)
    if not days:
        return dict(result,note="下一交易日待核对")
    result["day"] = day = days[0]
    if not cutoff:
        return dict(result,note="收盘日历待核对")
    if day>cutoff:
        return dict(result,note="等待下一交易日收盘")
    if not chart:
        return dict(result,note="待更新日线")
    try:
        stamp = datetime.fromisoformat(chart["time"])
        if (chart["code"]!=code or not chart["source"] or not chart["mode"] or
                stamp.tzinfo is None or stamp>at):
            raise ValueError
        # 仅取目标日的同源开收盘价。午间缓存、停牌和缺条不能用后一天补位。
        target = [r for r in chart["rows"] if r[0]==day]
        if not target:
            return dict(result,note="次日日线缺失")
        rows = market.daily_rows(target,at,calendar)
        bars = completed(dict(rows=rows,time=stamp.astimezone(market.ZONE).isoformat()),day)
        if not bars:
            return dict(result,note="缺收盘价或无成交")
        opening,close = bars[0][1:3]
        return dict(result,note="次日开盘至收盘",open=opening,close=close,
                    change=round((close/opening-1)*100,4),mode=chart["mode"],
                    source=chart["source"],time=chart["time"])
    except (LookupError,TypeError,ValueError):
        return dict(result,note="日线资料待核对")


def _status(study, row, at, latest, current, ignored):
    if ignored:
        return "本计划已忽略"
    if not latest:
        return "后续计划已接替"
    if current:
        return current["status"]
    if not study["day"]:
        return "复核日待确认"
    if str(at.date())<study["day"]:
        return "等待复核日"
    return "复核窗已结束" if row["side"]=="buy" else "本期观察已结束"


def _counter(row, timeline):
    # 稳定排序保留同秒内的采样先后。等待行情、休市或窗口结束不构成反例。
    first,change = "",""
    for point in timeline:
        label = point["label"]
        if point["signal"]:
            if not first:
                first = label
            elif label!=first:
                change = label
        elif first and ("重新生成" in label or label in {
                "本计划已忽略","高于区间 · 不追","低于区间 · 暂停","未触及风险线","先核对持仓风险",
                "指数未确认","涨幅或标的状态不符","行业强度未确认","量价条件未确认",
                "区间内未满 5 分钟","近 5 分钟未放量"}):
            change = label
    if change:
        return "信号后曾记录「"+change+"」，请复核后续变化。"
    if row["side"]=="hold":
        return "跳空、停牌或可卖数量变化时，参考线可能无法按价执行。"
    if not row.get("qty"):
        return "原计划无可用额度，仅作观察。"
    return "越出区间、分钟量未放大或指数转弱时，原条件不再成立。"


def build(study, at, calendar, history, events, flags, charts, latest, live):
    """按选中的原始计划组装本地视图，不用当前报价倒推历史触发。"""
    cutoff = reports.pool_day(at,calendar) or ""
    current = {r["code"]:r for r in live["items"]} if latest and live else {}
    items = []
    for row in study["items"]:
        code = row["code"]
        observations = history.get(code,[])
        alerts = events.get(code,[])
        # 旧版仅有提醒，冷却期内新版可能只观察到了信号。持仓提醒可能早于计划日。
        timeline = sorted([*observations,*(dict(e,signal=True) for e in alerts)],key=lambda p:p["time"])
        first = next((p["time"] for p in timeline if p["signal"]),"")
        ignored = bool(flags.get(code))
        item = {k:row[k] for k in ("code","name","side","reason","low","high","price","stop","gain") if k in row}
        item.update(quoteTime=row.get("quoteTime",""),source=row.get("source",""),ignored=ignored,
                    status=_status(study,row,at,latest,current.get(code),ignored),
                    counter=_counter(row,timeline),observations=observations,alerts=alerts,
                    next=_next(code,first[:10],at,calendar,cutoff,charts.get(code)))
        items.append(item)
    return dict(id=study["id"],asOf=at.isoformat(timespec="seconds"),cutoff=cutoff,active=latest,
                kind=study.get("kind",""),phase=study.get("phase",""),items=items)
