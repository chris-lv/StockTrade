"""Qt 主线程负责状态与 SQLite。耗时请求在独立工作线程完成。"""
import json
from datetime import datetime
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication

import brief_review
import market
import mcp_access
import performance
import public_research
import reports
import research
import strategy
import strategy_compare
from chart_formula import evaluate
from mcp_access import APP_VERSION
from storage import dump


class Desk(QObject):
    state = Signal(str)
    result = Signal(str, str)
    notice = Signal(str, str)
    finished = Signal(object, object, str)
    notify = Signal(str, str)

    def __init__(self, store, key_editor):
        super().__init__()
        self.db = store
        self.cfg = reports.configured(store.setting("config",reports.defaults()))
        self.calendar = market.checked_calendar(store.cached("calendar",{}))
        self.enabled_at = datetime.fromisoformat(store.setting("enabledAt",market.now().isoformat()))
        self.keys = reports.Keys()
        self.key_editor = key_editor
        self.busy = set()
        self.pending = set()
        self.tasks = {}
        self.focus = market.INDICES[0]
        self.chart_rows = []
        self.tick_time = 0
        self.last_state = ""
        self.warning = ""
        self.sync_note = ""
        self.pool_day = store.cached("pool.screen",{}).get("day","")
        self.study = store.latest_study()
        self.brief_id = None
        self.fresh = {}
        self.received = {}
        self.samples = {}
        self.minute_slot = None
        self.pool_view = "screen"
        self.research_focus = ""
        self.lab_open = False
        self.public_revision = 0
        self.backup_attempt = ""
        self.has_tray = False
        self.finished.connect(self.finish, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(2000)

    def codes(self):
        codes = [*market.BENCH,self.focus,*[r["code"] for r in self.db.watchlist()]]
        if self.study and str(market.now().date()) in (self.study["created"][:10],self.study["day"]):
            for row in self.study["items"]:
                codes.append(row["code"])
                if row.get("sector"):
                    codes.append(row["sector"])
        return list(dict.fromkeys(codes))

    def latest(self, codes):
        return {c:q for c in codes if (q:=self.db.cached(c)) is not None}

    def snapshot(self):
        at = market.now()
        calendar_end, calendar_next = market.calendar_status(at,self.calendar)
        qs = self.latest(self.codes())
        watched = self.db.positions(at.date())
        for q in qs.values():
            q["quality"] = market.quality(q,at,self.calendar)
            q["cached"] = self.received.get(q["code"])!=q["received"]
        return dict(version=APP_VERSION,config=self.cfg,chartDefaults=reports.CHART_COLORS,at=at.isoformat(timespec="seconds"),
                    templates=reports.presets(),manual=reports.MANUAL,
                    phase=market.phase(at,self.calendar),indices=market.INDICES,
                    quotes=qs,watch=watched,alerts=self.db.alerts(),study=self.today(at,watched),
                    poolDay=self.pool_day,poolTarget=reports.pool_day(at,self.calendar),syncNote=self.sync_note,
                    calendarNeed=market.calendar_needed(at,self.calendar),lastBackup=self.db.setting("backup.at",""),
                    groups=self.db.group_names(), funds=self.db.setting("portfolio.funds"),
                    movements=self.db.movements(),
                    reports=self.db.reports(),busy=sorted(self.busy),warning=self.warning,
                    providers={"local":"本地摘要",**reports.PROVIDERS},
                    keyStatus={k:("无需密钥" if k=="ollama" else "系统密钥库" if self.db.setting("saved."+k,False) else (
                        "会话" if k in self.keys.session else "未配置"))
                               for k in reports.PROVIDERS},
                    tray=self.has_tray,calendarEnd=calendar_end,calendarNext=calendar_next,
                    mcp=mcp_access.settings(),
                    location=str(self.db.root))

    def today(self, at, watched):
        if not self.study:
            return None
        flags = self.db.setting("study.flags."+str(self.study["id"]),{})
        return reports.live_plan(self.study,at,self.calendar,self.fresh,watched,
            self.db.setting("portfolio.funds"),self.cfg["plan"],self.samples,flags)

    def remember_review(self, plan, at):
        if not plan or not plan["items"]:
            return
        key = "study.review."+str(plan["id"])
        before = self.db.setting(key,{})
        after = brief_review.observe(before,plan,at,self.fresh,self.calendar,self.samples)
        if after!=before:
            self.db.set_setting(key,after)

    def review_quotes(self, at, minutes=True):
        plan = self.today(at,self.db.positions(at.date()))
        # 先记实际复核，再执行跨简报冷却。没有提醒时仍可回看条件变化。
        self.remember_review(plan,at)
        if not plan or market.phase(at,self.calendar)!="连续竞价":
            return
        for row in plan["items"]:
            if row["signal"] and self.db.study_alert(plan,row,row["status"],at,self.cfg["cooldown"]):
                self.inform("StockTrade · 计划复核",row["status"]+"，请在应用内核对。")
                self.notice.emit(row["name"]+" · "+row["status"],"info")
        slot = (plan["id"],at.strftime("%Y%m%d%H%M"))
        if (not minutes or self.minute_slot==slot or "minutes" in self.busy or
                plan["day"]!=str(at.date()) or not plan["start"]<=at.strftime("%H:%M")<plan["end"]):
            return
        codes = [r["code"] for r in plan["items"] if r["side"]=="buy" and not r["ignored"]
                 and r["qty"] and market.quality(self.fresh.get(r["code"]),at,self.calendar)=="有效"]
        if not codes:
            return
        self.minute_slot = slot
        def done(data):
            if self.minute_slot==slot:
                self.samples = data
                self.review_quotes(market.now(),False)
        self.launch("minutes",lambda:market.minute_checks(codes,at),done,lambda _:done({}))

    def send(self):
        self.state.emit(dump(self.snapshot()))

    def launch(self, name, work, ok, fail=None):
        if name in self.busy:
            return False
        self.busy.add(name)
        self.tasks[name] = (ok,fail)
        def execute():
            try:
                data = work()
            except Exception as error:
                # 只暴露本应用控制的错误文本，避免网络报文、密钥和路径进入界面或日志。
                detail = str(error)
                trusted = ("请","未","模型","交易日历","BaoStock ","20","暂无")
                message = detail if type(error) is ValueError and detail.startswith(trusted) else (
                    "请求未完成，请检查网络、数据源或系统密钥库")
                self.finished.emit(name,None,message[:130])
            else:
                self.finished.emit(name,data,"")
        Thread(target=execute,daemon=True,name="stocktrade-"+name).start()
        return True

    @Slot(object, object, str)
    def finish(self,name,data,error):
        self.busy.discard(name)
        done,failed = self.tasks.pop(name)
        try:
            if error:
                if failed:
                    failed(error)
                else:
                    self.notice.emit(error,"error")
            else:
                done(data)
        except Exception:
            self.notice.emit("处理数据失败，请检查本地空间和数据格式","error")
        self.send()

    def tick(self):
        at = market.now()
        mark = at.strftime("%Y%m%d%H%M")
        changed = mark != self.last_state
        if changed:
            self.maintenance(at)
        self.last_state = mark
        # 竞价结束后再取一次，午休和盘后不持续轮询。
        settled = (changed and at.strftime("%H:%M") in ("11:31","15:01")
                   and market.trading_day(at.date(),self.calendar))
        if self.cfg["auto"] and (settled or (
                market.phase(at,self.calendar) in ("开盘准备","连续竞价","收盘竞价")
                and monotonic()-self.tick_time >= self.cfg["interval"])):
            self.refresh()
            changed = True
        if self.cfg["schedule"]:
            for key,slot in reports.due(at,self.cfg,self.calendar,self.enabled_at,
                                      lambda k:k in self.pending or self.db.has_report(k)):
                self.report(slot,key,self.cfg["cloudSchedule"],"")
                changed = True
        if changed:
            self.send()

    def maintenance(self, at):
        # 每分钟只检查一次，补报沿用简报唯一键，重启不会重复调用模型。
        today,clock = str(at.date()),at.strftime("%H:%M")
        cfg = self.cfg
        if cfg["dailyBackup"] and self.backup_attempt!=today and self.db.setting("backup.at","")[:10]!=today:
            self.backup_attempt = today
            try:
                self.db.backup()
                self.db.set_setting("backup.at",at.isoformat(timespec="seconds"))
            except Exception:
                self.notice.emit("本日备份失败，请检查空间和文件权限并手动备份","error")
        if ("bao" not in self.busy and cfg["autoCalendar"] and market.calendar_needed(at,self.calendar)
                and self.db.cached("calendar.attempt")!=today):
            self.db.cache("calendar.attempt",today)
            self.sync("calendar",quiet=True)
        if not cfg["schedule"] or market.trading_day(at.date(),self.calendar) is not True:
            return
        # 补充分析只跟随仍启用的同类时段，删除预设不会留下后台任务。
        enabled = [s for s in cfg["slots"] if s["enabled"]]
        mornings = [s for s in enabled if s["kind"]=="morning"]
        closes = [s for s in enabled if s["kind"]=="close"]
        def done(name):
            key = today+":"+name
            return key in self.pending or self.db.has_report(key)
        def supplement(name,title):
            self.report(dict(reports.MANUAL,id=name,name=title),today+":"+name,False,"")
        if (cfg["startCheck"] and mornings and "09:30"<=clock<"11:30" and not done("start")
                and not any(done(s["id"]) for s in mornings)):
            nearby = any(0 <= (reports.target_time(at,s)-at).total_seconds() <= 600 for s in enabled)
            if not nearby and not reports.due(at,cfg,self.calendar,self.enabled_at,lambda k:False):
                supplement("start","开盘后补充分析")
        if not (cfg["closeCheck"] and closes and "15:01"<=clock<"22:00"):
            return
        if self.pool_day!=today:
            last = self.db.cached("screen.attempt")
            if "bao" not in self.busy and (not last or (at-datetime.fromisoformat(last)).total_seconds()>=900):
                self.db.cache("screen.attempt",at.isoformat())
                self.sync("screen",quiet=True)
        elif not done("review"):
            originals = [study for s in closes if (study:=self.db.study_for(today+":"+s["id"]))]
            if originals and all(study["poolDay"]!=today for study in originals):
                supplement("review","日线补充复盘")

    def inform(self,title,body):
        if self.cfg["notify"]:
            self.notify.emit(title,body[:120])

    def receive_quotes(self, codes, data):
        for message in self.db.accept(data,market.now(),self.calendar):
            self.inform("StockTrade · 条件提醒",message)
            self.notice.emit(message,"info")
        # 请求可能乱序完成。只将本次真正写入的快照标为新取，缓存不参加本轮信号计算。
        accepted = {c:q for c,q in data.items() if q==self.db.cached(c)}
        for c in codes:
            if c in accepted:
                self.received[c] = accepted[c]["received"]
            elif c not in data:
                self.received.pop(c,None)
                self.fresh.pop(c,None)
        return accepted

    def refresh(self):
        if "quotes" in self.busy:
            return
        self.tick_time = monotonic()
        codes = self.codes()
        def done(data):
            self.fresh = self.receive_quotes(codes,data)
            self.review_quotes(market.now())
            if market.phase(market.now(),self.calendar) in ("已收盘","沪深盘后"):
                self.record_valuation()
            missing = len(codes)-len(self.fresh)
            self.warning = f"{missing} 项行情未更新，保留已有快照" if missing else ""
            if not data:
                self.warning = "行情源未返回数据，显示本地缓存，相关提醒暂停"
        self.launch("quotes",lambda:market.quotes(codes,calendar=self.calendar), done, lambda msg:done({}))

    def save_chart(self,chart):
        key = "chart."+chart["code"]
        if not market.prefer_chart(chart,self.db.cached(key)):
            return False
        self.db.cache(key,chart)
        return True

    def show_chart(self,chart):
        # 只用界面实际收到的这份日线，后台同步更新缓存不改变当前公式样本。
        self.chart_rows = chart["rows"]
        self.result.emit("chart",dump(chart))

    def load_intraday(self, raw):
        code = market.code_of(raw)
        if code!=self.focus:
            return
        key = "intraday."+code
        cached = self.db.cached(key)

        def show(data):
            # 日线公式只读 chart_rows，分时和盯盘采样也各自独立。
            if self.focus==code:
                self.result.emit("intraday",dump(data))

        def fallback(issue):
            if cached:
                show(dict(cached,cached=True,issue=" · ".join(filter(None,(issue,cached.get("issue"))))))
            else:
                show(dict(code=code,day="",time="",source="腾讯行情",prev=None,rows=[],issue=issue))

        def ready(data):
            # 同日不允许旧报价或缺掉已有分钟的响应覆盖较完整的曲线。
            if cached and not market.prefer_intraday(data,cached):
                fallback("返回的分时较旧，保留此前快照")
                return
            self.db.cache(key,data)
            show(data)

        if cached:
            show(dict(cached,cached=True))
        self.launch(key,lambda:market.intraday(code,self.calendar),ready,
                    lambda msg:fallback("分时更新失败，显示上次数据" if cached else msg))

    @Slot(str,result=str)
    def evaluateLines(self,payload):
        # 草稿预览与正式绘图共用计算，结果不写行情缓存，也不进入模型上下文。
        try:
            expressions = json.loads(payload)
        except ValueError:
            return "[]"
        if not isinstance(expressions,list) or len(expressions)>6:
            return "[]"
        result = []
        for expression in expressions:
            try:
                result.append(dict(values=evaluate(expression,self.chart_rows)))
            except ValueError as exc:
                result.append(dict(values=[],error=str(exc)))
        return dump(result)

    def load_chart(self,raw):
        code = market.code_of(raw)
        self.focus = code
        cache = self.db.cached("chart."+code)
        self.show_chart(dict(cache,cached=True) if cache else dict(code=code,rows=[],mode="",time=""))
        def work():
            quote = market.quotes([code],calendar=self.calendar)
            try:
                chart = market.candles(code,self.calendar)
            except Exception:
                chart = None
            return quote,chart
        def ready(pair):
            quote,chart = pair
            self.receive_quotes([code],quote)
            saved = chart and self.save_chart(chart)
            if self.focus == code and saved:
                self.show_chart(chart)
            if self.focus == code and not quote:
                self.notice.emit("未取到最新报价，请核对市场、代码或网络","error")
            elif self.focus == code and not saved:
                self.notice.emit("日线未更新，保留已有数据","info")
        self.launch("chart."+code,work,ready)

    def pool(self,kind,data=None):
        if kind not in ("screen","liquid"):
            raise ValueError("无效的选股范围")
        if data:
            if kind=="screen":
                if data["day"]<self.pool_day:
                    raise ValueError("保留已同步的较新日线")
                # 只在跨日时保存旧行情。当天重刷和修改个人设置都不能移动比较基准。
                if self.pool_day and data["day"]>self.pool_day:
                    self.db.cache("pool.previous",self.db.cached("pool.screen"))
            source = "BaoStock" if kind=="screen" else "、".join(sorted({q["source"] for q in data["rows"]}))
            data.update(source=source,
                        fetched=market.now().isoformat(timespec="seconds"))
            self.db.cache("pool."+kind,data)
            if kind=="screen":
                self.pool_day = data["day"]
                if self.public_revision:
                    self.public_board()
                if self.lab_open:
                    self.ranking()
        current = data or self.db.cached("pool."+kind,dict(rows=[],day=""))
        if self.pool_view==kind:
            self.result.emit("pool",dump(dict(kind=kind,industries=reports.industry_strength(current),**current)))

    def public_board(self):
        # SQLite 在主线程读取。全榜排序和序列化放在工作线程，合并计算期间收到的更新。
        self.public_revision += 1
        if "public" in self.busy:
            return
        revision = self.public_revision
        target = reports.pool_day(market.now(),self.calendar) or ""
        pool = self.db.cached("pool.screen",{})
        previous = self.db.cached("pool.previous")
        def ready(raw):
            if revision!=self.public_revision:
                self.public_board()
            else:
                self.result.emit("publicResearch",raw)
        def failed(_):
            ready(dump(dict(error="no_sample",target_date=target,message="请同步日线池，获取有效的公开样本。")))
        self.launch("public",lambda:dump(public_research.board(pool,target,previous)),ready,failed)

    def sync_public(self, previous=False):
        target = market.historical_day(market.now(),self.calendar).isoformat()
        if previous and (not self.pool_day or self.pool_day>target):
            raise ValueError("请先同步有效的日线池")
        # 只依据已确认的交易日历向前回溯。补齐上期不会覆盖当前日线池。
        midnight = datetime.fromisoformat(self.pool_day if previous else target)
        prior = reports.pool_day(midnight,self.calendar) or ""
        if previous and not prior:
            raise ValueError("请先更新交易日历，确认上一个交易日")
        def ready(pool):
            if previous:
                self.db.cache("pool.previous",pool)
                self.public_board()
            else:
                self.pool("screen",pool)
                self.sync_note = ""
        def work():
            if previous:
                return public_research.fetch_pool(prior)
            return public_research.fetch_pool(target,prior)
        if not self.launch("bao",work,ready):
            raise ValueError("BaoStock 正在串行同步，请等待完成")

    def sync(self,kind,quiet=False):
        if kind=="liquid":
            daily = self.db.cached("pool.screen",dict(rows=[]))
            codes = [w["code"] for w in self.db.watchlist()]
            for r in sorted(daily["rows"], key=lambda x:-x["amount"]):
                if len(codes) >= 100:
                    break
                if r["code"] not in codes:
                    codes.append(r["code"])
            def sample():
                return dict(market.liquid_sample(codes,self.calendar),reference=daily.get("day",""))
            self.launch("liquid",sample,lambda d:self.pool(kind,d))
            return
        if kind not in ("calendar","screen"):
            raise ValueError("无效的数据请求")
        def done(data):
            if kind=="calendar":
                self.calendar.update(data)
                self.db.cache("calendar",self.calendar)
                if self.public_revision:
                    self.public_board()
                if not quiet:
                    end, note = market.calendar_status(market.now(),self.calendar)
                    summary = "本年交易日历未确认" if end=="未确认" else "交易日历覆盖至 "+end
                    self.notice.emit(summary+(" · "+note if note else ""),"info")
            else:
                self.pool(kind,data)
                self.sync_note = ""
                self.last_state = ""
        def failed(msg):
            if kind=="screen":
                self.sync_note = msg
            if not quiet:
                self.notice.emit(msg,"error")
        if not self.launch("bao",lambda:market.bao_request(kind,market.now(),self.calendar.copy()),done,failed):
            raise ValueError("BaoStock 正在串行同步，请等待完成")

    def day_recap(self, at):
        """在新计划接替之前，固定当日已有的复核证据，后续回看不重算这段摘要。"""
        day = str(at.date())
        plans,signals,alerts = 0,0,0
        for study in self.db.recent_studies():
            if day not in (study["day"],study["created"][:10]) or not study["items"]:
                continue
            rid = study["id"]
            history = self.db.setting(f"study.review.{rid}",{})
            events = self.db.study_timeline(rid)
            # 持仓在生成日也可能触线，必须按事件日期归属，不能只看买入复核日。
            codes = {c for c,rows in history.items()
                     if any(p["signal"] and p["time"][:10]==day for p in rows)}
            for code,rows in events.items():
                count = sum(e["time"][:10]==day for e in rows)
                if count:
                    codes.add(code)
                    alerts += count
            plans += 1
            signals += len(codes)
        if not plans:
            return ""
        return (f"\n\n当日复核 · 截至 {at:%H:%M} · 仅本机\n"
                f"近期留档中有 {plans} 份相关计划，{signals} 项有当日触发记录，记录提醒 {alerts} 次。"
                "同一标的按计划分别统计。缺记录不能排除触发，提醒也不代表成交。")

    def report(self,slot,key,cloud,question):
        cfg = self.cfg
        vendor = cfg["provider"]
        if cloud and vendor not in reports.PROVIDERS:
            raise ValueError("请先在设置中选择模型服务")
        if key:
            self.pending.add(key)
        job = "schedule."+slot["id"] if key else "manual"
        started = market.now()
        pool = self.db.cached("pool.screen")
        days = market.baseline_dates(started,self.calendar)
        cached = self.db.cached("sector.baseline",{})
        codes = list(dict.fromkeys([*market.INDICES,*market.SECTORS,
            *[s for _,s in market.SECTORS.values()],*reports.pool_codes(pool,started,self.calendar),
            *[w["code"] for w in self.db.watchlist()]]))
        def work():
            # 先补上一个交易日的公开样本，再取快照，减少等待造成的报价过期。
            baseline = market.sector_baseline(days,cached,self.calendar)
            return market.quotes(codes,calendar=self.calendar),baseline
        def ready(result):
            data,baseline = result
            self.pending.discard(key)
            if baseline and baseline!=cached:
                self.db.cache("sector.baseline",baseline)
            data = self.receive_quotes(codes,data)
            at = market.now()
            if key and (not self.cfg["schedule"] or cfg is not self.cfg or not key.startswith(str(at.date()))):
                return
            record = {}
            latest = self.latest(codes)
            local,context,msg = reports.local_report(slot,at,self.calendar,latest,
                self.db.positions(at.date()),cfg,data,question,pool,self.db.setting("portfolio.funds"),
                self.db.bought_today(at.date()),baseline,record)
            allow = cloud and self.cfg is cfg and any(c in data for c in market.INDICES)
            reason = "无可用指数快照或设置已变更，未调用云端" if cloud and not allow else ""
            # 云端提示词已单独生成，复盘摘要只附在本机存档中。
            if at.hour>=15 or slot["kind"] in ("midday","afternoon","close"):
                local += self.day_recap(at)
            rid = self.db.new_report(key,slot,at,local,context,reason,allow,record)
            if not rid:
                return
            self.study = self.db.latest_study()
            self.samples,self.minute_slot = {},None
            self.fresh = {c:q for c,q in data.items() if q==latest.get(c)}
            self.review_quotes(at)
            if slot["kind"]=="close":
                self.last_state = ""
            def present(text=""):
                # 锁屏通知不展示证券名称、金额及数量。
                headline = next((s for s in local.splitlines() if s.startswith("操作计划 · ")), "报告已生成")
                self.inform(reports.KINDS[slot["kind"]],headline+" 请在应用内核对。")
                self.notice.emit(text or slot["name"]+"已生成","info")
            if allow:
                model = reports.model_for(cfg,"schedule" if key else "manual")
                targets = []
                if cfg["trackBrief"]:
                    snapshots = {c:q for c,q in data.items() if latest.get(c)==q}
                    msg,targets = research.brief_prompt(msg,snapshots,pool,at,self.calendar)
                def save(analysis="",error=""):
                    source = reports.PROVIDERS[vendor]+" · "+model if analysis else "本地"
                    study = None
                    if targets and analysis:
                        analysis,items = research.split_brief(analysis,targets)
                        if items:
                            stamp = market.now().isoformat(timespec="microseconds")
                            study = dict(id="research.ai."+stamp,created=stamp,day=targets[0]["time"][:10],
                                title=f"简报 #{rid}",source=source,codes=[x["code"] for x in items],
                                question="",items=items,text="")
                        else:
                            error = "简报方向未通过校验，不计入追踪"
                    self.db.complete_report(rid,analysis,source,error,study)
                    present("已保留本地摘要，"+error if error else "")
                self.launch("ai."+str(rid), lambda:reports.generate(vendor,model,msg,self.keys,cfg["profiles"][vendor]),
                            save,lambda message:save(error=message))
            else:
                present()
        if not self.launch(job,work,ready,lambda msg:ready(({},{}))):
            self.pending.discard(key)
            if not key:
                raise ValueError("正在生成报告，请稍候")

    def ranking(self):
        flagged = research.event_scores(self.db.cached("lab.events",{}),market.now())
        result = research.rank(self.db.cached("pool.screen",{}),self.db.watchlist(),
            self.db.setting("portfolio.funds"),self.db.setting("lab.mix",research.WEIGHTS),flagged,self.research_focus)
        self.result.emit("ranking",dump(result))
        return result

    def public_view(self, refresh):
        self.lab_open = True
        cached = self.db.cached("lab.public",{})
        self.result.emit("feeds",dump(cached))
        self.ranking()
        if not refresh:
            return
        day = str(market.historical_day(market.now(),self.calendar))
        def ready(data):
            self.db.cache("lab.public",data)
            self.result.emit("feeds",dump(data))
        self.launch("feeds",lambda:research.refresh_public(day,cached,self.calendar),ready)

    def diagnose(self, raw):
        if "diagnose" in self.busy:
            raise ValueError("请等待上一只标的分析完成")
        code = market.code_of(raw)
        if code in market.BENCH:
            raise ValueError("请选择个股或行业 ETF")
        day = str(market.historical_day(market.now(),self.calendar))
        self.research_focus = code
        cached = self.db.cached("lab.stock."+code,{})
        self.result.emit("diagnosis",dump(cached or None))
        self.ranking()
        def ready(data):
            self.db.cache("lab.stock."+code,data)
            if "notices" in data:
                events = self.db.cached("lab.events",{})
                today = str(market.now().date())
                events = {c:d for c,d in events.items() if d["time"][:10]==today}
                events[code] = data["notices"]
                self.db.cache("lab.events",events)
            self.ranking()
            self.result.emit("diagnosis",dump(data))
        self.launch("diagnose",lambda:research.diagnosis(code,day,cached,self.calendar),ready)

    def analyze(self, req):
        cfg = self.cfg
        vendor = cfg["provider"]
        if vendor not in reports.PROVIDERS:
            raise ValueError("请先在偏好设置中选择模型并保存")
        if any(n.startswith("ai.") for n in self.busy):
            raise ValueError("请等待上一次模型解读完成")
        day = str(market.historical_day(market.now(),self.calendar))
        ranked = self.ranking()
        detail = None
        if req["kind"]=="stock":
            code = market.code_of(req["code"])
            detail = self.db.cached("lab.stock."+code,{})
            if (code!=self.research_focus or "diagnose" in self.busy or "bars" in detail.get("failed",[])
                    or detail.get("bars",{}).get("day")!=day or detail["bars"].get("issue")):
                raise ValueError("请先更新该标的已收盘日线")
            row = ranked["selected"] if ranked["day"]==day else None
            targets = [row or dict(code=code,name=detail.get("quote",{}).get("name",code),
                                   price=market.scale(detail["bars"]["close"]))]
            title = "个股诊断"
        else:
            codes = req.get("codes",[])
            allowed = {row["code"]:row for row in ranked["rows"] if row["score"] is not None}
            if (ranked["day"]!=day or not 1<=len(codes)<=5 or len(set(codes))!=len(codes)
                    or any(c not in allowed for c in codes)):
                raise ValueError("请同步最新日线，并选择 1 到 5 只有效候选")
            targets = [allowed[c] for c in codes]
            title = "候选比较"
        question = req.get("question","").strip()
        messages = research.prompt(targets,day,question,detail)
        model = reports.model_for(cfg,"research")
        def ready(text):
            now = market.now().isoformat(timespec="microseconds")
            record = dict(research.parse_analysis(text,targets),id="research.ai."+now,day=day,title=title,
                          created=now,source=reports.PROVIDERS[vendor]+" · "+model,question=question,
                          codes=[x["code"] for x in targets])
            self.db.set_setting(record["id"],record)
            self.result.emit("analysis",dump(record))
            self.notice.emit("研究结果已保存在本机" if record["items"] else "已保留原文，格式不完整，未计入统计","info")
        self.launch("ai.research",lambda:reports.generate(vendor,model,messages,self.keys,cfg["profiles"][vendor]),ready)

    def show_brief_review(self, rid, refresh=False):
        # 只接受当前历史列表内的报告 ID，证券代码和复核日期均从本机原档提取。
        studies = self.db.recent_studies()
        study = next((s for s in studies if s["id"]==rid),None)
        if type(rid) is not int or not study:
            raise ValueError("请重新选择有计划留档的简报")
        self.brief_id = rid
        at = market.now()
        latest = bool(self.study and self.study["id"]==rid)
        live = self.today(at,self.db.positions(at.date())) if latest else None
        history = self.db.setting(f"study.review.{rid}",{})
        events = self.db.study_timeline(rid)
        signals = brief_review.signal_codes(history,events)
        charts = {r["code"]:self.db.cached("chart."+r["code"]) for r in study["items"]
                  if r["code"] in signals}
        review = brief_review.build(study,at,self.calendar,history,events,
            self.db.setting(f"study.flags.{rid}",{}),charts,latest,live)

        # 盘后简报的计划日可能已滚到次日，仍需能直接回看当日上午的计划。
        dates = {study["created"][:10],study["day"]} - {""}
        related = []
        for other in studies:
            oid = other["id"]
            if oid==rid or (other["created"][:10] not in dates and other["day"] not in dates):
                continue
            alerts = self.db.study_timeline(oid)
            observed = brief_review.signal_codes(self.db.setting(f"study.review.{oid}",{}),alerts)
            related.append(dict(id=oid,title=other["title"],created=other["created"],day=other["day"],
                start=other["start"],end=other["end"],count=len(other["items"]),
                signals=len(observed),alerts=sum(map(len,alerts.values()))))
        self.result.emit("briefReview",dump(dict(review,related=related)))
        if not refresh or "briefReview" in self.busy:
            return
        pending = [r["code"] for r in review["items"] if r["code"] in signals and
                   r["next"]["anchor"] and r["next"]["day"] and r["next"]["day"]<=review["cutoff"]
                   and r["next"].get("change") is None and market.code_of(r["code"])==r["code"]]
        if not pending:
            self.notice.emit("暂无到期且缺少日线的标的","info")
            return
        calendar = self.calendar
        def ready(data):
            updated = sum(self.save_chart(data[c]) for c in pending if c in data and data[c]["code"]==c)
            if self.brief_id==rid:
                self.show_brief_review(rid)
            self.notice.emit(f"更新日线 {updated} / {len(pending)}，缺失日期不顺延","info")
        self.launch("briefReview",lambda:strategy.fetch_charts(pending,calendar),ready)

    def show_review(self, refresh=False):
        items = strategy.candidates(self.db)
        saved = self.db.setting("lab.outcomes",{})
        day = reports.pool_day(market.now(),self.calendar)
        codes = list(dict.fromkeys(x["code"] for x in items if x["eligible"] and x["id"] not in saved))
        charts = {c:self.db.cached("chart."+c) for c in codes}
        complete = strategy.review(items,charts,self.calendar,day or "",saved)
        if complete.keys()-saved.keys():
            self.db.set_setting("lab.outcomes",{**saved,**complete})
        self.result.emit("review",dump(dict(items=items,history=self.db.research_log(),day=day)))
        self.show_paper()
        if not refresh:
            return
        pending = list(dict.fromkeys(x["code"] for x in items if x["eligible"]
                       and x["outcome"]["note"] in ("待更新日线","日线不完整","基准日缺失","等待第 5 日")))
        if not pending or not day:
            self.notice.emit("暂无需要更新的日线，请检查交易日和到期时间","info")
            return
        def ready(data):
            updated = sum(self.save_chart(chart) for chart in data.values())
            self.show_review()
            self.notice.emit(f"日线更新 {updated} / {len(pending)}，未完成项保留原记录","info")
        self.launch("review",lambda:strategy.fetch_charts(pending,self.calendar),ready)

    def show_paper(self, refresh=False):
        book = self.db.setting("lab.paper")
        codes = [c for c,p in (book or {}).get("positions",{}).items() if p["qty"]]
        def show(quotes):
            self.result.emit("paper",dump(strategy.valuation(book,quotes,str(market.now().date()))))
        show(self.db.cached("lab.quotes",{}))
        if refresh and codes:
            def ready(data):
                old = self.db.cached("lab.quotes",{})
                data = {c:q for c,q in data.items() if c not in old or q["time"]>=old[c]["time"]}
                self.db.cache("lab.quotes",{**old,**data})
                self.show_paper()
                self.notice.emit(f"更新 {len(data)} / {len(codes)} 只模拟持仓报价","info")
            self.launch("paper",lambda:market.quotes(codes,calendar=self.calendar),ready)

    def paper(self, req):
        book = self.db.setting("lab.paper")
        if req["side"]=="start":
            if book:
                raise ValueError("模拟账户已开通")
            book = strategy.start_account(req["initial"])
        else:
            book = strategy.paper_change(book,req,market.now(),self.cfg["plan"])
        self.db.set_setting("lab.paper",book)
        self.show_paper()
        self.notice.emit("已更新独立模拟账本","info")

    def backtest(self, req):
        args = strategy.parameters(req)
        day = str(market.historical_day(market.now(),self.calendar))
        plan,code = self.cfg["plan"],args["code"]
        cached = self.db.cached("chart."+code)
        def work():
            try:
                chart = market.candles(code,self.calendar)
            except Exception:
                chart = None
            if not market.prefer_chart(chart,cached):
                chart = None
            if not chart and not cached:
                raise ValueError("暂无回测所需日线")
            series = chart or cached
            result = strategy.backtest(args,series,day,plan,self.calendar)
            result["comparison"] = strategy_compare.compare(args,series,day,plan,self.calendar)
            return chart,result
        def ready(pair):
            chart,result = pair
            if chart:
                self.save_chart(chart)
            self.result.emit("backtest",dump(dict(result,cached=not chart)))
        self.launch("backtest",work,ready,lambda msg:self.result.emit("backtestIssue",dump(msg)))

    def valuation_quotes(self):
        # 单股详情也会刷新报价。与账户页共用当前会话已接收的最新值，排除磁盘旧缓存。
        quotes = self.latest(w["code"] for w in self.db.watchlist() if w["shares"])
        return {c:q for c,q in quotes.items() if q.get("received") and self.received.get(c)==q["received"]}

    def record_valuation(self, *, confirmed=False, requested=False):
        # 估值是独立的附加记录，失败时不能让用户以为已入账的成交需要再提交。
        try:
            saved,message = performance.record(self.db,self.valuation_quotes(),market.now(),self.calendar,
                                               confirmed=confirmed)
            if requested:
                self.notice.emit(message,"info")
            elif saved:
                self.result.emit("performanceChanged","{}")
        except Exception:
            self.notice.emit("未能保存本次估值，请检查本机账本与磁盘空间","error")

    @Slot(str,str)
    def command(self,action,payload):
        try:
            v = json.loads(payload)
            if action=="init":
                self.send()
                self.refresh()
                self.load_chart(self.focus)
            elif action=="refresh":
                self.refresh()
                self.result.emit("refreshIntraday","{}")
            elif action=="copyMcp":
                # 剪贴板只接受本机生成的两种固定配置，网页不能指定可执行文件或任意文本。
                if v not in ({"format":"json"},{"format":"toml"}):
                    raise ValueError("请选择 Codex TOML 或通用 JSON")
                config = mcp_access.settings()
                if not config["available"]:
                    raise ValueError("未找到 MCP 入口，请先运行本机自检")
                QGuiApplication.clipboard().setText(config[v["format"]])
                self.notice.emit("已复制 MCP 配置，请在 AI 客户端中使用","info")
            elif action=="checkMcp":
                if not isinstance(v,dict) or set(v)!={"online"} or type(v["online"]) is not bool:
                    raise ValueError("请选择本机自检或行情源检测")
                self.launch("mcp",lambda:mcp_access.check(v["online"]),
                            lambda result:self.result.emit("mcpCheck",dump(result)))
            elif action=="chart":
                self.load_chart(v["code"])
            elif action=="intraday":
                self.load_intraday(v["code"])
            elif action=="research":
                self.public_view(v.get("refresh") is True)
            elif action=="publicResearch":
                self.public_board()
            elif action in ("syncPublic","publicPrevious"):
                self.sync_public(action=="publicPrevious")
            elif action=="weights":
                self.db.set_setting("lab.mix",research.weights(v))
                self.ranking()
                self.notice.emit("评分权重已保存并重新排序","info")
            elif action=="diagnose":
                self.diagnose(v["code"])
            elif action=="analyze":
                self.analyze(v)
            elif action=="article":
                if not research.valid_url(v["url"]) or not QDesktopServices.openUrl(QUrl(v["url"])):
                    raise ValueError("未能打开原文，请核对链接或系统浏览器")
            elif action=="briefReview":
                if type(v) is not dict or v.keys()-{"id","refresh"} or type(v.get("refresh",False)) is not bool:
                    raise ValueError("请核对简报复盘参数")
                self.show_brief_review(v.get("id"),v.get("refresh",False))
                if not v.get("refresh"):
                    return
            elif action=="review":
                self.show_review(v.get("refresh") is True)
            elif action=="paper":
                self.paper(v)
            elif action=="paperQuotes":
                self.show_paper(True)
            elif action=="backtest":
                self.backtest(v)
            elif action in ("performance","markPerformance"):
                if action=="markPerformance":
                    self.record_valuation(requested=True)
                # 完整流水仅由本机复盘页按需读取，不进入日常快照、研究或 MCP。
                self.result.emit("performance",dump(performance.review(
                    self.db,self.valuation_quotes(),market.now(),self.calendar)))
                return
            elif action=="previewMovement":
                # 未确认的预览不写库，也不触发整页快照刷新。
                try:
                    answer = dict(item=self.db.movement(v))
                except ValueError as exc:
                    answer = dict(error=str(exc))
                self.result.emit("movementPreview",dump(dict(seq=v["seq"], **answer)))
                return
            elif action=="recordMovement":
                entry = self.db.movement(v,commit=True)
                self.record_valuation(confirmed=entry["kind"] in ("buy","sell"))
                self.result.emit("recorded","{}")
                self.notice.emit("变动已记入本机，资金和仓位已更新","info")
            elif action=="calibrate":
                self.db.calibrate(v,market.now())
                self.result.emit("calibrated","{}")
                self.notice.emit("当日可卖数已更新，新计划按最新值测算","info")
            elif action=="track":
                if (not self.study or self.study["id"]!=v["id"] or
                        v["code"] not in {x["code"] for x in self.study["items"]}):
                    raise ValueError("计划已更新，请重新核对")
                key = "study.flags."+str(v["id"])
                flags = self.db.setting(key,{})
                flags[v["code"]] = v["ignore"] is True
                self.db.set_setting(key,flags)
            elif action=="saveFunds":
                # 资金独立保存在本机，不经过简报和云端设置的请求路径。
                self.db.save_funds(v)
                self.record_valuation(confirmed=True)
                self.result.emit("savedFunds","{}")
                self.notice.emit("仓位设置已保存","info")
            elif action=="saveWatch":
                code = market.code_of(v["code"])
                if code in market.BENCH:
                    raise ValueError("指数可在市场总览查看，请添加个股或 ETF")
                self.db.save_watch(v,self.db.cached(code),market.now(),self.calendar)
                self.notice.emit("自选和持仓已保存","info")
                self.result.emit("savedWatch",dump(code))
            elif action=="archive":
                self.db.archive(market.code_of(v["code"]))
            elif action=="seen":
                self.db.mark_seen()
            elif action=="pool":
                self.pool_view = v["kind"]
                self.pool(v["kind"])
            elif action=="sync":
                self.sync(v["kind"])
            elif action=="config":
                new = reports.validate(v)
                if (new["schedule"] and new["cloudSchedule"] and any(s["enabled"] for s in new["slots"])
                        and self.snapshot()["keyStatus"][new["provider"]]=="未配置"):
                    raise ValueError("自动调用前请先配置对应密钥")
                # 单条改时只重置该时段的补报起点，避免新增任务追发，或漏掉其他时段的补报。
                at = market.now()
                old = {s["id"]:s for s in self.cfg["slots"]}
                for row in new["slots"]:
                    prior = old.get(row["id"])
                    if not prior or prior["time"]!=row["time"] or prior["enabled"]!=row["enabled"]:
                        row["since"] = at.isoformat()
                    elif "since" in prior:
                        row["since"] = prior["since"]
                if new["schedule"] and (not self.cfg["schedule"]
                                         or (new["cloudSchedule"] and not self.cfg["cloudSchedule"])):
                    self.enabled_at = at
                    self.db.set_setting("enabledAt",self.enabled_at.isoformat())
                self.db.set_setting("config",new)
                self.cfg = new
                self.last_state = ""
                self.result.emit("savedConfig",dump(new))
                self.notice.emit("设置已生效","info")
            elif action=="key":
                vendor = v["vendor"]
                if vendor not in reports.PROVIDERS or vendor=="ollama":
                    raise ValueError("请先选择模型服务")
                choice = self.key_editor(reports.PROVIDERS[vendor])
                if choice:
                    token,persist = choice
                    self.keys.save(vendor,token,persist)
                    if persist:
                        self.db.set_setting("saved."+vendor,True)
                    self.notice.emit("密钥已存入系统密钥库" if persist else "密钥仅本次运行有效","info")
            elif action=="report":
                slot = next((s for s in [*self.cfg["slots"],reports.MANUAL] if s["id"]==v["slot"]),None)
                if not slot:
                    raise ValueError("时段已移除，请重新选择简报")
                question = str(v.get("question","")).strip()[:500]
                if "sk-" in question:
                    raise ValueError("请勿在问题中粘贴密钥")
                if any(b.startswith("ai.") for b in self.busy) and v.get("cloud"):
                    raise ValueError("已有云端报告正在处理")
                self.report(slot,None,v.get("cloud") is True,question)
            elif action=="backup":
                self.notice.emit("备份已校验 · "+self.db.backup(),"info")
                self.db.set_setting("backup.at",market.now().isoformat(timespec="seconds"))
            else:
                raise ValueError("操作不可用")
            if action in ("track","saveFunds","saveWatch","archive","recordMovement","config"):
                # 保存后即使立刻换了计划，也能回看忽略或失效。设置操作本身不产生行情信号。
                at = market.now()
                plan = self.today(at,self.db.positions(at.date()))
                if plan:
                    self.remember_review(dict(plan,items=[r for r in plan["items"] if not r["signal"]]),at)
        except ValueError as exc:
            self.notice.emit(str(exc)[:140],"error")
        except Exception:
            self.notice.emit("操作失败，请检查输入、系统密钥库或文件权限","error")
        self.send()
