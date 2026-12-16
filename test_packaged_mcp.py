"""从实际安装路径启动独立入口，在无行情网络时也可完成验收。"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

import mcp_access


async def verify(server):
    for mode in ("auto", "legacy"):
        async with Client(server, mode=mode, read_timeout_seconds=30) as client:
            assert client.server_info.name == "StockTrade"
            assert client.server_info.version == mcp_access.APP_VERSION
            tools = (await client.list_tools()).tools
            assert sorted(t.name for t in tools) == ["get_daily_bars", "get_quotes", "run_backtest"]
            assert all(t.annotations.read_only_hint and not t.annotations.destructive_hint for t in tools)
            # 指数不能进行主板股票回测，必须在获取任何行情之前返回受控错误。
            result = await client.call_tool("run_backtest", {"code": "000001.SH"})
            assert result.is_error and result.structured_content["error"] == "invalid_arguments"
            assert result.structured_content["field"] == "code"
            assert json.loads(result.content[0].text) == result.structured_content
        print("PASS packaged StockTradeMCP", mcp_access.APP_VERSION, mode)


if __name__ == "__main__":
    command = str(Path(sys.argv[1]).resolve(strict=True))
    # 自检有自己的事件循环，退出后再用官方客户端独立验证两代协议。
    report = mcp_access.check(False, command=[command])
    assert report["checks"] and all(c["status"] == "ok" for c in report["checks"]), report
    asyncio.run(verify(StdioServerParameters(command=command)))
