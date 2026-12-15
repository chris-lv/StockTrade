"""只用模拟密钥库和内存配置，核对会话复用、图表偏好与简报隔离。"""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from unittest.mock import call, patch

import market
import reports


class KeySessionTests(unittest.TestCase):
    def setUp(self):
        self.backend = self.enterContext(patch.object(reports.Keys,"native")).return_value
        self.read = self.backend.get_password
        self.keys = reports.Keys()

    def test_concurrent_requests_share_one_authorization(self):
        # 模拟手动与定时解读在同一会话中同时首次请求密钥。
        start = Barrier(4,timeout=5)
        self.read.return_value = "mock-deepseek"
        def request():
            start.wait()
            return self.keys.get("deepseek")
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(request) for _ in range(4)]
            self.assertEqual([job.result() for job in jobs],["mock-deepseek"]*4)
        self.assertEqual(self.keys.get("deepseek"),"mock-deepseek")
        self.read.assert_called_once_with("StockTrade.AI","deepseek")

    def test_vendor_and_session_isolation(self):
        self.read.side_effect = ["mock-deepseek","mock-openai","mock-next-run"]
        self.assertEqual(self.keys.get("deepseek"),"mock-deepseek")
        self.assertEqual(self.keys.get("openai"),"mock-openai")
        self.assertEqual(self.keys.get("deepseek"),"mock-deepseek")
        self.assertEqual(reports.Keys().get("deepseek"),"mock-next-run")
        self.assertEqual(self.read.call_args_list,
                         [call("StockTrade.AI",v) for v in ("deepseek","openai","deepseek")])

    def test_denied_or_empty_read_can_retry(self):
        self.read.side_effect = [PermissionError(),None,"","mock-granted"]
        with self.assertRaises(PermissionError):
            self.keys.get("deepseek")
        self.assertFalse(self.keys.get("deepseek"))
        self.assertFalse(self.keys.get("deepseek"))
        self.assertEqual(self.keys.get("deepseek"),"mock-granted")
        self.assertEqual(self.keys.get("deepseek"),"mock-granted")
        self.assertEqual(self.read.call_count,4)

    def test_save_replaces_cached_value_only_after_success(self):
        self.read.return_value = "mock-original"
        self.keys.get("deepseek")
        self.keys.save("deepseek","mock-temporary",False)
        self.backend.set_password.assert_not_called()
        self.assertEqual(self.keys.get("deepseek"),"mock-temporary")
        self.keys.save("deepseek","mock-updated",True)
        self.backend.set_password.assert_called_once_with("StockTrade.AI","deepseek","mock-updated")
        self.backend.set_password.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.keys.save("deepseek","mock-rejected",True)
        self.assertEqual(self.keys.get("deepseek"),"mock-updated")
        self.assertEqual(self.read.call_count,1)


class ChartPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.line = dict(name="本地上轨",expression="MA(CLOSE,20)*1.05",code="000001.SZ",
                         color="#abcd12",enabled=True)

    def test_settings_round_trip_and_report_isolation(self):
        cfg = reports.defaults()
        colors = dict(reports.CHART_COLORS,rise="#019347",fall="#d73455",ma20="#2b44aa")
        style = dict(colors=colors,follow=False,lines=[self.line,
                     dict(self.line,name="参考线",expression="12.50",enabled=False)])
        cfg["chartStyle"] = style
        # 复用桌面的校验和加载流程，序列化过程不需要打开用户数据库。
        restored = reports.configured(json.loads(json.dumps(reports.validate(cfg))))
        self.assertEqual(restored["chartStyle"],style)
        at = datetime(2026,12,15,10,30,tzinfo=market.ZONE)
        def messages(settings):
            return reports.local_report(reports.MANUAL,at,{}, {},[],settings,{})[2]
        self.assertEqual(messages(restored),messages(reports.defaults()))

    def test_old_or_damaged_chart_settings_keep_other_preferences(self):
        old = dict(schedule=True,slots=[],plan=dict(commission=4))
        for saved in (old,dict(old,chartStyle=dict(colors=dict(ma5="bad")))):
            cfg = reports.configured(saved)
            self.assertEqual(cfg["chartStyle"],dict(colors=reports.CHART_COLORS,follow=True,lines=[]))
            self.assertTrue(cfg["schedule"])
            self.assertEqual(cfg["slots"],[])
            self.assertEqual(cfg["plan"]["commission"],4)
        partial = reports.chart_style(dict(colors=dict(ma5="#AABBCC")))
        self.assertEqual(partial["colors"],dict(reports.CHART_COLORS,ma5="#aabbcc"))

    def test_invalid_chart_settings_rejected_on_save(self):
        bad = [dict(colors=dict(rise="#abc")),dict(colors=dict(rise="#123abc",fall="#123ABC")),
               dict(follow=1),dict(lines=[dict(self.line,name=str(i)) for i in range(7)]),
               dict(lines=[self.line,self.line])]
        for change in (dict(name="ma20"),dict(code="000001"),dict(color="red"),dict(enabled=1),
                       dict(expression="MA(C,0)"),dict(expression="UNKNOWN(C,5)")):
            bad.append(dict(lines=[dict(self.line,**change)]))
        for style in bad:
            with self.subTest(style=style), self.assertRaises(ValueError):
                reports.validate(dict(reports.defaults(),chartStyle=style))


if __name__=="__main__":
    unittest.main()
