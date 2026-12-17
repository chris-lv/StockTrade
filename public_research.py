"""从同一日的公开行情重算榜单。桌面与 MCP 共享口径，不依赖个人评分结果。"""
from collections import Counter, defaultdict
from datetime import date, datetime
import math
import re
from statistics import median

import market
import reports
import research


WEIGHTS = {"行业强度":30, "价格形态":30, "交易活跃":20, "相对估值":20}
RULE_VERSION = "1"


def _date(value):
    try:
        day = date.fromisoformat(value)
        if value==day.isoformat():
            return day
    except (ValueError,TypeError):
        pass
    return None


def _number(value):
    return type(value) in (float,int) and abs(value)<1e18 and math.isfinite(value)


def _text(value):
    return value.strip() if isinstance(value,str) and len(value)<=100 else ""


def _sample(pool, day):
    # 旧缓存中分类和估值可能为空。只投影行情字段，不透传原始行或调用者附加的字段。
    industry_day = _date(pool.get("industryDay"))
    dated = industry_day and industry_day<=day
    if not isinstance(pool.get("rows"),list):
        raise ValueError("请同步有效的盘后日线池")
    rows, seen = [], set()
    for raw in pool["rows"]:
        if not isinstance(raw,dict):
            continue
        code = _text(raw.get("code"))
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)",code) or raw.get("date",str(day))!=str(day):
            continue
        if code in seen:
            raise ValueError("请重新同步日线池，样本存在重复代码")
        seen.add(code)
        if not all(_number(raw.get(k)) for k in ("price","low","high","amount","pct","turnover")):
            continue
        if (raw["amount"]<=0 or raw["turnover"]<0 or
                not 0<raw["low"]<=raw["price"]/10000<=raw["high"]):
            continue
        r = {k:raw[k] for k in ("price","low","high","amount","pct","turnover")}
        r.update(code=code,name=_text(raw.get("name")) or code,
                 pe=raw["pe"] if _number(raw.get("pe")) else None,
                 industry=_text(raw.get("industry")) if dated else "",
                 standard=_text(raw.get("standard")) if dated else "")
        rows.append(r)
    if not rows:
        raise ValueError("请先同步有效的盘后日线池")
    # 分类标准不能混排。选择覆盖证券最多的一套，平局按名称，保证输入顺序不影响排名。
    counts = Counter(r["standard"] for r in rows if r["industry"] and r["standard"])
    standard = min(counts,key=lambda k:(-counts[k],k),default="")
    for row in rows:
        if not standard or row["standard"]!=standard:
            row["industry"] = ""
    rows.sort(key=lambda r:r["code"])
    return rows,standard,str(industry_day) if standard else ""


def _groups(rows):
    # 全部同口径样本用于行业统计，不能先按主板和成交额过滤。
    peers = defaultdict(list)
    for r in rows:
        if r["industry"]:
            peers[r["industry"]].append(r)
    groups = {}
    for rank,g in enumerate(reports.industry_strength({"rows":rows}),1):
        members = peers[g["name"]]
        values = [r["pe"] for r in members if 0<(r["pe"] or 0)<1000]
        leaders = sorted(members,key=lambda r:(-r["pct"],r["code"]))[:3]
        groups[g["name"]] = dict(name=g["name"],rank=rank,count=g["count"],up=g["up"],
            pct=g["pct"],amount_yuan=g["amount"],previous=None,
            median_pe=median(values) if len(values)>=5 else None,
            leaders=[{k:r[k] for k in ("code","name","pct")} for r in leaders])
    return groups


def _candidate(r, group):
    missing = {}
    if not group:
        missing["行业强度"] = "同行不足 10 只" if r["industry"] else "缺少同口径行业分类"
    pe = r["pe"]
    center = group and group["median_pe"]
    valuation = None
    if pe is None or not 0<pe<1000:
        missing["相对估值"] = "市盈率缺失或不在 (0, 1000) 内"
    elif center is None:
        missing["相对估值"] = "同行有效市盈率不足 5 个" if group else missing["行业强度"]
    else:
        valuation = research.clamps(100-50*pe/center)
    raw = (*research.market_parts(r,group),valuation)
    parts = {k:round(v,1) if v is not None else None for k,v in zip(WEIGHTS,raw,strict=True)}
    coverage = sum(WEIGHTS[k] for k,v in parts.items() if v is not None)
    # 总分直接采用可见贡献之和，跨日可复算缺项造成的权重变化。
    contributions = {k:round(v*WEIGHTS[k]/coverage,2) if v is not None else None for k,v in parts.items()}
    return dict(code=r["code"],name=r["name"],industry=r["industry"],price_yuan=r["price"]/10000,
        pct=r["pct"],amount_yuan=r["amount"],turnover=r["turnover"],pe=pe,median_pe=center,
        score=round(sum(v for v in contributions.values() if v is not None),2),
        coverage=coverage,parts=parts,contributions=contributions,missing=missing,previous=None)


def compare_previous(current, previous):
    """只对照较早的完整榜单，按代码或同行名称匹配，禁止把同日重刷当成变化。"""
    if (not previous or previous["day"]>=current["day"] or
            previous["rule_version"]!=current["rule_version"]):
        return
    current["previous_day"] = previous["day"]
    old = {r["code"]:r for r in previous["rows"]}
    for r in current["rows"]:
        ref = old.get(r["code"])
        r["previous"] = {k:ref[k] for k in ("rank","score","coverage","contributions","industry")} if ref else None
    groups = {g["name"]:g for g in previous["industries"]} if current["standard"]==previous["standard"] else {}
    for g in current["industries"]:
        ref = groups.get(g["name"])
        g["previous"] = {k:ref[k] for k in ("rank","pct","count")} if ref else None


def board(pool, target_date, previous=None):
    day = _date(pool.get("day")) if isinstance(pool,dict) else None
    if not day or (target_date and day.isoformat()>target_date) or market.trading_day(day,{}) is False:
        raise ValueError("请同步日线池，核对样本日期与最近收盘日")
    rows,standard,industry_day = _sample(pool,day)
    groups = _groups(rows)
    scores = [_candidate(r,groups.get(r["industry"])) for r in rows
              if reports.main_board(r["code"]) and r["amount"]>=100000000 and r["high"]>r["low"]]
    scores.sort(key=lambda r:(r["coverage"]<60,-r["score"],-r["amount_yuan"],r["code"]))
    for i,r in enumerate(scores,1):
        r["rank"] = i
    result = dict(day=str(day),target_date=target_date or "",stale=str(day)!=target_date,
        source="BaoStock",rule_version=RULE_VERSION,previous_day="",industry_day=industry_day,
        standard=standard,universe=len(rows),count=len(scores),classified=sum(bool(r["industry"]) for r in rows),
        breadth=round(100*sum(r["pct"]>0 for r in rows)/len(rows),1),weights=WEIGHTS.copy(),
        rows=scores,industries=list(groups.values()))
    if isinstance(previous,dict) and _date(previous.get("day")) and previous["day"]<str(day):
        try:
            prior = board(previous,previous["day"])
        except ValueError:
            # 无效的旧快照不能阻断当天研究。
            return result
        compare_previous(result,prior)
    return result


def fetch_pool(target, prior=""):
    # 两日由调用方使用已核验的交易日历推导，子进程只取指定日期，不自行外推工作日。
    day, fallback = _date(target), _date(prior)
    if not day or (prior and (not fallback or fallback>=day)):
        raise ValueError("请核对交易日历")
    at = datetime.combine(day,datetime.min.time(),market.ZONE).replace(hour=16)
    return market.bao_request("screen",at,{target:True},fallback_day=fallback)


def fetch_board(target, prior):
    return board(fetch_pool(target,prior),target)
