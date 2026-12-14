"""Qt 主线程负责状态与 SQLite。耗时请求在独立工作线程完成。"""
import json
from datetime import datetime
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt

import market
import reports
from storage import dump

APP_VERSION = "0.5.0"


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
        self.tick_time = 0
        self.last_state = ""
        self.warning = ""
        self.sync_note = ""
        self.pool_day = store.cached("pool.screen",{}).get("day","")
        self.study = store.latest_study()
        self.fresh = {}
        self.samples = {}
        self.minute_slot = None
        self.pool_view = "screen"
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
        qs = self.latest(self.codes())
        watched = self.db.positions(at.date())
        for q in qs.values():
            q["quality"] = market.quality(q,at,self.calendar)
        return dict(version=APP_VERSION,config=self.cfg,at=at.isoformat(timespec="seconds"),
                    templates=reports.presets(),manual=reports.MANUAL,
                    phase=market.phase(at,self.calendar),indices=market.INDICES,
                    quotes=qs,watch=watched,alerts=self.db.alerts(),study=self.today(at,watched),
                    poolDay=self.pool_day,poolTarget=reports.pool_day(at,self.calendar),syncNote=self.sync_note,
                    calendarNeed=market.calendar_needed(at,self.calendar),lastBackup=self.db.setting("backup.at",""),
                    groups=self.db.group_names(), funds=self.db.setting("portfolio.funds"),
                    movements=self.db.movements(),
                    reports=self.db.reports(),busy=sorted(self.busy),warning=self.warning,
                    keyStatus={k:("系统密钥库" if self.db.setting("saved."+k,False) else (
                        "会话" if k in self.keys.session else "未配置"))
                               for k in reports.PROVIDERS},
                    tray=self.has_tray,calendarEnd=max(["2026-12-31",*self.calendar.keys()]),
                    location=str(self.db.root))

    def today(self, at, watched):
        if not self.study:
            return None
        flags = self.db.setting("study.flags."+str(self.study["id"]),{})
        return reports.live_plan(self.study,at,self.calendar,self.fresh,watched,
            self.db.setting("portfolio.funds"),self.cfg["plan"],self.samples,flags)

    def review_quotes(self, at, minutes=True):
        plan = self.today(at,self.db.positions(at.date()))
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

    def receive_quotes(self, data):
        for message in self.db.accept(data,market.now(),self.calendar):
            self.inform("StockTrade · 条件提醒",message)
            self.notice.emit(message,"info")

    def refresh(self):
        if "quotes" in self.busy:
            return
        self.tick_time = monotonic()
        codes = self.codes()
        def done(data):
            self.receive_quotes(data)
            self.fresh = {c:q for c,q in data.items() if q==self.db.cached(c)}
            self.review_quotes(market.now())
            self.warning = (f"{len(codes)-len(data)} 项行情缺失，保留历史快照" if len(data)<len(codes) else "")
            if not data:
                self.warning = "行情源未返回数据，显示本地缓存，相关提醒暂停"
        self.launch("quotes",lambda:market.quotes(codes), done, lambda msg:done({}))

    def load_chart(self,raw):
        code = market.code_of(raw)
        self.focus = code
        cache = self.db.cached("chart."+code)
        self.result.emit("chart",dump(cache or dict(code=code,rows=[],mode="",time="")))
        def work():
            quote = market.quotes([code])
            try:
                chart = market.candles(code)
            except Exception:
                chart = None
            return quote,chart
        def ready(pair):
            quote,chart = pair
            self.receive_quotes(quote)
            if chart:
                self.db.cache("chart."+code, chart)
                if self.focus == code:
                    self.result.emit("chart",dump(chart))
            if self.focus == code and not quote:
                self.notice.emit("未取到最新报价，请核对市场、代码或网络","error")
            elif self.focus == code and not chart:
                self.notice.emit("日线暂不可用，保留已有数据","info")
        self.launch("chart."+code,work,ready)

    def pool(self,kind,data=None):
        if kind not in ("screen","liquid"):
            raise ValueError("无效的选股范围")
        if data:
            if kind=="screen":
                if data["day"]<self.pool_day:
                    raise ValueError("保留已同步的较新日线")
                self.pool_day = data["day"]
            data.update(source="BaoStock" if kind=="screen" else "腾讯行情",
                        fetched=market.now().isoformat(timespec="seconds"))
            self.db.cache("pool."+kind,data)
        current = data or self.db.cached("pool."+kind,dict(rows=[],day=""))
        if self.pool_view==kind:
            self.result.emit("pool",dump(dict(kind=kind,industries=reports.industry_strength(current),**current)))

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
                return dict(market.liquid_sample(codes),reference=daily.get("day",""))
            self.launch("liquid",sample,lambda d:self.pool(kind,d))
            return
        if kind not in ("calendar","screen"):
            raise ValueError("无效的数据请求")
        def done(data):
            if kind=="calendar":
                self.calendar.update(data)
                self.db.cache("calendar",self.calendar)
                if not quiet:
                    self.notice.emit("交易日历已核对至 "+max(self.calendar.keys()),"info")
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
            baseline = market.sector_baseline(days,cached)
            return market.quotes(codes),baseline
        def ready(result):
            data,baseline = result
            self.pending.discard(key)
            if baseline and baseline!=cached:
                self.db.cache("sector.baseline",baseline)
            self.receive_quotes(data)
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
                model = cfg["models"][vendor]
                def save(analysis="",error=""):
                    self.db.complete_report(rid,analysis,reports.PROVIDERS[vendor]+" · "+model
                                            if analysis else "本地",error)
                    present("已保留本地摘要，"+error if error else "")
                self.launch("ai."+str(rid), lambda:reports.generate(vendor,model,msg,self.keys),
                            save,lambda message:save(error=message))
            else:
                present()
        if not self.launch(job,work,ready,lambda msg:ready(({},{}))):
            self.pending.discard(key)
            if not key:
                raise ValueError("正在生成报告，请稍候")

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
            elif action=="chart":
                self.load_chart(v["code"])
            elif action=="previewMovement":
                # 未确认的预览不写库，也不触发整页快照刷新。
                try:
                    answer = dict(item=self.db.movement(v))
                except ValueError as exc:
                    answer = dict(error=str(exc))
                self.result.emit("movementPreview",dump(dict(seq=v["seq"], **answer)))
                return
            elif action=="recordMovement":
                self.db.movement(v,commit=True)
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
                if vendor not in reports.PROVIDERS:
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
        except ValueError as exc:
            self.notice.emit(str(exc)[:140],"error")
        except Exception:
            self.notice.emit("操作失败，请检查输入、系统密钥库或文件权限","error")
        self.send()
