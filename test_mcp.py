"""固定北京时间和公开行情样本，离线核对 MCP 与桌面端的研究口径。"""
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from mcp import Client, StdioServerParameters

import market
import reports
import stocktrade_mcp
import strategy
from stocktrade_mcp import execute


AT = datetime(2026,12,15,15,10,tzinfo=market.ZONE)
CODE = "000001.SZ"
REQUEST = dict(code=CODE,kind="ma",fast=5,slow=20,period=40,initial_yuan=80000,slip_bps=7)


def sample():
    # 前段上涨，后段回落，让两种策略都出现买入和平仓。日期跨越国庆休市。
    dates = [AT.date()-timedelta(days=n) for n in reversed(range(150))]
    rows = []
    for i,day in enumerate([d for d in dates if market.trading_day(d,{})][-80:]):
        close = round(20-abs(60-i)*.1,2)
        rows.append([str(day),close-.02,close,close+.03,close-.04,1000+i])
    return dict(code=CODE,rows=rows,mode="前复权",source="腾讯行情",time=AT.isoformat(),issue="")


class PublicResearchTests(unittest.TestCase):
    def setUp(self):
        self.chart = sample()
        self.now = self.enterContext(patch("market.now",return_value=AT))
        self.quotes = self.enterContext(patch("market.quotes",return_value={}))
        self.candles = self.enterContext(patch("market.candles",return_value=self.chart))
        self.enterContext(patch.dict(stocktrade_mcp.CALENDARS,clear=True))
        self.calendar = self.enterContext(patch("stocktrade_mcp.fetch_calendar",side_effect=ValueError))
        self.db = self.enterContext(patch("sqlite3.connect",side_effect=AssertionError))

    def tearDown(self):
        self.db.assert_not_called()

    def test_validation_precedes_fetch(self):
        invalid = [
            ("get_quotes",dict(codes=codes)) for codes in ([],[CODE]*21,[CODE,"000001"],CODE)
        ] + [
            ("get_daily_bars",dict(code=CODE,count=n)) for n in (True,"20",0,181)
        ] + [
            ("run_backtest",dict(REQUEST,**change)) for change in (
                dict(code="000001.SH"),dict(code="510300.SH"),dict(kind="other"),dict(fast=20),
                dict(period=19),dict(initial_yuan=99),dict(initial_yuan=100.001),
                dict(slip_bps=False),dict(path="private.db"))
        ]
        for tool,args in invalid:
            with self.subTest(tool=tool,args=args):
                self.assertIsInstance(execute(tool,args).get("error"),str)
        self.quotes.assert_not_called()
        self.candles.assert_not_called()
        self.calendar.assert_not_called()

    def test_quotes_market_suffix_deduplication_and_missing_price(self):
        index = "000001.SH"
        quote = market.snapshot(index,"上证指数",AT,AT,"腾讯行情",3001.1234,3000,3001,
                                3002,2999,100,100000,None,None)
        self.quotes.return_value = {index:dict(quote,private="PRIVATE_SENTINEL")}
        result = execute("get_quotes",dict(codes=[index,CODE,index]))
        self.assertNotIn("PRIVATE_SENTINEL",str(result))
        rows = result["quotes"]
        self.assertEqual([r["code"] for r in rows],[index,CODE])
        self.assertEqual(rows[0]["price"],3001.1234)
        self.assertIsNone(rows[1]["price"])
        self.assertNotEqual(rows[0]["status"],rows[1]["status"])

    def test_quote_freshness_uses_source_time(self):
        for hour,minute,age,status in [(10,30,60,"有效"),(10,30,61,"延迟"),(11,30,0,"午收"),
                                       (15,0,1,"待收盘确认"),(15,0,0,"收盘")]:
            with self.subTest(status=status):
                at = self.now.return_value = AT.replace(hour=hour,minute=minute)
                quote = market.snapshot(CODE,"样本",at-timedelta(seconds=age),at,"腾讯行情",
                                        10,10,10,10,10,100,100000,None,0)
                self.quotes.return_value = {CODE:quote}
                data = execute("get_quotes",dict(codes=[CODE]))
                self.assertEqual(data["quotes"][0]["status"],status)

    def test_intraday_bar_excluded_and_shortfall_reported(self):
        self.now.return_value = AT.replace(hour=14,minute=59)
        self.chart["time"] = self.now.return_value.isoformat()
        self.chart["rows"] = self.chart["rows"][-5:]
        data = execute("get_daily_bars",dict(code=CODE))
        self.assertEqual((data["actual_count"],data["shortfall"]),(4,16))
        bar = data["bars"][-1]
        self.assertEqual([bar[k] for k in ("date","open","close","high","low","volume")],
                         self.chart["rows"][-2])

    def test_gap_in_daily_bars_is_visible(self):
        missing = self.chart["rows"].pop(-4)[0]
        data = execute("get_daily_bars",dict(code=CODE,count=10))
        self.assertIn(missing,data["missing_dates"])
        self.assertNotIn(missing,[bar["date"] for bar in data["bars"]])

    def test_unknown_calendar_blocks_returns_but_allows_reference_prices(self):
        at = self.now.return_value = AT.replace(year=2027,month=1,day=4)
        quote = market.snapshot(CODE,"样本",at,at,"腾讯行情",10,10,10,10,10,100,100000,None,0)
        self.quotes.return_value = {CODE:quote}
        data = execute("get_quotes",dict(codes=[CODE]))
        self.assertEqual(data["quotes"][0]["status"],"参考")
        for name,args in (("get_daily_bars",dict(code=CODE)),("run_backtest",REQUEST)):
            self.assertEqual(execute(name,args)["error"],"calendar_unknown")
        self.candles.assert_not_called()
        self.calendar.assert_called_once_with(2027)

    def test_validated_calendar_across_new_year(self):
        at = self.now.return_value = AT.replace(year=2027,month=1,day=4)
        # 合成全年日历，仅用于检验跨年逻辑。
        dates = [at.date()+timedelta(days=i) for i in range(-3,362)]
        self.calendar.side_effect = None
        self.calendar.return_value = market.checked_calendar(
            {str(d):d.weekday()<5 and d.day!=1 for d in dates})
        self.chart["time"] = at.isoformat()
        self.chart["rows"] = [["2026-12-31",10,10,10,10,1],["2027-01-04",10,10,10,10,1]]
        data = execute("get_daily_bars",dict(code=CODE,count=2))
        self.assertEqual(data["missing_dates"],[])
        self.assertEqual(data["target_date"],"2027-01-04")

    def test_short_sample_and_no_fill_are_explicit(self):
        result = execute("run_backtest",dict(REQUEST,period=120,initial_yuan=100))
        self.assertEqual((result["actual_period"],result["shortfall"]),(60,60))
        self.assertEqual(result["trade_count"],0)
        self.assertIsNone(result["first_trade"])
        self.assertIn("未成交",result["notice"])

    def test_backtests_match_desktop(self):
        for kind in ("ma","breakout"):
            with self.subTest(kind=kind):
                args = strategy.parameters(dict(code=CODE,kind=kind,fast=5,slow=20,
                                                period=40,initial="80000",slip=7))
                desktop = strategy.backtest(args,self.chart,str(AT.date()),reports.PLAN,{})
                result = execute("run_backtest",dict(REQUEST,kind=kind))
                last,first = desktop["curve"][-1],desktop["trades"][0]
                self.assertGreaterEqual(len(desktop["trades"]),2)
                self.assertEqual(result["actual_period"],len(desktop["curve"]))
                self.assertEqual(result["warmup"],desktop["warmup"])
                self.assertEqual(result["return_pct"],last["value"])
                self.assertEqual(result["benchmark_pct"],last["base"])
                self.assertEqual(result["max_drawdown_pct"],desktop["drawdown"])
                self.assertEqual(result["fees_yuan"],desktop["fees"]/100)
                self.assertEqual(result["trade_count"],len(desktop["trades"]))
                trade = result["first_trade"]
                self.assertEqual((trade["date"],trade["signal_date"]),(first["day"],first["signal"]))
                self.assertEqual(trade["price"],first["price"]/10000)
                self.assertEqual(trade["shares"],first["qty"])
                self.assertEqual(trade["fees_yuan"],first["fees"]/100)

    def test_incomplete_backtests_do_not_report_returns(self):
        for case in ("warmup","last","intraday"):
            with self.subTest(case=case):
                chart = self.candles.return_value = sample()
                if case=="intraday":
                    # 盘中拉取的当日 K 线，在收盘后重读仍不能用。
                    chart["time"] = AT.replace(hour=14,minute=59).isoformat()
                else:
                    chart["rows"].pop(-45 if case=="warmup" else -1)
                result = execute("run_backtest",REQUEST)
                self.assertIsInstance(result.get("error"),str)
                self.assertNotIn("return_pct",result)
                self.assertTrue(result["missing_dates"])

    def test_upstream_error_stays_private(self):
        self.candles.side_effect = ValueError("PRIVATE_SENTINEL")
        result = execute("get_daily_bars",dict(code=CODE))
        self.assertIsInstance(result.get("error"),str)
        self.assertNotIn("PRIVATE_SENTINEL",str(result))
        self.quotes.side_effect = TimeoutError("PRIVATE_SENTINEL")
        result = execute("get_quotes",dict(codes=[CODE]))
        self.assertEqual(result["error"],"quotes_unavailable")
        self.assertIsNone(result["quotes"][0]["price"])
        self.assertNotIn("PRIVATE_SENTINEL",str(result))


class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_safe_rejection(self):
        # 通过真实子进程覆盖两代协议。非法输入必须在访问行情源之前被拒绝。
        path = Path(__file__).with_name("stocktrade_mcp.py").resolve()
        server = StdioServerParameters(command=sys.executable,args=["-B",str(path)])
        for mode in ("auto","legacy"):
            async with Client(server,mode=mode,read_timeout_seconds=15) as client:
                # 桌面打包从 controller.py 读取版本，研究进程不能为获取版本而加载 Qt。
                desktop = path.with_name("controller.py").read_text(encoding="utf-8")
                self.assertIn(f'APP_VERSION = "{client.server_info.version}"',desktop)
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools},{"get_quotes","get_daily_bars","run_backtest"})
                for tool in tools:
                    self.assertTrue(tool.annotations.read_only_hint)
                    self.assertFalse(tool.input_schema["additionalProperties"])
                result = await client.call_tool("get_quotes",dict(codes=[CODE],PRIVATE_SENTINEL="value"))
                self.assertTrue(result.is_error)
                self.assertEqual(json.loads(result.content[0].text),result.structured_content)
                self.assertNotIn("PRIVATE_SENTINEL",str(result))


if __name__=="__main__":
    unittest.main()
