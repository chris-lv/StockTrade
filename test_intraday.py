"""用合成的分钟行情核对分时价格、累计量和时间边界。"""
import json
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from unittest.mock import patch

import market
from storage import Store


CODE = "600036.SH"
AT = datetime(2026,12,18,9,31,5,tzinfo=market.ZONE)
OPEN = "0930 10.00 10 10000.00"


def sample(*rows,code=CODE,at=AT):
    fields = [""]*31
    fields[2],fields[4],fields[30] = code[:6],"9.90",at.strftime("%Y%m%d%H%M%S")
    return dict(data=dict(date=at.strftime("%Y%m%d"),data=list(rows)),qt={market.symbol(code):fields})


class IntradayTests(unittest.TestCase):
    def test_opening_lots_and_cumulative_average(self):
        result = market.parse_intraday(CODE,sample(OPEN,"0931 10.10 25 25150.00"),AT,{})
        self.assertEqual((result["code"],result["day"],result["prev"]),(CODE,"2026-12-18",9.9))
        self.assertEqual(result["rows"],[["09:30",10,10,10],["09:31",10.1,15,10.06]])

    def test_forming_minute_can_follow_snapshot_clock(self):
        # 报价时间 09:31:05 时，数据源可能已经返回标为 09:32 的形成中分钟。
        payload = sample(OPEN,"0931 10.10 25 25150.00","0932 10.20 30 30250.00")
        result = market.parse_intraday(CODE,payload,AT,{})
        self.assertEqual(result["rows"][-1][:3],["09:32",10.2,5])
        self.assertEqual(datetime.fromisoformat(result["asOf"]),AT)

    def test_lunch_and_missing_minutes(self):
        at = AT.replace(hour=13,minute=4)
        payload = sample(OPEN,"1130 10 80 80000","1300 10 80 80000","1301 10 90 90000",
                         "1303 10 115 115000","1304 10 120 120000",at=at)
        rows = market.parse_intraday(CODE,payload,at,{})["rows"]
        self.assertEqual([(r[0],r[2]) for r in rows],
                         [("09:30",10),("11:30",None),("13:00",0),("13:01",10),
                          ("13:03",None),("13:04",5)])

    def test_no_average_for_index_or_missing_turnover(self):
        for code,row in (("000001.SH",OPEN),("899050.BJ",OPEN),("920001.BJ","0930 10.00 10")):
            with self.subTest(code=code):
                result = market.parse_intraday(code,sample(row,code=code),AT,{})
                self.assertEqual(result["rows"],[["09:30",10,10,None]])

    def test_old_session_keeps_its_date_and_warning(self):
        result = market.parse_intraday(CODE,sample(OPEN,at=AT-timedelta(days=1)),AT,{})
        self.assertEqual(result["day"],"2026-12-17")
        self.assertTrue(result["issue"])

    def test_prior_day_snapshot_cannot_supply_today_reference_price(self):
        payload = sample(OPEN)
        payload["qt"][market.symbol(CODE)][30] = "20261217150000"
        result = market.parse_intraday(CODE,payload,AT,{})
        self.assertIsNone(result["prev"])
        self.assertIsNone(result.get("asOf"))
        self.assertIn("昨收",result["issue"])

    def test_no_close_or_zero_volume(self):
        stale = market.parse_intraday(CODE,sample(OPEN),AT.replace(hour=15),{})
        self.assertIn("延迟",stale["issue"])
        with self.assertRaises(ValueError):
            market.parse_intraday(CODE,sample("0930 10.00 0 0"),AT,{})

    def test_reject_wrong_instrument_future_day_and_conflicting_rows(self):
        wrong = sample(OPEN)
        wrong["qt"][market.symbol(CODE)][2] = "600000"
        for payload in (wrong,sample(OPEN,at=AT+timedelta(days=3)),sample(OPEN,"0933 10 12 12000"),
                        sample(OPEN,"0931 10 9 10000"),sample(OPEN,"0930 10.20 10 10200")):
            with self.subTest(payload=payload),self.assertRaises(ValueError):
                market.parse_intraday(CODE,payload,AT,{})

    def test_cross_day_and_same_day_cache(self):
        early = market.parse_intraday(CODE,sample(OPEN),AT,{})
        late = market.parse_intraday(CODE,sample(OPEN,"0931 10.00 12 12000"),AT,{})
        self.assertTrue(market.prefer_intraday(late,early))
        self.assertFalse(market.prefer_intraday(early,late))
        self.assertFalse(market.prefer_intraday(dict(late,asOf=None),late))
        self.assertFalse(market.prefer_intraday(dict(late,day="2026-12-17"),late))
        self.assertTrue(market.prefer_intraday(dict(early,day="2026-12-21"),late))

    def test_live_checks_exclude_forming_minute(self):
        at = AT.replace(minute=41)
        raw = [f"09{30+i} 10 {i+1}" for i in range(11)]+["0941 13 101"]
        with patch.object(market,"minute_feed",return_value=sample(*raw,at=at)):
            view = market.minute_checks([CODE],at)[CODE]
        self.assertEqual((view["maximum"],view["previous"],view["last"]),(100000,5,5))


@unittest.skipUnless(find_spec("PySide6"),"需要桌面环境")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QCoreApplication
        from controller import Desk
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.db = Store(self.enterContext(TemporaryDirectory()))
        self.addCleanup(self.db.close)
        self.desk = Desk(self.db,None)
        self.desk.timer.stop()
        self.desk.focus = CODE
        self.messages = []
        self.desk.result.connect(lambda key,raw:self.messages.append((key,json.loads(raw))))
        self.enterContext(patch.object(market,"now",return_value=AT))
        self.feed = self.enterContext(patch.object(market,"minute_feed",return_value=sample(OPEN)))

    def test_out_of_order_does_not_change_daily_or_study(self):
        self.desk.chart_rows = [["2026-12-17",9,10,11,8,200]]
        self.desk.samples = {CODE:dict(last=10)}
        pending = {}
        def later(name,work,ok,fail):
            pending[name] = lambda:ok(work())
        self.desk.launch = later
        self.desk.command("intraday",json.dumps(dict(code=CODE)))
        self.desk.focus = "000001.SH"
        pending["intraday."+CODE]()
        self.assertFalse(self.messages)
        self.assertEqual(self.desk.chart_rows[0][0],"2026-12-17")
        self.assertEqual(self.desk.samples,{CODE:dict(last=10)})
        self.assertIsNotNone(self.db.cached("intraday."+CODE))
        self.assertFalse(self.db.cached("chart."+CODE))

    def test_offline_cached_and_empty(self):
        def sync(name,work,ok,fail):
            try:
                ok(work())
            except ValueError as exc:
                fail(str(exc))
        self.desk.launch = sync
        self.desk.load_intraday(CODE)
        self.assertEqual(self.messages[-1][0],"intraday")
        self.assertEqual(self.messages[-1][1]["rows"][0][1],10)
        self.feed.side_effect = ValueError("upstream private sample")
        self.desk.load_intraday(CODE)
        self.assertTrue(self.messages[-1][1]["cached"])
        self.assertNotIn("private",self.messages[-1][1]["issue"])
        self.desk.focus = "000001.SH"
        self.desk.load_intraday(self.desk.focus)
        self.assertEqual(self.messages[-1][1]["rows"],[])
        self.assertNotIn("intraday",self.desk.snapshot())


if __name__ == "__main__":
    unittest.main()
