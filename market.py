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
CLOSED = {d for first, last in [(101, 103), (215, 223), (404, 406), (501, 505),
                                   (619, 621), (925, 927), (1001, 1007)]
          for d in range(first, last + 1)}


def now():
    return datetime.now(ZONE)


def trading_day(d, calendar):
    if d.weekday() >= 5:
        return False
    if d.year == 2026:
        return d.month * 100 + d.day not in CLOSED
    return calendar.get(d.isoformat())


def calendar_needed(at, calendar):
    # 按工作日逐个检查，不能因缓存中有一个较晚日期就宣称全年有效。
    for i in range(46):
        if trading_day(at.date()+timedelta(days=i),calendar) is None:
            return True
    return False


def checked_calendar(raw):
    # 旧缓存可能只含某年的一部分，避免把最后一行日期当成完整覆盖。
    by_year = {}
    for key,opened in raw.items():
        try:
            d = date.fromisoformat(key)
        except (TypeError,ValueError):
            continue
        if type(opened) is bool and str(d)==key and d.year<9999:
            by_year.setdefault(d.year,{})[key] = opened
    result = {}
    for year,days in by_year.items():
        if len(days)==(date(year+1,1,1)-date(year,1,1)).days and 200<=sum(days.values())<=255:
            result.update(days)
    return result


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


def parse_quotes(raw, codes, received):
    items = {}
    expected = {symbol(c): c for c in codes}
    for key, body in re.findall(r'v_([a-z]{2}\d{6})="([^"]*)"', raw):
        f = body.split("~")
        if key not in expected or len(f) < 39 or key[2:] != f[2]:
            continue
        try:
            stamp = datetime.strptime(f[30], "%Y%m%d%H%M%S").replace(tzinfo=ZONE)
            if stamp > received + timedelta(seconds=5):
                continue
            last, prev = scale(f[3]), scale(f[4])
            if last <= 0 or prev < 0 or not f[1]:
                continue
            c = expected[key]
            # 腾讯快照成交额单位万元，价格保留万分之一元，ETF 不做两位小数截断。
            items[c] = dict(code=c, name=f[1][:40], price=last, prev=prev,
                pct=optional_number(f[32]) if prev else None, open=optional_number(f[5]),
                high=optional_number(f[33]), low=optional_number(f[34]),
                amount=scale(f[37], 10000) if f[37] else None,
                turnover=optional_number(f[38]), traded=(optional_number(f[6]) or 0) > 0,
                time=stamp.isoformat(), received=received.isoformat(timespec="seconds"),
                source="腾讯行情")
        except (ValueError, OverflowError):
            continue
    return items


def quotes(codes, *, diagnose=False):
    keys = list(dict.fromkeys(code_of(c) for c in codes))
    result = {}
    with httpx.Client(timeout=8, trust_env=False) as http:
        for start in range(0, len(keys), 48):
            batch = keys[start:start+48]
            try:
                r = http.get("https://qt.gtimg.cn/q=" + ",".join(map(symbol, batch)))
                r.raise_for_status()
                result.update(parse_quotes(r.content.decode("gb18030", "replace"), batch, now()))
            except httpx.HTTPError:
                if diagnose:
                    raise
                break
    return result


def candles(code):
    s = symbol(code)
    r = httpx.get(f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={s},day,,,180,qfq",
                  timeout=9, trust_env=False)
    r.raise_for_status()
    data = r.json()["data"][s]
    kind = "qfqday" if data.get("qfqday") else "day"
    valid = {}
    for row in data.get(kind, []):
        day = date.fromisoformat(row[0])
        if day > now().date():
            continue
        op, close, hi, lo, volume = (float(decimal_num(n)) for n in row[1:6])
        if 0 < lo <= min(op, close) and hi >= max(op, close) and volume >= 0:
            valid[day] = [row[0], op, close, hi, lo, volume]
    if not valid:
        raise ValueError("暂无可用日线")
    return dict(code=code, mode="前复权" if kind == "qfqday" else "原始",
                rows=[valid[k] for k in sorted(valid)], time=now().isoformat(timespec="seconds"))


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


def minute_checks(codes, at):
    def fetch(c):
        try:
            key = symbol(c)
            r = httpx.get("https://web.ifzq.gtimg.cn/appstock/app/minute/query",
                          params={"code":key},timeout=6,trust_env=False)
            r.raise_for_status()
            return minute_window(r.json()["data"][key]["data"],at)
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


def sector_baseline(days, cached):
    if len(days)!=4:
        return {}
    codes = [INDICES[0], *SECTORS]
    changes = cached.get("changes",{}).copy() if cached.get("days")==days else {}
    def change(code):
        try:
            closes = {r[0]:r[2] for r in candles(code)["rows"]}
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


def liquid_sample(codes):
    """使用日线池成交额靠前的候选进行复核，不称为实时全市场排行。"""
    if not codes:
        raise ValueError("请先同步日线池，或添加自选股票")
    data = quotes(codes)
    rows = [r for r in data.values() if r["traded"] and r["pct"] is not None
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


def bao_request(kind, at, calendar):
    # 同一时刻只允许一个 BaoStock 会话，由调用方串行执行。
    import baostock as bs
    if bs.login().error_code != "0":
        raise ValueError("BaoStock 连接失败")
    try:
        if kind == "calendar":
            days = {}
            for year in (at.year, at.year+1):
                try:
                    rs = bs.query_trade_dates(start_date=f"{year}-01-01", end_date=f"{year}-12-31")
                    rows = list(bao_rows(rs))
                    current = {row["calendar_date"]:row["is_trading_day"]=="1" for row in rows
                               if row["is_trading_day"] in ("0","1") and row["calendar_date"].startswith(str(year)+"-")}
                    if len(current)==len(rows):
                        days.update(checked_calendar(current))
                except ValueError:
                    if not days:
                        raise
            if not days:
                raise ValueError("交易日历尚未完整发布")
            return days
        day = historical_day(at, calendar)
        names = {row["code"]: row["code_name"] for row in bao_rows(bs.query_stock_basic())
                 if row["type"] == "1"}
        rs = bs.query_daily_history_k_AStock(date=day.isoformat())
        records = []
        for row in bao_rows(rs):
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
