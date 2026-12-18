"""用同一份合成日线验证桌面对照，不连接行情源或打开本地账本。"""
import unittest
from datetime import date, timedelta

import market
import reports
import strategy
from strategy_compare import compare


DAY = "2026-12-18"
ARGS = strategy.parameters(dict(code="600036.SH",kind="ma",initial="100000",fast=5,slow=20,slip=3,period=160))


def sample(length=180):
    days = (date.fromisoformat(DAY)-timedelta(days=i) for i in reversed(range(320)))
    rows = []
    for i,d in enumerate([d for d in days if market.trading_day(d,{})][-length:]):
        close = round(26-abs(i-130)*.1,2)
        rows.append([str(d),close-.01,close,close+.03,close-.03,1000])
    return dict(code=ARGS["code"],mode="前复权",rows=rows,time=f"{DAY}T15:01:00+08:00")


class ComparisonTests(unittest.TestCase):
    def test_shared_period_reruns_from_cash(self):
        chart = sample()
        plan = dict(reports.PLAN,commission=5,minimum=8)
        single = strategy.backtest(ARGS,chart,DAY,plan,{})
        result = compare(ARGS,chart,DAY,plan,{})
        self.assertEqual((len(single["curve"]),ARGS["period"]), (160,160))
        self.assertEqual((result["count"],result["start"],result["end"]),(159,chart["rows"][21][0],DAY))
        self.assertEqual([r["kind"] for r in result["rows"]],["ma","breakout","hold"])
        self.assertNotEqual(result["rows"][0]["value"],single["curve"][-1]["value"])
        for row in result["rows"][:2]:
            test = strategy.backtest(dict(ARGS,kind=row["kind"],period=159),chart,DAY,plan,{})
            self.assertEqual(row["value"],test["curve"][-1]["value"])
            self.assertEqual(result["rows"][-1]["value"],test["curve"][-1]["base"])
            self.assertAlmostEqual(row["excess"],row["value"]-result["rows"][-1]["value"])
            for field in ("fees","wins","exits","drawdown"):
                self.assertEqual(row[field],test[field])
            self.assertEqual(row["trades"],len(test["trades"]))
            self.assertGreater(row["fees"],0)
            self.assertGreater(row["exits"],0)
        self.assertEqual(result,compare(dict(ARGS,kind="breakout"),chart,DAY,plan,{}))

    def test_hold_includes_first_open_and_closing_peaks(self):
        chart = sample(80)
        args = dict(ARGS,period=20)
        for row in chart["rows"][-20:]:
            row[1:5] = [10,9,11,8]
        for peak,drawdown in ((10,10),(12,25)):
            chart["rows"][-2][2:4] = [peak,peak+1]
            result = compare(args,chart,DAY,reports.PLAN,{})
            self.assertEqual(result["count"],20)
            self.assertEqual(result["rows"][-1],dict(kind="hold",value=-10,drawdown=drawdown))

    def test_insufficient_shared_days_preserves_single(self):
        chart = sample(40)
        self.assertEqual(len(strategy.backtest(ARGS,chart,DAY,reports.PLAN)["curve"]),20)
        result = compare(ARGS,chart,DAY,reports.PLAN,{})
        self.assertIn("19 日",result["issue"])
        self.assertNotIn("rows",result)

    def test_extra_warmup_gap_blocks_comparison_only(self):
        chart = sample(42)
        missing = chart["rows"].pop(1)[0]
        args = dict(ARGS,period=20)
        self.assertEqual(len(strategy.backtest(args,chart,DAY,reports.PLAN)["curve"]),20)
        result = compare(args,chart,DAY,reports.PLAN,{})
        self.assertIn(missing,result["issue"])
        self.assertNotIn("rows",result)

    def test_lunch_bar_or_wrong_symbol_never_used(self):
        chart = sample()
        for invalid in (dict(chart,time=f"{DAY}T12:00:00+08:00"),dict(chart,code="000001.SZ")):
            result = compare(ARGS,invalid,DAY,reports.PLAN,{})
            self.assertTrue(result["issue"])
            self.assertNotIn("rows",result)
