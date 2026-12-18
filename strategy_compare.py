"""桌面策略对照只复用本次回测的日线和参数，不读账户或重新拉取行情。"""
import strategy
from research import completed


def compare(args, chart, day, plan, calendar):
    if chart.get("code") and chart["code"]!=args["code"]:
        return dict(issue="日线标的与回测代码不一致，请刷新后重试")
    bars = completed(chart,day)
    variants = [dict(args,kind=kind) for kind in ("ma","breakout")]
    # 突破信号需要多一根预热日线。先取共同区间再用相同本金重跑，避免截断曲线时继承旧仓。
    windows = [strategy.backtest_window(v,bars) for v in variants]
    count = min(len(rows)-warmup for rows,warmup in windows)
    if count<20:
        return dict(issue=f"扣除预热后共同样本仅 {max(0,count)} 日，至少需要 20 日，请缩短长窗口或更换标的")
    try:
        tests = [strategy.backtest(dict(v,period=count),chart,day,plan,calendar) for v in variants]
    except ValueError as exc:
        # 额外预热日的缺口只影响对照，保留已通过校验的单策略结果。
        return dict(issue=str(exc))

    sample = bars[-count:]
    days = [bar[0] for bar in sample]
    rows = []
    for test in tests:
        if [point["day"] for point in test["curve"]]!=days:
            return dict(issue="两种策略的交易日不一致，请更新日线后重试")
        end = test["curve"][-1]
        rows.append(dict(kind=test["args"]["kind"],value=end["value"],excess=round(end["value"]-end["base"],3),
                         drawdown=test["drawdown"],fees=test["fees"],trades=len(test["trades"]),
                         wins=test["wins"],exits=test["exits"]))
    # 持有基准从首日开盘开始，以收盘价更新峰值，避免用取整后的收益率计算回撤。
    peak = sample[0][1]
    drawdown = 0
    for bar in sample:
        peak = max(peak,bar[2])
        drawdown = max(drawdown,(1-bar[2]/peak)*100)
    rows.append(dict(kind="hold",value=tests[0]["curve"][-1]["base"],drawdown=round(drawdown,2)))
    return dict(start=days[0],end=days[-1],count=count,rows=rows)
