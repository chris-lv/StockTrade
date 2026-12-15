"""合成日线上的公式口径、时间边界与语法限制。"""
import unittest

from chart_formula import evaluate


ROWS = [
    ["2026-12-01",1,1,4,.5,100],
    ["2026-12-02",2,2,5,1,110],
    ["2026-12-03",3,3,6,2,120],
    ["2026-12-04",4,7,8,3,130],
    ["2026-12-07",5,4,7,3,140],
    ["2026-12-08",6,8,9,4,150],
]


class ChartFormulaTests(unittest.TestCase):
    def test_prices_arithmetic_and_horizontal_line(self):
        self.assertEqual(evaluate(" +(o + HIGH + low - Close) * 2 / 4 ",ROWS),[2.25,3,4,4,5.5,5.5])
        self.assertEqual(evaluate("OPEN+H+L-C",ROWS),[4.5,6,8,8,11,11])
        self.assertEqual(evaluate("-.125",ROWS),[-.125]*6)
        self.assertEqual(evaluate("ma(C,180)",[]),[])

    def test_rolling_values_and_warmup(self):
        self.assertEqual(evaluate("MA(c,3)",ROWS),[None,None,2,4,14/3,19/3])
        self.assertEqual(evaluate("ema(close,3)",ROWS),[None,None,2,4.5,4.25,6.125])
        self.assertEqual(evaluate("REF(hhv(H,2),1)",ROWS),[None,None,5,6,8,8])
        self.assertEqual(evaluate("LLV(C,2)",ROWS),[None,1,2,3,4,4])
        self.assertEqual(evaluate("Ma(Ref(C,1)+O,2)",ROWS),[None,None,4,6,9.5,11])
        self.assertEqual(evaluate("REF(O,180)",ROWS),[None]*len(ROWS))

    def test_gaps_reset_windows_without_losing_dates(self):
        self.assertEqual(evaluate("1/(O-3)",ROWS),[-.5,-1,None,1,.5,1/3])
        for missing in (None,float("inf"),float("nan")):
            rows = [r.copy() for r in ROWS]
            rows[2][2] = missing
            self.assertEqual(evaluate("MA(C,2)",rows),[None,1.5,None,None,5.5,6])
            self.assertEqual(evaluate("EMA(C,2)",rows),[None,1.5,None,None,5.5,43/6])
            self.assertEqual(evaluate("HHV(C,2)",rows),[None,2,None,None,7,8])
        self.assertEqual(evaluate("C/1e-320",ROWS),[None]*len(ROWS))
        self.assertEqual(evaluate("1e15*2",ROWS),[None]*len(ROWS))

    def test_future_rows_cannot_change_history(self):
        changed = ROWS[:4]+[["2026-12-07",100,500,600,99,0]]
        for formula in ("EMA(C,3)","MA(H+L,2)","HHV(H,3)-LLV(L,2)","REF(EMA(C,2),1)"):
            with self.subTest(formula=formula):
                self.assertEqual(evaluate(formula,ROWS)[:4],evaluate(formula,changed)[:4])
                self.assertEqual(evaluate(formula,ROWS)[:4],evaluate(formula,ROWS[:4]))

    def test_empty_chart_still_rejects_invalid_formulas(self):
        for formula in (None,"","  ","X","V","C[0]","C.real","C.__class__","open('secret')",
                        "SENTINEL(C,1)","C # SENTINEL","C; O","C\n+O","1,2","C if O else H",
                        "1//2","2**10","1%2","0xff","1e999","1j","1e16","C+","C()",
                        "MA(C)","MA(C,2,3)","MA(C,n=3)","REF(C,-1)","REF(C,0)","EMA(C,181)",
                        "HHV(C,1.5)","LLV(C,2+1)","REF(C,0x10)","MA(C,True)","MA(C,2).real",
                        "C"+" "*120,"-"*12+"C","+".join(["MA(C,2)"]*10)):
            with self.subTest(formula=formula):
                with self.assertRaises(ValueError) as caught:
                    evaluate(formula,[])
                self.assertNotIn("SENTINEL",str(caught.exception))


if __name__=="__main__":
    unittest.main()
