"""用隔离账本验证计划归档、盘中复核与原有策略统计。"""
import json
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from unittest.mock import patch

import market
import reports
import strategy
from storage import Store


CODE = "600888.SH"
CLOSE = datetime(2026,12,11,15,10,tzinfo=market.ZONE)  # 周五
MONDAY = datetime(2026,12,14,10,tzinfo=market.ZONE)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(self.enterContext(TemporaryDirectory()))
        self.addCleanup(self.db.close)

    def test_legacy_report_and_first_alert(self):
        # 旧计划没有简报类型、快照来源或盘中观察，只有提醒事件。
        slot = dict(id="old",name="历史简报")
        item = dict(code=CODE,name="样本",side="hold",qty=100,price=100000,stop=97000,gain=106000,reason="观察")
        study = dict(day="2026-12-14",start="09:45",end="11:15",items=[item],created=CLOSE.isoformat())
        rid = self.db.new_report(None,slot,CLOSE,"原文","","",False,study)
        saved = self.db.latest_study()
        for i,label in enumerate(("触及止损参考","触及止盈参考")):
            self.assertTrue(self.db.study_alert(saved,item,label,MONDAY+timedelta(minutes=i),15))
        events = self.db.study_timeline(rid)[CODE]
        self.assertEqual([e["label"] for e in events],["触及止损参考","触及止盈参考"])
        self.assertEqual(self.db.study_events(rid)[CODE],("触及止损参考",MONDAY.isoformat()))
        self.assertFalse(strategy.candidates(self.db)[0]["eligible"])
        self.assertEqual(self.db.latest_study(),saved)

    def test_scheduled_slot_is_unique_across_restart(self):
        slot = dict(reports.MANUAL,id="custom1",time="15:10",enabled=True)
        cfg = dict(reports.defaults(),schedule=True,slots=[slot])
        def due(db):
            return reports.due(CLOSE,cfg,{},CLOSE,db.has_report)
        (key,_), = due(self.db)
        def save(text):
            return self.db.new_report(key,slot,CLOSE,text,"","",False,dict(items=[]))
        self.assertTrue(save("首次"))
        self.assertIsNone(save("重复"))
        reopened = Store(self.db.root)
        self.addCleanup(reopened.close)
        self.assertEqual(due(reopened),[])
        self.assertEqual([r["local_text"] for r in reopened.reports()],["首次"])
        self.assertEqual(len(reopened.recent_studies()),1)


@unittest.skipUnless(find_spec("PySide6"),"桌面集成测试需要 PySide6")
class DeskTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QCoreApplication
        from controller import Desk
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.db = Store(self.enterContext(TemporaryDirectory()))
        self.addCleanup(self.db.close)
        self.clock = self.enterContext(patch.object(market,"now",return_value=CLOSE))
        self.enterContext(patch.object(reports.Keys,"native",side_effect=AssertionError))
        self.enterContext(patch.object(market,"sector_baseline",return_value={}))
        self.enterContext(patch.object(market,"minute_checks",return_value={}))
        self.quotes = self.enterContext(patch.object(market,"quotes"))
        self.generate = self.enterContext(patch.object(reports,"generate",return_value="模拟解读"))
        self.fetch = self.enterContext(patch.object(strategy,"fetch_charts",return_value={}))
        self.db.set_setting("portfolio.funds",dict(mode="auto",available=12345678,other=0,updated=CLOSE.isoformat()))
        self.db.cache("pool.screen",dict(day=str(CLOSE.date()),rows=[self.sample(CLOSE)[CODE]]))
        self.desk = Desk(self.db,None)
        self.desk.timer.stop()
        self.desk.cfg.update(provider="deepseek",schedule=True)
        self.notifications = []
        self.desk.notify.connect(lambda title,body:self.notifications.append((title,body)))
        self.results = {}
        self.desk.result.connect(lambda name,data:self.results.update({name:json.loads(data)}))
        # 模拟行情、分钟量、模型和日线均同步返回，保留真实业务回调与 SQLite 读写。
        def inline(name,work,ok,fail=None):
            ok(work())
            return True
        self.desk.launch = inline

    def sample(self,at):
        return {c:dict(code=c,name="隔离样本" if c==CODE else "公开指数",time=at.isoformat(),
                       source="本机样本源" if c==CODE else "指数源",received=at.isoformat(),
                       traded=True,price=100000,pct=2,high=10.1,low=9,amount=2e8,turnover=2)
                for c in (*market.INDICES,CODE)}

    def report(self,at,kind):
        self.clock.return_value = at
        self.quotes.return_value = self.sample(at)
        slot = dict(reports.MANUAL,id=kind,kind=kind,name="私有简报名")
        self.desk.report(slot,f"{at.date()}:{kind}",True,"")
        return self.db.latest_study()

    def signal(self,at):
        self.clock.return_value = at
        self.desk.fresh = self.sample(at)
        self.desk.samples = {CODE:dict(start=(at-timedelta(minutes=6)).isoformat(),
            end=(at-timedelta(minutes=1)).isoformat(),minimum=99800,maximum=100000,previous=100,last=200)}
        self.desk.review_quotes(at,minutes=False)

    def review(self,rid,refresh=False):
        self.results.clear()
        self.desk.show_brief_review(rid,refresh)
        result = self.results["briefReview"]
        self.assertEqual(result["id"],rid)
        return result

    def test_cooldown_keeps_local_observations_without_inflating_strategy(self):
        close = self.report(CLOSE,"close")
        self.assertEqual(close["day"],"2026-12-14")
        self.signal(MONDAY)
        morning = self.report(MONDAY+timedelta(minutes=1),"morning")
        self.signal(MONDAY+timedelta(minutes=8))
        self.assertEqual(len(self.db.alerts()),1)
        first = self.review(close["id"])
        self.assertFalse(first["active"])
        self.assertEqual(first["kind"],"close")
        self.assertEqual(first["items"][0]["quoteTime"],CLOSE.isoformat())
        self.assertEqual(len(first["items"][0]["alerts"]),1)
        second = self.review(morning["id"])
        self.assertTrue(second["active"])
        self.assertIn(close["id"],[s["id"] for s in second["related"]])
        row, = second["items"]
        signal = next(o for o in row["observations"] if o["signal"])
        self.assertEqual(signal["window"],dict(low=99800,high=100000,ratio=2,
            start="2026-12-14T10:02:00+08:00",end="2026-12-14T10:07:00+08:00"))
        self.assertEqual(row["alerts"],[])
        self.assertFalse({"qty","budget","cost","fundsTime"}.intersection(row))
        self.assertEqual([r["eligible"] for r in strategy.candidates(self.db)],[False,True])
        self.assertEqual(self.db.setting(f'study.{close["id"]}'),close)
        self.report(MONDAY+timedelta(hours=2),"midday")
        self.assertIn("2 项有当日触发记录，记录提醒 1 次",self.db.reports()[0]["local_text"])
        self.assertEqual(self.desk.day_recap(MONDAY+timedelta(days=1)),"")
        self.assertEqual(self.generate.call_count,3)
        self.assertTrue(self.notifications)
        external = str([c.args[2] for c in self.generate.call_args_list]+self.notifications)
        for marker in (CODE,"隔离样本","本机样本源","私有简报名","123,456.78","study.review","当日复核"):
            self.assertNotIn(marker,external)
        self.fetch.assert_not_called()

    def test_next_session_fetch_requires_explicit_refresh_and_close(self):
        rid = self.report(CLOSE,"close")["id"]
        self.signal(MONDAY)
        self.review(rid,True)
        self.clock.return_value = MONDAY+timedelta(days=1,hours=6)
        self.review(rid)
        for invalid in (dict(id=True,refresh=True),dict(id=rid,refresh="false"),
                        dict(id=rid,refresh=True,code="600001.SH")):
            self.desk.command("briefReview",json.dumps(invalid))
        self.fetch.assert_not_called()
        self.fetch.return_value = {CODE:dict(code=CODE,time=market.now().isoformat(),mode="前复权",
            source="日线源",rows=[["2026-12-15",10,10.2,10.3,9.8,100]])}
        self.review(rid,True)
        self.fetch.assert_called_once()
        self.assertEqual(list(self.fetch.call_args.args[0]),[CODE])
        outcome = self.review(rid)["items"][0]["next"]
        self.assertEqual((outcome["anchor"],outcome["day"],outcome["change"]),("2026-12-14","2026-12-15",2))


if __name__=="__main__":
    unittest.main()
