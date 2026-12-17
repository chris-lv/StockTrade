"""隔离的计划、盯盘和已收盘日线样本，不读取真实账户或请求行情。"""
import unittest
from datetime import datetime, timedelta

import brief_review
import market
import reports
from storage import dump


CODE = "600036.SH"
DAY = "2026-12-16"
NEXT = "2026-12-17"
SIGNAL = "量价满足 · 人工复核"


def moment(clock, day=DAY):
    return datetime.fromisoformat(f"{day}T{clock}:00+08:00")


def plan():
    row = dict(code=CODE,name="合成样本",side="buy",unit="股",qty=100,price=100000,
               low=99000,high=101000,stop=95000,gain=106000,reason="样本条件",
               quoteTime=moment("15:00","2026-12-15").isoformat(),source="样本源",risk=400)
    return dict(id=1,created=moment("09:10").isoformat(),kind="open",phase="盘前",day=DAY,
                start="09:45",end="11:15",items=[row],positions={},settings=reports.PLAN,fundsTime="v1")


def chart(day=NEXT):
    return dict(code=CODE,time=moment("15:01",day).isoformat(),mode="前复权",source="测试日线",
                rows=[[day,10,9.8,11,9,1000]])


def review(**options):
    args = dict(study=plan(),at=moment("16:00",NEXT),calendar={},history={},events={},flags={},
                charts={CODE:chart()},latest=False,live=None)
    return brief_review.build(**{**args,**options})


def watch(study, at, price, ignored=False):
    def quote(value):
        return dict(time=at.isoformat(),source="合成报价",price=value,pct=2,high=10,low=9,
                    amount=2e8,name="样本")
    quotes = {c:quote(100000) for c in market.INDICES}
    quotes[CODE] = quote(price)
    funds = dict(mode="manual",assets=10000000,market=0,available=10000000,updated="v1")
    bar = dict(start=(at-timedelta(minutes=6)).isoformat(),end=(at-timedelta(minutes=1)).isoformat(),
               previous=100,last=150,minimum=price,maximum=price)
    live = reports.live_plan(study,at,{},quotes,[],funds,reports.PLAN,{CODE:bar},{CODE:ignored})
    return live,quotes


class BriefReviewTests(unittest.TestCase):
    def test_small_volume_increase_is_not_rounded_to_flat(self):
        at = moment("10:00")
        live,quotes = watch(plan(),at,100000)
        sample = dict(start=moment("09:54").isoformat(),end=moment("09:59").isoformat(),
                      minimum=100000,maximum=100000,last=99999,previous=99998)
        history = brief_review.observe({},live,at,quotes,{},{CODE:sample})
        self.assertGreater(history[CODE][0]["window"]["ratio"],1)

    def test_observed_even_without_alert_and_later_ignored(self):
        study = plan()
        at = moment("10:00")
        live,quotes = watch(study,at,100000)
        original = {}
        history = brief_review.observe(original,live,at,quotes,{})
        point, = history[CODE]
        self.assertEqual(original,{})
        self.assertEqual((point["label"],point["signal"],point["price"]),(SIGNAL,True,100000))
        self.assertEqual(brief_review.observe(history,live,at+timedelta(seconds=10),quotes,{}),history)
        later = moment("10:02")
        ignored,quotes = watch(study,later,100000,True)
        after = brief_review.observe(history,ignored,later,quotes,{})
        self.assertEqual(len(history[CODE]),1)
        self.assertEqual(brief_review.signal_codes(after,{}),{CODE})
        row, = review(history=after,flags={CODE:True})["items"]
        self.assertTrue(row["ignored"])
        self.assertIn("忽略",row["counter"])
        self.assertEqual(row["alerts"],[])
        self.assertEqual(row["next"]["anchor"],DAY)
        self.assertEqual(row["next"]["change"],-2)
        self.assertEqual((row["next"]["open"],row["next"]["close"]),(10,9.8))
        self.assertEqual(row["next"]["source"],"测试日线")

    def test_expired_window_missing_signal_and_no_snapshot_leak(self):
        at = moment("11:15")
        live,quotes = watch(plan(),at,100000)
        quotes[CODE]["time"] = moment("11:12").isoformat()
        history = brief_review.observe({},live,at,quotes,{})
        data = review(at=at,latest=True,history=history,live=live)
        row, = data["items"]
        self.assertIn("窗口已过",row["status"])
        self.assertNotIn("price",row["observations"][0])
        self.assertEqual(brief_review.signal_codes(history,{}),set())
        self.assertEqual(row["next"]["anchor"],"")
        for key in ("qty","positions","settings","fundsTime","risk","available","budget"):
            self.assertNotIn(key,dump(data))

    def test_churn_keeps_first_trigger_invalidation_and_recent(self):
        history = {}
        for i in range(50):
            at = moment("10:00")+timedelta(seconds=i*15)
            live,quotes = watch(plan(),at,100000 if i%2==0 else 102000)
            if i==3:
                live["items"][0]["status"] = "资金已变，请重新生成"
            history = brief_review.observe(history,live,at,quotes,{})
        self.assertLessEqual(len(history[CODE]),10)
        self.assertEqual(history[CODE][0]["time"],moment("10:00").isoformat())
        self.assertIn("资金已变",history[CODE][1]["label"])
        self.assertIn("高于区间",history[CODE][-1]["label"])
        old,quotes = watch(plan(),moment("09:55"),100000)
        self.assertEqual(brief_review.observe(history,old,moment("09:55"),quotes,{}),history)

    def test_hold_alert_before_target_and_next_day(self):
        study = plan()
        study.update(day=NEXT,created=moment("14:45").isoformat())
        study["items"][0].update(side="hold",qty=0)
        history = {}
        for clock,day,price in [("14:46",DAY,94000),("09:31",NEXT,94000),("10:00",NEXT,107000)]:
            at = moment(clock,day)
            live,quotes = watch(study,at,price)
            history = brief_review.observe(history,live,at,quotes,{})
        row, = review(study=study,history=history)["items"]
        self.assertEqual([o["label"] for o in row["observations"]],["触及止损参考","触及止损参考","触及止盈参考"])
        self.assertEqual(row["next"]["anchor"],DAY)
        self.assertEqual(row["next"]["day"],NEXT)

    def test_legacy_holding_alerts_without_observations(self):
        study = plan()
        study.update(day=NEXT,created=moment("14:45").isoformat())
        study["items"][0].update(side="hold",qty=0)
        events = {CODE:[dict(time=moment("14:52").isoformat(),label="触及止损参考"),
                        dict(time=moment("09:37",NEXT).isoformat(),label="触及止盈参考")]}
        row, = review(study=study,events=events)["items"]
        self.assertEqual(row["observations"],[])
        self.assertEqual(row["next"]["day"],NEXT)
        self.assertEqual(row["next"]["change"],-2)
        self.assertIn("触及止盈参考",row["counter"])

    def test_counter_preserves_order_and_ignores_waiting(self):
        stamp = moment("10:00").isoformat()
        def counter(*labels):
            points = [dict(time=stamp,label=label,signal=label==SIGNAL) for label in labels]
            return review(history={CODE:points})["items"][0]["counter"]
        self.assertNotIn("信号后",counter("低于区间 · 暂停",SIGNAL,"等待有效报价"))
        self.assertIn("高于区间",counter(SIGNAL,"高于区间 · 不追","等待连续竞价","窗口已过 · 放弃"))
        self.assertIn("已忽略",counter(SIGNAL,"本计划已忽略","等待有效报价"))

    def test_legacy_alerts_and_later_bar_do_not_shift_reference(self):
        study = plan()
        for key in ("kind","phase"):
            study.pop(key)
        for key in ("quoteTime","source"):
            study["items"][0].pop(key)
        events = {CODE:[dict(time=moment(clock).isoformat(),label=SIGNAL) for clock in ("10:00","10:30")]}
        result = review(study=study,events=events,at=moment("16:00","2026-12-18"),charts={CODE:chart("2026-12-18")})
        row, = result["items"]
        self.assertEqual((result["kind"],result["phase"],row["quoteTime"]),("","",""))
        self.assertEqual(brief_review.signal_codes({},events),{CODE})
        self.assertEqual(len(row["alerts"]),2)
        self.assertEqual(row["next"]["day"],NEXT)
        self.assertNotIn("change",row["next"])

    def test_ambiguous_or_unfinished_bars(self):
        events = {CODE:[dict(time=moment("10:00").isoformat(),label=SIGNAL)]}
        bad = [None,dict(chart(),time=moment("11:40",NEXT).isoformat()),dict(chart(),source=""),
               dict(chart(),time=moment("16:01",NEXT).isoformat()),dict(chart(),code="000001.SZ"),
               dict(chart(),mode=""),dict(chart(),rows=[[NEXT,10,11,12,8,0]]),
               dict(chart(),rows=[[NEXT,10,11,12,8,1],[NEXT,10,10,12,8,1]])]
        for bars in bad:
            with self.subTest(bars=bars):
                self.assertNotIn("change",review(events=events,charts={CODE:bars})["items"][0]["next"])
        pending = review(events=events,at=moment("14:59",NEXT))
        self.assertEqual(pending["cutoff"],DAY)
        self.assertNotIn("change",pending["items"][0]["next"])

    def test_holiday_and_unknown_calendar(self):
        for day,target in (("2026-09-30","2026-10-08"),("2026-12-31","")):
            with self.subTest(day=day):
                study = dict(plan(),day=day,created=moment("09:10",day).isoformat())
                events = {CODE:[dict(time=moment("10:00",day).isoformat(),label=SIGNAL)]}
                result = review(study=study,events=events,at=moment("16:00",day))
                self.assertEqual(result["items"][0]["next"]["day"],target)


if __name__=="__main__":
    unittest.main()
