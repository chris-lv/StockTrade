"""桌面端的只读 MCP 接入配置与诊断。仅依赖标准库，不访问个人设置。"""
import asyncio
import json
import os
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

APP_VERSION = "0.12.0"
TOOLS = {"get_quotes", "get_daily_bars", "run_backtest", "rank_candidates", "compare_industries"}
SAMPLE = "600036.SH"


def launch_command():
    if getattr(sys, "frozen", False):
        name = "StockTradeMCP.exe" if sys.platform == "win32" else "StockTradeMCP"
        return [str(Path(sys.executable).with_name(name))]
    root = Path(__file__).resolve().parent
    # 保留虚拟环境的解释器路径，解析符号链接会丢失该环境安装的 SDK。
    python = root / ".venv-mcp" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.is_file() and find_spec("mcp") is not None:
        python = Path(sys.executable)
    return [str(python), "-B", str(root / "stocktrade_mcp.py")]


def _available(command):
    return (Path(command[0]).is_file() and os.access(command[0], os.X_OK)
            and (len(command) == 1 or Path(command[-1]).is_file()))


def settings():
    command = launch_command()
    spec = dict(command=command[0], args=command[1:])
    # TOML 基本字符串也使用双引号和反斜线转义。路径中的中文、空格保持原样。
    toml = ["[mcp_servers.stocktrade]"]
    for key, value in spec.items():
        toml.append(f"{key} = " + json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f"))
    return dict(packaged=len(command) == 1, available=_available(command), toml="\n".join(toml),
                json=json.dumps({"mcpServers": {"stocktrade": spec}}, ensure_ascii=False, indent=2))


def _source_result(label, result):
    data = result["structuredContent"]
    if result.get("isError") or "error" in data:
        if data.get("error") == "calendar_unknown":
            return label, "warn", "交易日历待确认，暂时无法核对收盘日。"
        return label, "error", "未取得有效数据，请检查网络或稍后重试。"
    if label == "公开行情":
        quote = data["quotes"][0]
        if quote["code"] != SAMPLE or quote.get("price") is None:
            return label, "error", "未取得样本报价，请稍后重试。"
        status = quote["status"]
        level = "ok" if status in ("有效", "收盘", "午收") else "warn"
        return label, level, f"{quote['source']} · {quote['time'][:19].replace('T',' ')} · {status}"
    if data["code"] != SAMPLE or not data["bars"]:
        return label, "error", "样本暂无已收盘日线。"
    complete = (data["actual_count"] == len(data["bars"]) == 20 and not data["missing_dates"]
                and not data["shortfall"] and data["bars"][-1]["date"] == data["target_date"])
    detail = f"{data['source']} · 截至 {data['bars'][-1]['date']} · {len(data['bars'])} 根"
    return label, "ok" if complete else "warn", detail if complete else detail + "，数据不完整"


async def _request(proc, number, method, params):
    message = dict(jsonrpc="2.0", method=method, params=params)
    if number:
        message["id"] = number
    proc.stdin.write((json.dumps(message) + "\n").encode())
    await proc.stdin.drain()
    if not number:
        return
    reply = json.loads(await proc.stdout.readline())
    if reply.get("jsonrpc") != "2.0" or reply.get("id") != number or "error" in reply:
        raise ValueError
    return reply["result"]


async def _probe(command, online, add):
    # 只对本应用的固定入口发起标准协议请求。GUI 不接受外部传入的命令或工具参数。
    stage = "启动入口"
    proc = None
    try:
        async with asyncio.timeout(15):
            proc = await asyncio.create_subprocess_exec(
                *command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            stage = "协议握手"
            hello = await _request(proc, 1, "initialize", dict(
                protocolVersion="2025-11-25", capabilities={},
                clientInfo=dict(name="stocktrade-check", version=APP_VERSION)))
            info = hello["serverInfo"]
            if (info["name"] != "StockTrade" or info["version"] != APP_VERSION
                    or hello["protocolVersion"] != "2025-11-25"):
                add(stage, "error", "入口版本与桌面不匹配，请使用同一版本的完整安装包。")
                return
            await _request(proc, None, "notifications/initialized", {})
            add(stage, "ok", f"StockTrade {APP_VERSION} · 标准输入输出")
            stage = "只读工具"
            tools = (await _request(proc, 2, "tools/list", {}))["tools"]
            if (len(tools) != len(TOOLS) or {t["name"] for t in tools} != TOOLS or
                    any(t["annotations"].get("readOnlyHint") is not True or
                        t["annotations"].get("destructiveHint") is not False for t in tools)):
                add(stage, "error", "工具范围或只读声明异常，请核对安装包。")
                return
            # 指数回测会在参数校验阶段被拒绝，不会触发日历或行情查询。
            stage = "参数校验"
            result = await _request(proc, 3, "tools/call",
                                    dict(name="run_backtest", arguments={"code": "000001.SH"}))
            data = result["structuredContent"]
            if result.get("isError") is not True or data.get("error") != "invalid_arguments" or data.get("field") != "code":
                raise ValueError
            add("只读工具", "ok", f"发现 {len(TOOLS)} 项工具，已正确拒绝不支持的指数回测。")
        if online:
            for number, stage, name, args in (
                (4, "公开行情", "get_quotes", dict(codes=[SAMPLE])),
                (5, "历史日线", "get_daily_bars", dict(code=SAMPLE, count=20)),
            ):
                async with asyncio.timeout(32):
                    result = await _request(proc, number, "tools/call", dict(name=name, arguments=args))
                    add(*_source_result(stage, result))
        stage = "进程退出"
        proc.stdin.close()
        if await asyncio.wait_for(proc.wait(), timeout=4) != 0:
            raise ValueError
    except TimeoutError:
        add(stage, "error", "响应超时，请稍后重试。" if online else "响应超时，请核对入口和运行权限。")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        # 不把协议原文、错误堆栈、环境变量或本机路径传到页面。
        add(stage, "error", "检查失败，请重新完整安装应用。" if len(command) == 1
            else "检查失败，请核对 Python 环境和 requirements-mcp.txt 中的依赖。")
    finally:
        if proc and proc.returncode is None:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), timeout=1)
            except TimeoutError:
                if proc.returncode is None:
                    proc.terminate()
                await proc.wait()


def check(online=False, command=None):
    command = command or launch_command()
    checks = []

    def add(label, status, detail):
        checks.append(dict(label=label, status=status, detail=detail))

    if not _available(command):
        add("启动入口", "error", "未找到可执行的 StockTradeMCP，请重新完整安装应用。" if len(command) == 1
            else "请在源码目录创建 .venv-mcp 环境并安装 MCP 依赖，确认入口脚本存在。")
    else:
        asyncio.run(_probe(command, online, add))
    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    return dict(online=online, checkedAt=stamp, checks=checks)
