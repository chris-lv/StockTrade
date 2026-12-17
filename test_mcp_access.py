"""只用临时协议应答或固定的无效输入，不连接行情源和桌面账户。"""
import json
from pathlib import Path
import sys
import tomllib
import unittest
from unittest.mock import patch

import mcp_access as access


class AccessTests(unittest.TestCase):
    def test_source_and_packaged_config_round_trip(self):
        for command in (["/应用 程序/StockTrade.app/Contents/MacOS/StockTradeMCP"],
                        [r"C:\用户 目录\StockTrade\StockTradeMCP.exe"],
                        ['/项目 "测试"/.venv-mcp/bin/python', "-B", '/项目 "测试"/stocktrade_mcp.py']):
            with self.subTest(command=command), patch.object(access, "launch_command", return_value=command):
                s = access.settings()
                expected = dict(command=command[0], args=command[1:])
                self.assertEqual(s["packaged"], len(command) == 1)
                self.assertEqual(tomllib.loads(s["toml"]), {"mcp_servers": {"stocktrade": expected}})
                self.assertEqual(json.loads(s["json"]), {"mcpServers": {"stocktrade": expected}})

    def test_packaged_entry_is_next_to_gui(self):
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", "/app/StockTrade"):
            name = "StockTradeMCP.exe" if sys.platform == "win32" else "StockTradeMCP"
            self.assertEqual(access.launch_command(), [str(Path("/app") / name)])

    def test_missing_entry(self):
        with patch.object(access, "launch_command", return_value=[str(Path(__file__) / "absent")]):
            self.assertFalse(access.settings()["available"])
            with patch("asyncio.create_subprocess_exec") as spawn:
                self.assertEqual(access.check()["checks"][0]["status"], "error")
                spawn.assert_not_called()

    def test_probe_does_not_echo_child_output(self):
        command = [sys.executable, "-c", "print('PRIVATE_SENTINEL')"]
        with patch.object(access, "_available", return_value=True):
            result = access.check(command=command)
        self.assertEqual(result["checks"][-1]["status"], "error")
        self.assertNotIn("PRIVATE_SENTINEL", str(result))
        self.assertNotIn(sys.executable, str(result))

    def test_unexpected_tools_and_versions_stop_before_online_requests(self):
        for version, label in [("0.0.0", "协议握手"), (access.APP_VERSION, "只读工具")]:
            hello = dict(protocolVersion="2025-11-25", serverInfo=dict(name="StockTrade", version=version))
            with patch.object(access, "_request", side_effect=[hello, None, {"tools": []}]) as request:
                result = access.check(True, [sys.executable, "-B", __file__ + ".missing"])
                self.assertEqual(result["checks"][0]["label"], "启动入口")
                request.assert_not_called()
                with patch.object(access, "_available", return_value=True):
                    result = access.check(True, [sys.executable, "-c", "import sys;sys.stdin.read()"])
                self.assertEqual(result["checks"][-1]["label"], label)
                self.assertEqual(result["checks"][-1]["status"], "error")
                self.assertLessEqual(request.await_count, 3)

    def test_source_warnings_are_separate_from_connection_errors(self):
        row = dict(source="腾讯行情", code=access.SAMPLE, time="2026-12-16T10:00:00+08:00", price=10)
        for status, severity in [("有效", "ok"), ("延迟", "warn"), ("参考", "warn")]:
            result = {"structuredContent": {"quotes": [dict(row, status=status)]}}
            self.assertEqual(access._source_result("公开行情", result)[1], severity)
        data = dict(code=access.SAMPLE, bars=[{"date":"2026-12-15"}], actual_count=1, shortfall=19,
                    source="腾讯行情", target_date="2026-12-15", missing_dates=[])
        for item, status in [(data, "warn"), ({"error":"calendar_unknown"}, "warn"),
                             ({"error":"bars_unavailable"}, "error")]:
            self.assertEqual(access._source_result("历史日线", {"structuredContent":item})[1], status)

    def test_real_offline_handshake(self):
        server = Path(__file__).with_name("stocktrade_mcp.py").resolve()
        result = access.check(command=[sys.executable, "-B", str(server)])
        self.assertFalse(result["online"])
        self.assertEqual([(row["label"], row["status"]) for row in result["checks"]],
                         [("协议握手","ok"), ("只读工具","ok")])
        self.assertIn("5 项工具", result["checks"][-1]["detail"])


if __name__ == "__main__":
    unittest.main()
