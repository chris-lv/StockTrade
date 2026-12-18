"""行情适配器只输出本地统一代码、北京时间及元，不持有账户或策略。"""
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

import httpx

ZONE = ZoneInfo("Asia/Shanghai")
INDICES = ("000001.SH", "399001.SZ", "399006.SZ", "899050.BJ")
BENCH = INDICES + ("000300.SH", "000688.SH", "000016.SH", "000905.SH")
# 以公开行业 ETF 观察方向，括号内为同步核对的主板样本，不等于全行业成分。
SECTORS = {
    "512800.SH":("银行","600036.SH"), "512880.SH":("证券","600030.SH"),
    "512010.SH":("医药","600276.SH"), "512480.SH":("半导体","600460.SH"),
    "515030.SH":("新能源车","002594.SZ"), "512690.SH":("酒类","000858.SZ"),
}
# 上交所、深交所 2026 年休市通知。未知年份禁止自动触发，支持联网补充交易日历。
BUILTIN_YEAR = 2026
CLOSED = {d for first, last in [(101, 103), (215, 223), (404, 406), (501, 505),
                                   (619, 621), (925, 927), (1001, 1007)]
          for d in range(first, last + 1)}


def now():
    return datetime.now(ZONE)


def trading_day(d, calendar):
    if d.weekday() >= 5:
        return False
    if d.year == BUILTIN_YEAR:
        return d.month * 100 + d.day not in CLOSED
    return calendar.get(d.isoformat())


def calendar_needed(at, calendar):
    # 年初也要能回溯收盘和行业基准。只为近期缺口自动补查，避免全年重复请求上年。
    for i in range(-31,46):
        if trading_day(at.date()+timedelta(days=i),calendar) is None:
            return True
    return False


def checked_calendar(raw):
    # 旧缓存可能只含某年的一部分，避免把最后一行日期当成完整覆盖。
    if not isinstance(raw,dict):
        return {}
    by_year = {}
    for key,opened in raw.items():
        try:
            d = date.fromisoformat(key)
        except (TypeError,ValueError):
            continue
        # 周末即使调休上班也不交易。出现反例时整年不能通过下方的完整性检查。
        if type(opened) is bool and str(d)==key and d.year<9999 and not (opened and d.weekday()>=5):
            by_year.setdefault(d.year,{})[key] = opened
    result = {}
    for year,days in by_year.items():
        if len(days)==(date(year+1,1,1)-date(year,1,1)).days and 200<=sum(days.values())<=255:
            result.update(days)
    return result


def calendar_year_known(year, calendar):
    # 仅使用内置表或经过 checked_calendar 整年校验的缓存。
    return year==BUILTIN_YEAR or (f"{year}-01-01" in calendar and f"{year}-12-31" in calendar)


def previous_calendar_needed(at, calendar):
    # 数据源最多返回 180 根日线，当年收盘样本已足够时不再提示或补查上年。
    if calendar_year_known(at.year-1,calendar):
        return False
    start = date(at.year,1,1)
    today = at.date() if isinstance(at,datetime) else at
    count = (today-start).days + int(getattr(at,"hour",0)>=15)
    return sum(trading_day(start+timedelta(days=i),calendar) is True for i in range(count)) < 180


def calendar_status(at, calendar):
    year = at.year
    while calendar_year_known(year,calendar):
        year += 1
    end = f"{year-1}-12-31" if year>at.year else "未确认"
    hints = [f"{year} 年尚待确认"] if year<=at.year+1 else []
    if previous_calendar_needed(at,calendar):
        hints.append(f"{at.year-1} 年尚待确认，跨年历史数据可能受限")
    return end, "。".join(hints)


def phase(at, calendar):
    opened = trading_day(at.date(), calendar)
    if opened is None:
        return "日历待更新"
    if not opened:
        return "休市"
    clock = at.strftime("%H:%M")
    if clock < "09:15":
        return "盘前"
    if clock < "09:30":
        return "开盘准备"
    if clock < "11:30":
        return "连续竞价"
    if clock < "13:00":
        return "午间休市"
    if clock < "14:57":
        return "连续竞价"
    if clock < "15:00":
        return "收盘竞价"
    if "15:05" <= clock < "15:30":
        return "沪深盘后"
    return "已收盘"


def quality(q, at, calendar):
    if not q:
        return "缺失"
    try:
        stamp = datetime.fromisoformat(q["time"])
    except (ValueError,KeyError,TypeError):
        return "时间异常"
    if stamp.tzinfo is None:
        return "时间异常"
    if stamp > at + timedelta(seconds=5):
        return "时间异常"
    state = phase(at, calendar)
    if not q.get("traded", True):
        return "无成交"
    if state in ("日历待更新", "休市", "盘前", "开盘准备"):
        return "参考"
    if stamp.date() != at.date():
        return "过期"
    if state in ("已收盘", "沪深盘后"):
        return "收盘" if stamp.strftime("%H:%M") >= "15:00" else "待收盘确认"
    if state == "午间休市":
        return "午收" if stamp.strftime("%H:%M") >= "11:30" else "待午收确认"
    age = (at - stamp).total_seconds()
    return "有效" if age <= 60 else "延迟"


def code_of(raw):
    value = str(raw).strip().upper()
    m = re.fullmatch(r"(SH|SZ|BJ)\.?([0-9]{6})", value)
    if m:
        return m[2] + "." + m[1]
    if re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", value):
        return value
    if re.fullmatch(r"[0-9]{6}", value):
        suffix = "BJ" if value.startswith(("4", "8", "92")) else (
            "SH" if value[0] in "569" else "SZ")
        return value + "." + suffix
    raise ValueError("请输入六位代码或标准证券代码，如 510300.SH")


def symbol(code):
    c = code_of(code)
    return c[-2:].lower() + c[:6]


def decimal_num(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or abs(n) > Decimal("1000000000000000"):
            raise ValueError
        return n
    except (ValueError, InvalidOperation):
        raise ValueError("数值不合法") from None


def scale(value, multiplier=10000):
    return int((decimal_num(value) * multiplier).to_integral_value(rounding=ROUND_HALF_UP))


def optional_number(field):
    try:
        return float(decimal_num(field))
    except ValueError:
        return None


def snapshot(code, name, stamp, received, source, last, prev, op, high, low,
             volume, amount, turnover, pct):
    # 两个源的时间均取自交易快照，不能用 HTTP 收到时间代替。
    price, base = scale(last), scale(prev)
    volume = decimal_num(volume)
    high, low, op = map(optional_number, (high,low,op))
    if (not isinstance(name,str) or not name.strip() or price<=0 or base<0 or volume<0
            or stamp>received+timedelta(seconds=5) or (amount is not None and amount<0)
            or (turnover is not None and turnover<0)):
        raise ValueError("行情字段异常")
    if volume and (not high or not low or not op or not 0<low<=price/10000<=high
                   or not low<=op<=high):
        raise ValueError("行情区间异常")
    if base and pct is not None and abs((price/base-1)*100-pct)>.15:
        raise ValueError("涨跌幅与昨收不符")
    return dict(code=code,name=name.strip()[:40],price=price,prev=base,pct=pct if base else None,
                open=op,high=high,low=low,amount=amount,turnover=turnover,traded=volume>0,
                time=stamp.isoformat(),received=received.isoformat(timespec="seconds"),source=source)


def parse_quotes(raw, codes, received):
    items = {}
    expected = {symbol(c): c for c in codes}
    for key, body in re.findall(r'v_([a-z]{2}\d{6})="([^"]*)"', raw):
        f = body.split("~")
        if key not in expected or len(f) < 39 or key[2:] != f[2]:
            continue
        try:
            stamp = datetime.strptime(f[30], "%Y%m%d%H%M%S").replace(tzinfo=ZONE)
            c = expected[key]
            # 腾讯快照成交额单位为万元。
            items[c] = snapshot(c,f[1],stamp,received,"腾讯行情",f[3],f[4],f[5],f[33],f[34],
                                f[6],scale(f[37]) if f[37] else None,
                                optional_number(f[38]),optional_number(f[32]))
        except (ValueError, OverflowError):
            continue
    return items


def secid(code):
    # 东方财富将北交所和深市均编码为 0，不能把错误的市场后缀映射为另一只证券。
    if not code.endswith(".SH") and code_of(code[:6])!=code:
        raise ValueError("证券市场不匹配")
    return ("1." if code.endswith(".SH") else "0.")+code[:6]


def backup_quotes(http, codes):
    expected = {}
    for c in codes:
        try:
            expected[secid(c)] = c
        except ValueError:
            continue
    if not expected:
        return {}
    r = http.get("https://push2.eastmoney.com/api/qt/ulist.np/get",params={
        "secids":",".join(expected),"fltt":2,"fields":"f2,f3,f5,f6,f8,f12,f13,f14,f15,f16,f17,f18,f124"})
    r.raise_for_status()
    received,items = now(),{}
    for f in r.json()["data"]["diff"]:
        try:
            c = expected[f'{f["f13"]}.{f["f12"]}']
            stamp = datetime.fromtimestamp(int(f["f124"]),ZONE)
            # fltt=2 返回元及百分数。缺失的换手率不能按零参与筛选。
            amount = scale(f["f6"],1) if f.get("f6") not in ("-",None) else None
            items[c] = snapshot(c,f["f14"],stamp,received,"东方财富",f["f2"],f["f18"],f["f17"],
                f["f15"],f["f16"],f["f5"],amount,optional_number(f.get("f8")),optional_number(f.get("f3")))
        except (LookupError,TypeError,ValueError,OverflowError,OSError):
            continue
    return items


def needs_backup(q, at, calendar):
    state = quality(q,at,calendar)
    if state=="参考":
        try:
            target = str(historical_day(at,calendar))
        except ValueError:
            return False
        return q["time"][:10]<target or (q["time"][:10]==target and q["time"][11:16]<"15:00")
    return state not in ("有效","午收","收盘","无成交")


def quotes(codes, *, diagnose=False, calendar=None):
    keys = list(dict.fromkeys(code_of(c) for c in codes))
    result,error = {},None
    with httpx.Client(timeout=8, trust_env=False) as http:
        for start in range(0, len(keys), 48):
            batch = keys[start:start+48]
            try:
                r = http.get("https://qt.gtimg.cn/q=" + ",".join(map(symbol, batch)))
                r.raise_for_status()
                result.update(parse_quotes(r.content.decode("gb18030", "replace"), batch, now()))
            except httpx.HTTPError as exc:
                error = exc
            at = now()
            missing = [c for c in batch if needs_backup(result.get(c),at,calendar or {})]
            if missing:
                try:
                    for c,q in backup_quotes(http,missing).items():
                        if c not in result or q["time"]>result[c]["time"]:
                            result[c] = q
                except (httpx.HTTPError,ValueError,LookupError,TypeError) as exc:
                    error = exc
    if diagnose and not result and error:
        raise error
    return result


def daily_issue(rows, day, calendar):
    """只核查实际使用的区间。休市可以跨过，停牌、缺数或日历未知不能当作连续成交。"""
    if not rows:
        return "暂无已收盘日线"
    if rows[-1][0]!=day:
        return f"{day} 收盘日线未齐，最新为 {rows[-1][0]}"
    expected = date.fromisoformat(rows[0][0])
    for row in rows:
        current = date.fromisoformat(row[0])
        while expected<current:
            opened = trading_day(expected,calendar)
            if opened is None:
                return f"{expected} 日历待核对，请先更新交易日历"
            if opened:
                return f"{expected} 日线缺口，可能停牌或数据缺失，请刷新或缩短区间"
            expected += timedelta(days=1)
        if trading_day(current,calendar) is None:
            return f"{current} 日历待核对，请先更新交易日历"
        if expected!=current or not trading_day(current,calendar) or row[5]<=0:
            return f"{current} 日线异常或无成交"
        expected += timedelta(days=1)
    return ""


def daily_rows(raw, at, calendar):
    valid = {}
    for row in raw:
        try:
            day = date.fromisoformat(row[0])
            if str(day)!=row[0] or day>at.date() or trading_day(day,calendar) is False:
                continue
            op, close, hi, lo, volume = (float(decimal_num(n)) for n in row[1:6])
        except (ValueError,TypeError,LookupError):
            continue
        if 0 < lo <= min(op, close) and hi >= max(op, close) and volume >= 0:
            bar = [row[0], op, close, hi, lo, volume]
            if day in valid and valid[day]!=bar:
                raise ValueError("日线重复且价格冲突")
            valid[day] = bar
    if not valid:
        raise ValueError("暂无可用日线")
    return [valid[k] for k in sorted(valid)]


def candles(code, calendar=None):
    code,at,calendar = code_of(code),now(),calendar or {}
    try:
        target = str(historical_day(at,calendar))
    except ValueError:
        target = ""
    best = None
    # 一整组日线只用一个来源，避免拼接不同复权基准。请求开始时尚未收盘的数据保守处理。
    for source in ("腾讯行情","东方财富"):
        try:
            if source=="腾讯行情":
                s = symbol(code)
                url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={s},day,,,180,qfq"
                r = httpx.get(url,timeout=9,trust_env=False)
                r.raise_for_status()
                data = r.json()["data"][s]
                mode = "前复权" if data.get("qfqday") else "原始"
                raw = data.get("qfqday") or data["day"]
            else:
                key = secid(code)
                url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
                       f"secid={key}&klt=101&fqt=1&end=20500101&lmt=180&fields1=f1,f2,f3,f4,f5,f6"
                       "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")
                r = httpx.get(url,timeout=8,trust_env=False)
                r.raise_for_status()
                data = r.json()["data"]
                if f'{data["market"]}.{data["code"]}'!=key:
                    continue
                mode = "前复权"
                raw = [line.split(",") for line in data["klines"] if isinstance(line,str)]
            rows = daily_rows(raw,at,calendar)
            closed = [r for r in rows if r[0]<=target and r[5]>0]
            issue = daily_issue(closed,target,calendar) if target else "交易日历待更新"
            chart = dict(code=code,mode=mode,source=source,rows=rows,issue=issue,
                         time=at.isoformat(timespec="seconds"))
            if not issue or not target:
                return chart
            if not best or rows[-1][0]>best["rows"][-1][0]:
                best = chart
        except (httpx.HTTPError,LookupError,TypeError,ValueError,AttributeError):
            continue
    if best:
        return best
    raise ValueError("暂无可用日线")


def prefer_chart(chart, cached):
    if not chart or not chart.get("rows"):
        return False
    if not cached or not cached.get("rows"):
        return True
    # 不让迟到的响应或同日残缺数据挤掉较新的完整行情。
    end,old = chart["rows"][-1][0],cached["rows"][-1][0]
    if end!=old:
        return end>old
    if chart.get("issue") and not cached.get("issue") and len(chart["rows"])<len(cached["rows"]):
        return False
    return chart["time"]>=cached.get("time","")


def minute_window(series, at):
    """用 11 个连续分钟端点之差比较两段成交量。剔除正在形成的那一分钟。"""
    end = at.replace(second=0,microsecond=0)-timedelta(minutes=1)
    if series.get("date") != at.strftime("%Y%m%d"):
        return None
    if not ("09:40" <= end.strftime("%H:%M") < "11:30" or
            "13:10" <= end.strftime("%H:%M") < "14:57"):
        return None
    rows = {}
    for raw in series.get("data",[]):
        parts = raw.split()
        if len(parts)>=3:
            rows[parts[0]] = parts
    points = [rows.get((end-timedelta(minutes=i)).strftime("%H%M")) for i in range(10,-1,-1)]
    if not all(points):
        return None
    prices = [scale(p[1]) for p in points]
    volumes = [int(p[2]) for p in points]
    if min(prices)<=0 or volumes[0]<0 or any(a>b for a,b in zip(volumes,volumes[1:])):
        return None
    return dict(end=end.isoformat(), start=(end-timedelta(minutes=5)).isoformat(),
                minimum=min(prices[-6:]),maximum=max(prices[-6:]),
                last=volumes[-1]-volumes[5],previous=volumes[5]-volumes[0])


def minute_feed(code):
    key = symbol(code)
    r = httpx.get("https://web.ifzq.gtimg.cn/appstock/app/minute/query",
                  params={"code":key},timeout=6,trust_env=False)
    r.raise_for_status()
    return r.json()["data"][key]


def parse_intraday(code, payload, at, calendar):
    """腾讯分钟标签是区间端点。只画源数据，不把缺口摊回相邻分钟。"""
    code = code_of(code)
    series = payload["data"]
    day = datetime.strptime(series["date"],"%Y%m%d").date()
    if day > at.date() or trading_day(day,calendar) is False:
        raise ValueError("分时日期异常")
    fields = payload.get("qt",{}).get(symbol(code))
    prev = as_of = None
    if fields:
        if fields[2] != code[:6]:
            raise ValueError("分时标的与请求不一致")
        stamp = datetime.strptime(fields[30],"%Y%m%d%H%M%S").replace(tzinfo=ZONE)
        # 昨收必须来自对应交易日的同一份快照，跨日时不能使用详情页的新昨收。
        if stamp.date()==day and stamp<=at+timedelta(seconds=5):
            as_of = stamp.isoformat()
            base = optional_number(fields[4])
            if base and base>0:
                prev = base
    # 仅对股票和 ETF 按手换算。指数点位无法用全市场成交额除以成交量得到。
    equity = re.fullmatch(r"(?:[56]\d{5}\.SH|(?:[01]\d{5}|30\d{4})\.SZ|(?!899)\d{6}\.BJ)",code)
    points = {}
    for raw in series["data"]:
        fields = raw.split()
        hhmm = fields[0]
        if not re.fullmatch(r"[0-2]\d[0-5]\d",hhmm):
            raise ValueError("分时时间异常")
        minute = int(hhmm[:2])*60+int(hhmm[2:])
        if not (570<=minute<=690 or 780<=minute<=900):
            continue
        if day==at.date() and minute>at.hour*60+at.minute+1:
            raise ValueError("分时数据超前")
        price = float(decimal_num(fields[1]))
        lots = int(fields[2])
        if price<=0 or not 0<=lots<=10**15:
            raise ValueError("分时价格或数量异常")
        amount = optional_number(fields[3]) if len(fields)>3 else None
        avg = round(amount/lots/100,4) if equity and lots and amount and amount>0 else None
        if minute in points and points[minute]!=(price,lots,avg):
            raise ValueError("分时重复且数据冲突")
        points[minute] = price,lots,avg
    rows = []
    last,total = 569,0
    gap = False
    for minute,(price,lots,avg) in sorted(points.items()):
        if lots<total:
            raise ValueError("累计成交量倒退")
        adjacent = minute==last+1 or (last,minute)==(690,780)
        gap |= not adjacent
        rows.append([f"{minute//60:02d}:{minute%60:02d}",price,lots-total if adjacent else None,avg])
        last,total = minute,lots
    if not rows or not total:
        raise ValueError("暂无分时成交数据")
    notes = []
    if day<at.date():
        notes.append("历史分时，非当日行情")
    elif trading_day(day,calendar) is None:
        notes.append("交易日历待更新")
    else:
        clock = at.hour*60+at.minute
        expected = 690 if 690<=clock<780 else min(clock,900)
        if last < expected-2 or (expected==900 and last<900):
            notes.append("分时更新延迟")
    if gap:
        notes.append("分钟数据有缺口")
    if not prev:
        notes.append("缺少同日昨收，涨跌幅不可用")
    return dict(code=code,day=str(day),time=at.isoformat(timespec="seconds"),asOf=as_of,
                source="腾讯行情",prev=prev,rows=rows,issue=" · ".join(notes))


def prefer_intraday(data, cached):
    if data["day"]!=cached["day"]:
        return data["day"]>cached["day"]
    if cached.get("asOf") and (data.get("asOf") or "")<cached["asOf"]:
        return False
    return {row[0] for row in cached["rows"]} <= {row[0] for row in data["rows"]}


def intraday(code, calendar):
    try:
        payload = minute_feed(code)
        return parse_intraday(code,payload,now(),calendar)
    except (httpx.HTTPError,LookupError,ValueError,TypeError,AttributeError,OverflowError):
        raise ValueError("暂无可用分时，请检查行情来源或稍后重试") from None


def minute_checks(codes, at):
    def fetch(c):
        try:
            return minute_window(minute_feed(c)["data"],at)
        except (httpx.HTTPError,LookupError,ValueError,TypeError,AttributeError):
            return None
    with ThreadPoolExecutor(max_workers=2) as workers:
        return dict(zip(codes,workers.map(fetch,codes)))


def historical_day(at, calendar):
    day = at.date()
    # 15:00 后目标为当日。上游是否已经发布由返回日期及有效样本量判定。
    if at.hour < 15:
        day -= timedelta(days=1)
    for _ in range(15):
        opened = trading_day(day, calendar)
        if opened is None:
            raise ValueError("请先更新交易日历")
        if opened:
            return day
        day -= timedelta(days=1)
    raise ValueError("未找到可用交易日")


def baseline_dates(at, calendar):
    # 只比较之前四个完整收盘点，盘中未完成的日线不能代替收盘。
    days = []
    for gap in range(1,32):
        day = at.date()-timedelta(days=gap)
        opened = trading_day(day,calendar)
        if opened is None:
            break
        if opened:
            days.append(day.isoformat())
            if len(days)==4:
                break
    return days


def sector_baseline(days, cached, calendar=None):
    if len(days)!=4:
        return {}
    codes = [INDICES[0], *SECTORS]
    changes = cached.get("changes",{}).copy() if cached.get("days")==days else {}
    def change(code):
        try:
            closes = {r[0]:r[2] for r in candles(code,calendar)["rows"] if r[5]>0}
            if all(d in closes for d in days):
                return round((closes[days[0]]/closes[days[-1]]-1)*100,2)
        except Exception:
            # 单一行业缺数据时仍生成其他行业与持仓计划。
            pass
        return None
    missing = [c for c in codes if c not in changes]
    if missing:
        with ThreadPoolExecutor(max_workers=4) as workers:
            for c,v in zip(missing,workers.map(change,missing)):
                if v is not None:
                    changes[c] = v
    return dict(days=days,changes=changes)


def liquid_sample(codes,calendar=None):
    """使用日线池成交额靠前的候选进行复核，不称为实时全市场排行。"""
    if not codes:
        raise ValueError("请先同步日线池，或添加自选股票")
    data = quotes(codes,calendar=calendar)
    at = now()
    rows = [r for r in data.values() if r["traded"] and r["pct"] is not None
            and not needs_backup(r,at,calendar or {})
            and r["amount"] and r["high"] and r["low"] and r["turnover"] is not None]
    if not rows:
        raise ValueError("暂无有效候选行情，保留上次复核结果")
    day = max(row["time"][:10] for row in rows)
    return dict(day=day, rows=[row for row in rows if row["time"][:10]==day], requested=len(codes))


def bao_rows(result):
    if str(result.error_code) != "0":
        raise ValueError("BaoStock 未返回有效数据，请稍后再试")
    while result.next():
        yield dict(zip(result.fields, result.get_row_data()))
    if str(result.error_code) != "0":
        raise ValueError("BaoStock 传输未完成")


def bao_request(kind, at, calendar, *, include_next=True, fallback_day=None):
    # 同一时刻只允许一个 BaoStock 会话，由调用方串行执行。
    import baostock as bs
    if bs.login().error_code != "0":
        raise ValueError("BaoStock 连接失败")
    try:
        if kind == "calendar":
            days = {}
            years = [at.year]
            if previous_calendar_needed(at,calendar):
                years.append(at.year-1)
            if include_next:
                years.append(at.year+1)
            for year in years:
                if year==BUILTIN_YEAR:
                    continue
                try:
                    rs = bs.query_trade_dates(start_date=f"{year}-01-01", end_date=f"{year}-12-31")
                    rows = list(bao_rows(rs))
                    current = {row["calendar_date"]:row["is_trading_day"]=="1" for row in rows
                               if row["is_trading_day"] in ("0","1") and row["calendar_date"].startswith(str(year)+"-")}
                    if len(current)==len(rows):
                        days.update(checked_calendar(current))
                except (ValueError,LookupError,TypeError,OSError,AttributeError):
                    # 次年可能尚未发布，单年失败不能阻断其余年份或覆盖已有的有效缓存。
                    continue
            if not days:
                raise ValueError("交易日历未取得完整年度，请稍后重试")
            return days
        day = historical_day(at, calendar)
        # 先检查日线是否已发布。仅公开比较可显式回看上一交易日，沿用该日行业分类。
        daily = list(bao_rows(bs.query_daily_history_k_AStock(date=day.isoformat())))
        if fallback_day and fallback_day<day and sum(r.get("date")==str(day) for r in daily)<1000:
            day = fallback_day
            daily = list(bao_rows(bs.query_daily_history_k_AStock(date=day.isoformat())))
        if len(daily)<1000:
            raise ValueError(f"{day} 可用日线不足，保留原数据。请在日线发布后重试")
        names = {row["code"]: row["code_name"] for row in bao_rows(bs.query_stock_basic())
                 if row["type"] == "1"}
        records = []
        for row in daily:
            if (row["date"] != day.isoformat() or row["tradestatus"] != "1" or
                    row["isST"] != "0" or row["code"] not in names):
                continue
            try:
                code = code_of(row["code"])
                close, high, low = map(float, (row["close"], row["high"], row["low"]))
                pct, amount, turn = map(float, (row["pctChg"], row["amount"], row["turn"]))
                if not all(math.isfinite(x) for x in (pct, amount, turn, close, low, high)):
                    continue
                if not 0 < low <= close <= high or amount <= 0:
                    continue
                # 估值缺项时仍保留量价数据，旧日线缓存也可继续使用。
                records.append(dict(code=code, name=names[row["code"]], price=scale(row["close"]),
                    pct=pct, amount=round(amount), turnover=turn, high=high, low=low,
                    pe=optional_number(row.get("peTTM")), pb=optional_number(row.get("pbMRQ"))))
            except (ValueError, TypeError):
                continue
        if len(records) < 1000:
            raise ValueError(f"{day} 可用日线不足，保留原数据。请在日线发布后重试")
        # 行业分类与日线的更新日不同，分类失败保留价格筛选能力。
        industries = {}
        try:
            for item in bao_rows(bs.query_stock_industry(date=day.isoformat())):
                if (item.get("industry") and item.get("industryClassification")
                        and item.get("updateDate") and date.fromisoformat(item["updateDate"])<=day):
                    industries[code_of(item["code"])] = item
        except (ValueError,LookupError,TypeError,OSError,AttributeError):
            industries = {}
        if industries:
            newest = max(item["updateDate"] for item in industries.values())
            for row in records:
                item = industries.get(row["code"])
                if item and item["updateDate"]==newest:
                    row["industry"] = item["industry"]
                    row["standard"] = item["industryClassification"]
        return dict(day=day.isoformat(), rows=records,industryDay=newest if industries else "")
    finally:
        bs.logout()
