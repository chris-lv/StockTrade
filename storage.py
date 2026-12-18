"""只在应用主线程写入。个人配置和可重建市场缓存分别备份。"""
import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

from market import code_of, decimal_num, now, phase, quality, scale


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def amount(raw, label, *, signed=False, precision=2):
    raw = str(raw).strip()
    pattern = (r"-?" if signed else "") + rf"[0-9]{{1,12}}(?:\.[0-9]{{1,{precision}}})?"
    if not re.fullmatch(pattern, raw):
        raise ValueError(f"请核对{label}，最多 12 位整数和 {precision} 位小数")
    return scale(raw, 10**precision)


class Store:
    def __init__(self, directory, version=None):
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.user = sqlite3.connect(self.root / "stocktrade.db")
        self.market = sqlite3.connect(self.root / "market.db")
        for db in (self.user, self.market):
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=4000")
            if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise RuntimeError("数据库版本较新，请使用新版应用")
        # 在首次以新版本打开旧账户时，先校验独立备份，再处理启动状态。
        existing = self.user.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prefs'").fetchone()
        upgrade = version and (not existing or self.setting("desktop.version")!=version)
        if existing and upgrade:
            self.backup()
        self.user.executescript("""
        CREATE TABLE IF NOT EXISTS prefs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS watch (
          code TEXT PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL,
          shares INTEGER NOT NULL, cost INTEGER NOT NULL, above INTEGER, below INTEGER,
          loss REAL, groupname TEXT, baseline INTEGER, last_time TEXT);
        CREATE TABLE IF NOT EXISTS position_log (
          id INTEGER PRIMARY KEY, code TEXT, time TEXT, shares INTEGER, cost INTEGER);
        CREATE TABLE IF NOT EXISTS alerts (
          id INTEGER PRIMARY KEY, code TEXT, time TEXT, text TEXT, seen INTEGER DEFAULT 0,
          UNIQUE(code,time,text));
        CREATE TABLE IF NOT EXISTS reports (
          id INTEGER PRIMARY KEY, task_key TEXT UNIQUE, slot TEXT, title TEXT, created TEXT,
          local_text TEXT, context TEXT, analysis TEXT, source TEXT, note TEXT, status TEXT);
        PRAGMA user_version=1;
        """)
        self.market.executescript("""
        CREATE TABLE IF NOT EXISTS cache (
          id TEXT PRIMARY KEY, data TEXT NOT NULL, time TEXT NOT NULL);
        PRAGMA user_version=1;
        """)
        with self.user:
            if upgrade:
                self._put_setting("desktop.version",version)
            self.user.execute("""UPDATE reports SET status='完成', note='上次退出中断了解读，保留本地摘要'
                               WHERE status='解读中'""")

    def close(self):
        self.user.close()
        self.market.close()

    def backup(self):
        folder = self.root / "backups"
        folder.mkdir(mode=0o700, exist_ok=True)
        file = folder / now().strftime("stocktrade-%Y%m%d-%H%M%S-%f.db")
        target = sqlite3.connect(file)
        try:
            self.user.backup(target)
            if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("备份校验未通过")
        finally:
            target.close()
        return str(file)

    def setting(self, key, default=None):
        r = self.user.execute("SELECT data FROM prefs WHERE id=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_setting(self, key, value):
        with self.user:
            self._put_setting(key, value)

    def _put_setting(self, key, value):
        self.user.execute("""INSERT INTO prefs VALUES (?,?)
                         ON CONFLICT(id) DO UPDATE SET data=excluded.data""", (key,dump(value)))

    def group_names(self):
        # 兼容旧版只在标的上记录的分组。最后一只标的移走后仍可选回原组。
        names = ["默认分组", *self.setting("watch.groups", [])]
        names.extend(row[0] for row in self.user.execute(
            "SELECT groupname FROM watch WHERE groupname IS NOT NULL ORDER BY rowid"))
        return list(dict.fromkeys(name.strip() for name in names if name.strip()))

    def save_funds(self, payload):
        mode = payload.get("mode")
        if mode not in ("auto", "manual"):
            raise ValueError("请选择持仓估算或券商快照")

        def cents(field, label):
            # 取出已实现的收益后，累计净投入可以小于零。
            return amount(payload.get(field, ""), label, signed=field=="principal")

        # 金额统一以分持久化。自动模式不缓存行情推算的资产或市值。
        funds = dict(mode=mode, principal=cents("principal", "本金"),
                     available=cents("available", "可用资金"), updated=now().isoformat())
        if mode == "manual":
            funds.update(assets=cents("assets", "总资产"), market=cents("market", "持仓市值"))
            if funds["assets"] < funds["market"] + funds["available"]:
                raise ValueError("总资产不能低于市值与可用资金之和")
        else:
            funds["other"] = cents("other", "冻结及其他资金")
        self.set_setting("portfolio.funds", funds)

    def movements(self):
        return [json.loads(r[0]) for r in self.user.execute(
            "SELECT data FROM prefs WHERE id LIKE 'portfolio.entry.%' ORDER BY rowid DESC LIMIT 30")]

    def ledger(self, after=0):
        # 成交日允许补录，余额和估值之间的流水边界必须按写入顺序确定。
        return [json.loads(r[0]) for r in self.user.execute(
            "SELECT data FROM prefs WHERE id GLOB 'portfolio.entry.*' AND rowid>? ORDER BY rowid",
            (after,))]

    def valuations(self):
        return [json.loads(r[0]) for r in self.user.execute(
            "SELECT data FROM prefs WHERE id GLOB 'portfolio.equity.*' ORDER BY id")]

    def last_valuation(self):
        row = self.user.execute("""SELECT rowid,data FROM prefs
            WHERE id GLOB 'portfolio.equity.*' ORDER BY id DESC LIMIT 1""").fetchone()
        return (row[0],json.loads(row[1])) if row else (0,None)

    def bought_today(self, day):
        # 仅能识别已手动记录的当日买入，不能推断券商的实际可卖数。
        bought = {}
        for row in self.user.execute("SELECT data FROM prefs WHERE id LIKE ?",
                                     (f"portfolio.entry.{day}.%",)):
            item = json.loads(row[0])
            if item["kind"] == "buy":
                c = item["code"]
                bought[c] = bought.get(c, 0) + item["quantity"]
        return bought

    def positions(self, day):
        rows = self.watchlist()
        overrides = self.setting("sellable."+str(day),{})
        bought = self.bought_today(day)
        for w in rows:
            c = w["code"]
            w["manualFree"] = c in overrides
            w["sellable"] = min(w["shares"],overrides.get(c,max(0,w["shares"]-bought.get(c,0))))
        return rows

    def calibrate(self, data, at):
        code = code_of(data["code"])
        row = self.user.execute("SELECT shares FROM watch WHERE active=1 AND code=?", (code,)).fetchone()
        if not row or not row[0] or data.get("before")!=row[0] or data.get("day")!=str(at.date()):
            raise ValueError("日期或持仓已变化，请重新核对")
        raw = str(data.get("quantity","")).strip()
        key = "sellable."+str(at.date())
        limits = self.setting(key,{})
        if not raw:
            limits.pop(code,None)
        elif re.fullmatch(r"[0-9]{1,9}",raw) and int(raw)<=row[0]:
            limits[code] = int(raw)
        else:
            raise ValueError("可卖数量须为整数且不能超过持仓")
        self.set_setting(key,limits)

    def movement(self, data, commit=False):
        """预览、确认共用同一套计算。过期表单和重复提交不能二次记账。"""
        f = self.setting("portfolio.funds")
        if not f or data.get("version") != f["updated"]:
            raise ValueError("请先核对最新仓位设置，再重新打开记账窗口")
        kind = data.get("kind")
        at = now()
        day = date.fromisoformat(data.get("day") or at.date().isoformat())
        if day > at.date():
            raise ValueError("不能记录未来的转账或成交")
        manual = f["mode"] == "manual"
        entry = dict(kind=kind, time=at.isoformat(), day=day.isoformat())
        if kind in ("in", "out"):
            cash = amount(data.get("amount"), "转账金额")
            if cash <= 0:
                raise ValueError("转账金额须大于零")
            if kind == "out":
                cash = -cash
            f["principal"] += cash
            if manual:
                f["assets"] += cash
        elif kind in ("buy", "sell"):
            code = code_of(data["code"])
            row = self.user.execute("SELECT * FROM watch WHERE active=1 AND code=?", (code,)).fetchone()
            if not row or (row["shares"],row["cost"]) != (data.get("before"),data.get("basis")):
                raise ValueError("持仓已变化，请重新核对")
            qty = str(data.get("quantity",""))
            if not re.fullmatch(r"[1-9][0-9]{0,8}",qty):
                raise ValueError("成交数量须为正整数")
            qty = int(qty)
            price = amount(data.get("price"), "成交均价", precision=4)
            fees = amount(data.get("fees"), "实际总费用")
            gross = (qty*price+50)//100
            if not 0 < price <= 10**10 or not 0 < gross < 10**14:
                raise ValueError("请核对成交价格与金额")
            shares = row["shares"] + (qty if kind == "buy" else -qty)
            if not 0 <= shares <= 100000000:
                raise ValueError("减仓不能超过持有数量，持仓上限为一亿")
            if kind == "buy":
                cash = -gross-fees
                # 买入费计入移动加权成本，持仓单位成本以万分之一元表示。
                cost = (row["cost"]*row["shares"]-cash*100+shares//2)//shares
                if not 0 < cost <= 10**10:
                    raise ValueError("请核对含费单位成本")
            else:
                cash = gross-fees
                cost = row["cost"] if shares else 0
                entry["realized"] = cash-(row["cost"]*qty+50)//100
            if manual:
                # 券商快照不具备各持仓原估值，成交后由用户核对全账户市值。
                market = amount(data.get("market"), "成交后总市值")
                f["assets"] += market-f["market"]+cash
                f["market"] = market
            entry.update(code=code, name=row["name"], quantity=qty, price=price, fees=fees,
                         before=row["shares"], shares=shares, cost=cost)
        else:
            raise ValueError("请选择资金或持仓变动类型")
        f["available"] += cash
        if f["available"] < 0:
            raise ValueError("可用资金不足，请核对金额和费用")
        if max(abs(f["principal"]),f["available"],f.get("assets",0)) >= 10**14:
            raise ValueError("金额超出范围，请核对")
        f["updated"] = entry["time"]
        entry.update(cash=cash, available=f["available"], principal=f["principal"], assets=f.get("assets"))
        if commit:
            with self.user:
                if kind in ("buy","sell"):
                    key = "sellable."+str(at.date())
                    limits = self.setting(key,{})
                    if code in limits:
                        if shares==0 or day!=at.date():
                            limits.pop(code)
                        elif kind=="sell":
                            limits[code] = max(0,limits[code]-qty)
                        self._put_setting(key,limits)
                    self.user.execute("""UPDATE watch SET shares=?,cost=?,
                        loss=CASE WHEN ?=0 THEN NULL ELSE loss END WHERE code=?""",(shares,cost,shares,code))
                    self.user.execute("INSERT INTO position_log(code,time,shares,cost) VALUES(?,?,?,?)",
                                      (code,entry["time"],shares,cost))
                self._put_setting("portfolio.funds",f)
                self.user.execute("INSERT INTO prefs VALUES (?,?)",
                                  (f"portfolio.entry.{day}.{entry['time']}",dump(entry)))
        return entry

    def cached(self, key, default=None):
        row = self.market.execute("SELECT data FROM cache WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def cache(self, key, data):
        with self.market:
            self.market.execute("""INSERT INTO cache VALUES(?,?,?)
                  ON CONFLICT(id) DO UPDATE SET data=excluded.data,time=excluded.time""",
                  (key,dump(data),now().isoformat(timespec="seconds")))

    def watchlist(self):
        return [dict(r) for r in self.user.execute(
            "SELECT * FROM watch WHERE active=1 ORDER BY (shares>0) DESC,rowid")]

    def save_watch(self, payload, quote, at, calendar):
        code = code_of(payload["code"])
        if not quote or quote["code"] != code:
            raise ValueError("请先载入该证券的有效行情")
        size = decimal_num(payload.get("shares") or 0)
        cost = scale(payload.get("cost") or 0)
        if size < 0 or size > 100000000 or size != int(size) or cost < 0 or cost > 10**10:
            raise ValueError("请检查份额与成本，份额需为非负整数")
        if size > 0 and cost == 0:
            raise ValueError("录入持仓时请填写每股或每份成本")
        if not size:
            cost = 0
        def limit(key):
            value = payload.get(key)
            if value is None or value == "":
                return None
            x = scale(value)
            if not 0 < x <= 10**10:
                raise ValueError("价格提醒值应大于零")
            return x
        above, below = limit("above"), limit("below")
        if above and below and above <= below:
            raise ValueError("上穿价格应高于下穿价格")
        loss = payload.get("loss")
        loss = float(decimal_num(loss)) if loss not in (None,"") and size else None
        if loss is not None and not 0 < loss < 100:
            raise ValueError("回撤提醒请输入 0 到 100 之间的正数")
        old = self.user.execute("SELECT * FROM watch WHERE code=?", (code,)).fetchone()
        if (not old or not old["active"]) and len(self.watchlist()) >= 100:
            raise ValueError("首版自选池上限为 100 只")
        group = str(payload.get("groupname") or "").strip() or "默认分组"
        if len(group) > 20:
            raise ValueError("分组名最多 20 个字")
        names = self.group_names()
        if group not in names:
            names.append(group)
        valid = quality(quote,at,calendar) == "有效" and phase(at,calendar) == "连续竞价"
        with self.user:
            # 与自选记录一起提交，取消或保存失败时不创建空组。
            if names != self.setting("watch.groups", []):
                self._put_setting("watch.groups", names)
            self.user.execute("""INSERT INTO watch VALUES (?,?,1,?,?,?,?,?,?,?,?)
                ON CONFLICT(code) DO UPDATE SET name=excluded.name, active=1,
                shares=excluded.shares,cost=excluded.cost,above=excluded.above,
                below=excluded.below,loss=excluded.loss,groupname=excluded.groupname,
                baseline=excluded.baseline,last_time=excluded.last_time""",
                (code,quote["name"],int(size),cost,above,below,loss,group,
                 quote["price"] if valid else None, quote["time"] if valid else None))
            if not old or (size,cost) != (old["shares"],old["cost"]):
                if size or (old and old["shares"]):
                    # 直接改仓没有对应现金流水。下一次估值从新的基线开始。
                    self._put_setting("portfolio.positionRevision",at.isoformat())
                key = "sellable."+str(at.date())
                limits = self.setting(key,{})
                if code in limits and old and int(size)!=old["shares"]:
                    limits.pop(code)
                    self._put_setting(key,limits)
                self.user.execute("INSERT INTO position_log(code,time,shares,cost) VALUES(?,?,?,?)",
                                  (code,at.isoformat(),int(size),cost))

    def archive(self, code):
        with self.user:
            row = self.user.execute("SELECT shares FROM watch WHERE code=?", (code,)).fetchone()
            if row and row[0]:
                raise ValueError("仍有持仓，请先核对持仓数量")
            self.user.execute("UPDATE watch SET active=0 WHERE code=?", (code,))

    def accept(self, values, at, calendar):
        events = []
        watched = {w["code"]:w for w in self.watchlist()}
        with self.user, self.market:
            for c,q in values.items():
                old = self.cached(c)
                if old and old["time"] > q["time"]:
                    continue
                self.market.execute("""INSERT INTO cache VALUES(?,?,?)
                      ON CONFLICT(id) DO UPDATE SET data=excluded.data,time=excluded.time""",
                      (c,dump(q),q["time"]))
                w = watched.get(c)
                if not w or phase(at,calendar) != "连续竞价" or quality(q,at,calendar) != "有效":
                    continue
                if phase(datetime.fromisoformat(q["time"]), calendar) != "连续竞价":
                    continue
                if w["last_time"] and w["last_time"] >= q["time"]:
                    continue
                before, price = w["baseline"], q["price"]
                # 休眠、午休、断线之后先重建基线，不能把中间缺失的走势当作实时穿越。
                continuous = before and (datetime.fromisoformat(q["time"]) -
                                         datetime.fromisoformat(w["last_time"])).total_seconds() <= 180
                messages = []
                if continuous:
                    if w["above"] and before < w["above"] <= price:
                        messages.append(f'上穿 {w["above"]/10000:g} 元')
                    if w["below"] and before > w["below"] >= price:
                        messages.append(f'下穿 {w["below"]/10000:g} 元')
                    if w["loss"] and before > round(w["cost"]*(1-w["loss"]/100)) >= price:
                        messages.append(f'相对成本亏损达到 {w["loss"]:g}%')
                self.user.execute("UPDATE watch SET baseline=?,last_time=?,name=? WHERE code=?",
                                  (price,q["time"],q["name"],c))
                for label in messages:
                    text = f'{q["name"]} {label} · 现价 {price/10000:g}'
                    result = self.user.execute("""INSERT INTO alerts(code,time,text) VALUES(?,?,?)
                                                ON CONFLICT DO NOTHING""",(c,q["time"],text))
                    if result.rowcount:
                        events.append(text)
        return events

    def alerts(self):
        return [dict(r) for r in self.user.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT 80")]

    def mark_seen(self):
        with self.user:
            self.user.execute("UPDATE alerts SET seen=1 WHERE seen=0")

    def has_report(self, key):
        return self.user.execute("SELECT 1 FROM reports WHERE task_key=?", (key,)).fetchone() is not None

    def new_report(self, task_key, slot, at, local_text, context, note, cloud, study=None):
        with self.user:
            cursor = self.user.execute("""INSERT INTO reports
               (task_key,slot,title,created,local_text,context,analysis,source,note,status)
               VALUES(?,?,?,?,?,?,'','本地',?,?) ON CONFLICT(task_key) DO NOTHING""",
               (task_key,slot["id"],slot["name"],at.isoformat(timespec="seconds"),local_text,
                context,note,"解读中" if cloud else "完成"))
            if not cursor.rowcount:
                return None
            if study is not None:
                # 与简报原子保存，跟踪、忽略和提醒单独记录，避免改写历史建议。
                self._put_setting("study."+str(cursor.lastrowid),dict(study,id=cursor.lastrowid,
                    title=slot["name"],kind=slot.get("kind","")))
            return cursor.lastrowid

    def latest_study(self):
        row = self.user.execute("""SELECT p.data FROM reports r JOIN prefs p
            ON p.id='study.'||r.id ORDER BY r.id DESC LIMIT 1""").fetchone()
        return json.loads(row[0]) if row else None

    def recent_studies(self):
        return [json.loads(r[0]) for r in self.user.execute("""SELECT p.data FROM reports r
            JOIN prefs p ON p.id='study.'||r.id ORDER BY r.id DESC LIMIT 60""")]

    def study_timeline(self, rid):
        # 冷却期会合并提醒，事件只表示本机已记下的提醒，不能还原全部观察。
        prefix = f"study.event.{int(rid)}."
        events = {}
        for key,data in self.user.execute("SELECT id,data FROM prefs WHERE id GLOB ? ORDER BY id",(prefix+"*",)):
            code,stamp = key[len(prefix):][:9],key[len(prefix)+10:]
            events.setdefault(code,[]).append(dict(time=stamp,label=json.loads(data)))
        return events

    def study_events(self, rid):
        # 效果追踪仍只取每个代码首次入库的提醒，复盘观察不参与统计。
        return {c:(rows[0]["label"],rows[0]["time"]) for c,rows in self.study_timeline(rid).items()}

    def research_log(self):
        return [json.loads(r[0]) for r in self.user.execute(
            "SELECT data FROM prefs WHERE id GLOB 'research.ai.*' ORDER BY id DESC LIMIT 60")]

    def study_for(self, task_key):
        row = self.user.execute("SELECT id FROM reports WHERE task_key=?", (task_key,)).fetchone()
        return self.setting("study."+str(row[0])) if row else None

    def study_alert(self, study, item, label, at, cooldown):
        code = item["code"]
        times = self.setting("study.alerts."+str(at.date()),{})
        key = code+"."+label
        if key in times and (at-datetime.fromisoformat(times[key])).total_seconds()<60*cooldown:
            return False
        times[key] = at.isoformat()
        text = f'{item["name"]} · {label} · 计划 #{study["id"]}，请核对行情和账户'
        with self.user:
            self.user.execute("INSERT INTO alerts(code,time,text) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                              (code,at.isoformat(),text))
            self._put_setting("study.alerts."+str(at.date()),times)
            self._put_setting(f'study.event.{study["id"]}.{code}.{at.isoformat()}',label)
        return True

    def complete_report(self, rid, analysis, source, note, research=None):
        with self.user:
            self.user.execute("""UPDATE reports SET analysis=?,source=?,note=?,status='完成'
                               WHERE id=?""", (analysis,source,note,rid))
            if research:
                self._put_setting(research["id"],research)

    def reports(self):
        return [dict(r,study=json.loads(r["study"]) if r["study"] else None) for r in self.user.execute(
            """SELECT r.*,p.data study FROM reports r LEFT JOIN prefs p ON p.id='study.'||r.id
                ORDER BY r.id DESC LIMIT 60""")]
