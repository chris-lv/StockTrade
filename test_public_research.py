"""只用合成的盘后日线核对公开评分、行业比较和跨日变化。"""
import unittest
from copy import deepcopy
from unittest.mock import patch

from public_research import board, compare_previous, fetch_board


DAY = "2026-12-16"
PRIOR = "2026-12-15"


def sample(count=10, day=DAY):
    rows = [dict(code=f"600{i:03d}.SH", name=f"样本{i}", price=110000, high=12, low=10,
                 amount=100000000, turnover=4, pct=2 if i%2==0 else -2, pe=20, pb=2,
                 industry="制造", standard="甲") for i in range(count)]
    return dict(day=day, industryDay=day, rows=rows)


def first_stock(result):
    return next(row for row in result["rows"] if row["code"]=="600000.SH")


class PublicResearchTests(unittest.TestCase):
    def test_score_and_contributions(self):
        pool = sample()
        pool["rows"][0]["pe"] = 10
        result = board(pool, DAY)
        self.assertEqual(result["weights"], {"行业强度":30,"价格形态":30,"交易活跃":20,"相对估值":20})
        self.assertEqual(result["breadth"], 50)
        self.assertEqual(result["industry_day"], DAY)
        group, = result["industries"]
        self.assertEqual((group["count"],group["up"],group["pct"],group["amount_yuan"]), (10,5,0,10**9))
        row = first_stock(result)
        self.assertEqual((row["rank"],row["price_yuan"],row["median_pe"]), (1,11,20))
        # 半数上涨、行业均值为零，收盘在区间中点，个股 PE 为同行中位数一半。
        self.assertEqual(row["parts"], {"行业强度":50,"价格形态":70,"交易活跃":60,"相对估值":75})
        self.assertEqual(row["contributions"], {"行业强度":15,"价格形态":21,"交易活跃":12,"相对估值":15})
        self.assertEqual((row["coverage"],row["score"],row["missing"]), (100,63,{}))

    def test_pe_bounds_and_renormalization(self):
        pool = sample()
        for r,pe in zip(pool["rows"], [10,20,30,40,50,-1,0,1000,1001,None]):
            r["pe"] = pe
        result = board(pool, DAY)
        self.assertEqual(result["industries"][0]["median_pe"], 30)
        for row in result["rows"]:
            if row["pe"] in (None,-1,0,1000,1001):
                self.assertIsNone(row["parts"]["相对估值"])
                self.assertIsNone(row["contributions"]["相对估值"])
                self.assertTrue(row["missing"]["相对估值"])
                self.assertEqual(row["coverage"], 80)
        # 有效估值从 5 只减到 4 只后，即使自身有正 PE 也无法比较。
        pool["rows"][4]["pe"] = None
        row = first_stock(board(pool, DAY))
        self.assertIsNone(row["median_pe"])
        self.assertEqual((row["coverage"],row["score"]), (80,60))
        self.assertAlmostEqual(row["contributions"]["交易活跃"], 15)

    def test_unusable_industry_does_not_contribute(self):
        for size,stamp in [(9,DAY),(10,""),(10,"2026-12-17")]:
            with self.subTest(size=size, stamp=stamp):
                result = board(dict(sample(size),industryDay=stamp), DAY)
                self.assertEqual(result["industries"], [])
                row = first_stock(result)
                self.assertEqual(set(row["missing"]), {"行业强度","相对估值"})
                self.assertEqual((row["coverage"],row["score"]), (50,66))

    def test_one_classification_and_coverage_before_score(self):
        pool = sample(20)
        for row in pool["rows"][:10]:
            row["standard"] = "乙"
        # 按覆盖行数选取单一标准，平票时按标准名称排序，不混算同名行业。
        result = board(dict(pool, rows=pool["rows"][::-1]), DAY)
        self.assertEqual((result["standard"],result["classified"]), (min("乙","甲"),10))
        pool["rows"][9]["standard"] = "甲"
        result = board(pool, DAY)
        self.assertEqual((result["standard"],result["classified"]), ("甲",11))
        self.assertEqual(result["industries"][0]["count"], 11)
        self.assertEqual(first_stock(result)["coverage"], 50)
        self.assertEqual([r["coverage"] for r in result["rows"]], [100]*11+[50]*9)
        self.assertGreater(result["rows"][11]["score"], result["rows"][10]["score"])

    def test_filter_boundaries_and_stable_ranks(self):
        pool = sample(110)
        pool["rows"][1]["code"] = "688001.SH"
        pool["rows"][2]["amount"] -= 1
        pool["rows"][3].update(high=11,low=11)
        # 同分按成交额、代码排序。多一元不会改变已舍入的活跃分。
        pool["rows"][8]["amount"] += 1
        result = board(pool, DAY)
        self.assertEqual((result["universe"],result["count"]), (110,107))
        self.assertEqual(len(result["rows"]), 107)
        self.assertEqual([r["code"] for r in result["rows"][:3]], ["600008.SH","600000.SH","600004.SH"])
        self.assertEqual([r["rank"] for r in result["rows"]], list(range(1,108)))
        self.assertEqual(result["industries"][0]["count"], 110)
        pool["rows"].reverse()
        self.assertEqual(board(pool, DAY)["rows"], result["rows"])

    def test_previous_sample_and_staleness(self):
        pool, prior = sample(), sample(day=PRIOR)
        prior["rows"][0]["pe"] = None
        old = board(prior, DAY)
        self.assertTrue(old["stale"])
        self.assertEqual((old["day"],old["target_date"]), (PRIOR,DAY))
        current = board(pool, DAY)
        self.assertFalse(current["stale"])
        self.assertIsNone(first_stock(current)["previous"])
        compare_previous(current, old)
        self.assertEqual(current, board(pool, DAY, prior))
        self.assertEqual(current["previous_day"], PRIOR)
        for key in ("rank","score","coverage","industry","contributions"):
            self.assertEqual(first_stock(current)["previous"][key], first_stock(old)[key])
        for key in ("rank","count","pct"):
            self.assertEqual(current["industries"][0]["previous"][key], old["industries"][0][key])
        self.assertEqual(board(pool, DAY, pool)["previous_day"], "")

    def test_group_comparison_tracks_names_not_positions(self):
        pool, prior = sample(20), sample(20, PRIOR)
        for i,(cur,old) in enumerate(zip(pool["rows"],prior["rows"])):
            cur["industry"] = old["industry"] = "制造" if i<10 else "消费"
            cur["pct"] = 1 if i<10 else -2
            old["pct"] = -cur["pct"]
        first, second = board(pool, DAY, prior)["industries"]
        self.assertEqual((first["name"],first["rank"],first["pct"]), ("制造",1,1))
        self.assertEqual(first["previous"], {"rank":2,"pct":-1,"count":10})
        self.assertEqual(second["previous"]["rank"], 1)
        # 变更行业分类标准后，同名行业无法横向追踪。
        for old in prior["rows"]:
            old["standard"] = "乙"
        self.assertTrue(all(g["previous"] is None for g in board(pool, DAY, prior)["industries"]))

    def test_non_current_or_invalid_rows_do_not_enter_breadth(self):
        pool = sample(14)
        pool["rows"][10]["date"] = PRIOR
        pool["rows"][11]["amount"] = float("nan")
        pool["rows"][12]["turnover"] = -1
        pool["rows"][13]["price"] = 130000
        self.assertEqual(board(pool, DAY), board(sample(), DAY))

    def test_private_fields_cannot_change_public_output(self):
        pool = sample()
        original = deepcopy(pool)
        expected = board(pool, DAY)
        self.assertEqual(pool, original)
        pool.update(watchlist=["600000.SH"], funds={"available":999999}, mix={"资金适配":100},
                    flagged={"600000.SH":0}, focus="600000.SH", secret="PRIVATE_SENTINEL")
        pool["rows"][0].update(held=777, shares=100, cost=42, note="PRIVATE_SENTINEL")
        self.assertEqual(board(pool, DAY), expected)

    def test_unusable_pool_is_rejected(self):
        duplicate = sample()
        duplicate["rows"][-1]["code"] = "600000.SH"
        for pool in (sample(0), sample(day="2026-12-17"), sample(day="2026-12-13"), duplicate):
            with self.assertRaises(ValueError):
                board(pool, DAY)

    def test_bad_previous_sample_cannot_block_current(self):
        expected = board(sample(), DAY)
        for prior in (42, "bad", {"day":PRIOR, "rows":None}, sample(day=DAY), sample(day="2026-12-17")):
            self.assertEqual(board(sample(), DAY, prior), expected)

    def test_unpublished_day_uses_prior_classification_and_no_account(self):
        # 直接模拟数据源边界，核对回退后的日期、单位、非 ST 过滤和行业口径。
        codes = [f"sh.60{i:04d}" for i in range(1001)]
        names = [dict(code=c,code_name=c,type="1") for c in codes]
        daily = [dict(code=c,date=PRIOR,tradestatus="1",isST=str(int(i==0)),
                      close="10.52",high="11",low="10",pctChg="1",turn="5",amount="200000000",
                      peTTM="10") for i,c in enumerate(codes)]
        groups = [dict(code=c,industry="制造",industryClassification="甲",updateDate=PRIOR) for c in codes]
        with patch("market.bao_rows",side_effect=iter), patch("baostock.login") as login, \
                patch("baostock.logout") as logout, patch("baostock.query_stock_basic",return_value=names), \
                patch("baostock.query_daily_history_k_AStock",side_effect=[[],daily]) as bars, \
                patch("baostock.query_stock_industry",return_value=groups) as industry, \
                patch("sqlite3.connect",side_effect=AssertionError):
            login.return_value.error_code = "0"
            result = fetch_board(DAY,PRIOR)
            self.assertEqual([c.kwargs["date"] for c in bars.call_args_list],[DAY,PRIOR])
            industry.assert_called_once_with(date=PRIOR)
            logout.assert_called_once()
        self.assertTrue(result["stale"])
        self.assertEqual((result["day"],result["industry_day"],result["count"]),(PRIOR,PRIOR,1000))
        self.assertEqual(result["rows"][0]["price_yuan"],10.52)
        self.assertNotIn("600000.SH",[r["code"] for r in result["rows"]])


if __name__ == "__main__":
    unittest.main()
