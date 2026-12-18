"""用临时 SQLite 账本和合成报价验证资金曲线，禁止访问真实账户。"""
import json
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from unittest.mock import patch

import market
import performance
from storage import Store


CODE = "600888.SH"
AT = datetime(2026,12,14,10,tzinfo=market.ZONE)
FUNDS = dict(mode="auto",principal="10000",available="10000",other="0")


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(self.enterContext(TemporaryDirectory()))
        self.addCleanup(self.db.close)
        self.now = self.enterContext(patch("storage.now",return_value=AT))
        self.db.save_funds(FUNDS)
        self.watch()

    def watch(self, shares=0, code=CODE):
        at = self.now.return_value
        payload = dict(code=code,shares=shares,cost=10)
        self.db.save_watch(payload,self.quote(code),at,{})

    def quote(self, code=CODE, price=100000):
        stamp = self.now.return_value.isoformat()
        return dict(code=code,price=price,name="样本",time=stamp,received=stamp,traded=True)

    def move(self, kind, commit=True, **kw):
        self.now.return_value += timedelta(seconds=1)
        version = self.db.setting("portfolio.funds")["updated"]
        return self.db.movement(dict(kind=kind,version=version,**kw),commit)

    def mark(self, price=100000, confirmed=False):
        self.now.return_value += timedelta(seconds=1)
        ok,hint = performance.record(self.db,{CODE:self.quote(price=price)},self.now.return_value,
                                     {},confirmed=confirmed)
        self.assertTrue(ok,hint)

    def review(self):
        return performance.review(self.db,{},self.now.return_value,{})

    def test_full_ledger_and_no_cashflow_return(self):
        self.db.set_setting("lab.paper",dict(history=[dict(kind="sell",fees=100000)]))
        self.move("in",commit=False,amount="10")
        self.assertEqual(self.review()["entries"],[])
        self.assertEqual(self.review()["segments"],[])
        self.mark()
        for _ in range(32):
            self.move("in",amount="1")
        self.move("out",amount="3000")
        self.mark()
        result = self.review()
        self.assertEqual((len(result["entries"]),len(self.db.movements())),(33,30))
        self.assertEqual(result["entries"][0]["kind"],"out")
        point = result["segments"][0]["points"][-1]
        self.assertEqual((point["flow"],point["profit"],point["rate"],point["drawdown"]),
                         (-296800,0,0,0))

    def test_fees_partial_sale_and_drawdown(self):
        self.mark()
        self.move("in",amount="2000")
        self.mark()
        self.move("out",amount="3000")
        self.mark()
        self.move("buy",code=CODE,before=0,basis=0,quantity=100,price=10,fees=5)
        self.mark()
        self.move("sell",code=CODE,before=100,basis=100500,quantity=50,price=12,fees=5)
        self.mark(120000)
        result = self.review()
        self.assertEqual(result["entries"][0]["realized"],9250)
        self.assertEqual(sum(e.get("fees",0) for e in result["entries"]),1000)
        segment, = result["segments"]
        point = segment["points"][-1]
        self.assertEqual((point["assets"],point["profit"],point["flow"]),(919000,19000,-100000))
        self.assertAlmostEqual(point["rate"],190/9000*100,5)
        self.assertAlmostEqual(point["drawdown"],-5/9000*100,5)

    def test_missing_quotes_or_clock_reversal(self):
        self.watch(1)
        self.watch(1,"000001.SZ")
        q = self.quote(price=100049)
        other = self.quote("000001.SZ",100049)
        for changes in (None,dict(price=0),dict(traded=False),dict(cached=True),dict(code=CODE),
                        dict(time=(AT-timedelta(seconds=61)).isoformat())):
            quotes = {CODE:q}
            if changes:
                quotes["000001.SZ"] = dict(other,**changes)
            self.assertFalse(performance.record(self.db,quotes,AT,{})[0])
        self.assertFalse(self.db.valuations())
        quotes = {CODE:q,"000001.SZ":other}
        self.assertTrue(performance.record(self.db,quotes,AT,{})[0])
        for seconds in (-1,1):
            self.assertFalse(performance.record(self.db,quotes,AT+timedelta(seconds=seconds),{})[0])
        point, = self.db.valuations()
        self.assertEqual(point["assets"],1002001)

    def test_manual_valuation_and_calibration(self):
        manual = dict(mode="manual",available=5000,assets=10000,principal=10000,market=5000)
        self.db.save_funds(manual)
        self.mark(confirmed=True)
        self.move("in",amount=1000)
        self.assertFalse(self.review()["canMark"])
        self.assertFalse(performance.record(self.db,{},self.now.return_value,{})[0])
        manual.update(available=6000,assets=11200,principal=11000,market=5200)
        self.db.save_funds(manual)
        self.mark(confirmed=True)
        self.move("out",amount=500)
        self.db.save_funds(dict(manual,available=5500,assets=10600,principal=10500,market=5100))
        self.mark(confirmed=True)
        self.db.save_funds(dict(manual,principal=1))
        self.mark(confirmed=True)
        self.db.save_funds(FUNDS)
        self.mark()
        first,changed,auto = self.review()["segments"]
        a,b,c = first["points"]
        self.assertIsNone(a["rate"])
        self.assertAlmostEqual(b["rate"],200/11000*100,5)
        self.assertEqual(c["profit"],10000)
        self.assertAlmostEqual(c["drawdown"],-100/11200*100,5)
        self.assertIn("校准",changed["reason"])
        self.assertIn("切换",auto["reason"])

    def test_position_edits_late_entries_and_empty_account(self):
        self.mark()
        self.move("out",amount=10000)
        self.mark()
        self.move("in",amount=3000)
        self.mark()
        self.watch(100)
        self.mark()
        self.now.return_value += timedelta(days=1)
        self.move("out",amount=500,day=str(AT.date()))
        self.mark()
        segments = self.review()["segments"]
        self.assertEqual(len(segments),4)
        self.assertEqual(segments[0]["points"][-1]["rate"],0)
        self.assertIn("持仓",segments[2]["reason"])
        self.assertIn("补记",segments[3]["reason"])
        for segment in segments:
            self.assertEqual(segment["points"][0]["profit"],0)

    @unittest.skipUnless(find_spec("PySide6"),"需要桌面环境")
    def test_desk_writes_only_for_complete_refresh_or_confirmation(self):
        from PySide6.QtCore import QCoreApplication
        import reports
        from controller import Desk

        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.enterContext(patch.object(reports.Keys,"native",side_effect=AssertionError))
        self.enterContext(patch.object(reports,"generate",side_effect=AssertionError))
        clock = self.enterContext(patch.object(market,"now",side_effect=lambda:self.now.return_value))
        quotes = self.enterContext(patch.object(market,"quotes",return_value={}))
        desk = Desk(self.db,None)
        desk.timer.stop()
        seen = {}
        desk.result.connect(lambda name,data:seen.update({name:json.loads(data)}))
        desk.launch = lambda name,work,ok,fail=None:ok(work())
        desk.command("saveFunds",json.dumps(FUNDS))
        self.assertIn("performanceChanged",seen)
        self.now.return_value += timedelta(seconds=1)
        self.watch(100)
        self.now.return_value = AT.replace(hour=15,minute=5)
        self.db.cache(CODE,self.quote())
        desk.refresh()
        desk.command("markPerformance","{}")
        self.assertFalse(seen["performance"]["canMark"])
        self.assertEqual(len(self.db.valuations()),1)
        quotes.return_value = {CODE:self.quote()}
        desk.refresh()
        self.assertTrue(clock.called)
        desk.refresh()
        desk.command("performance","{}")
        self.assertEqual(len(self.db.valuations()),2)
        self.assertEqual(seen["performance"]["segments"][-1]["points"][0]["source"],"收盘")
        self.now.return_value += timedelta(seconds=10)
        desk.receive_quotes([CODE],{CODE:self.quote(price=120000)})
        desk.command("markPerformance","{}")
        point = seen["performance"]["segments"][-1]["points"][-1]
        self.assertEqual((point["assets"],point["profit"]),(1120000,20000))
        desk.receive_quotes([CODE],{})
        desk.command("performance","{}")
        self.assertFalse(seen["performance"]["canMark"])
        self.assertNotIn("segments",desk.snapshot())
        self.assertNotIn("entries",desk.snapshot())


if __name__ == "__main__":
    unittest.main()
