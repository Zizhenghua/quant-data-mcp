"""
测试 MCP 新工具是否可调

工具清单：
  1. run_multi_backtest  - 多股回测
  2. auto_tune           - 参数寻优（小范围，~30 个组合）
  3. get_fin_history     - 财务历史
  4. generate_strategy_code - AI 生成策略代码
  5. analyze_stock       - 组合分析
"""
from quant_data_mcp.client import QuantDataClient
import json
import time

client = QuantDataClient()
print("API Key:", "已配置" if client.api_key else "未配置")


def section(title):
    print()
    print("=" * 60)
    print(title)
    print("=" * 60)


def safe(label, fn):
    """跑一个测试，捕获异常"""
    try:
        start = time.time()
        result = fn()
        elapsed = time.time() - start
        print(f"✅ {label}（耗时 {elapsed:.1f}s）")
        print(json.dumps(result, ensure_ascii=False, indent=2)[:1500])
    except Exception as e:
        print(f"❌ {label} 失败：{e}")


# ============================================================
# 1. run_multi_backtest - 多股回测
# ============================================================
section("[1] run_multi_backtest - 多股回测")


def test_multi_backtest():
    return client.call("POST", "/multi-backtest/run", json={
        "codes": ["600519", "000001"],
        "startDate": "2024-01-01",
        "endDate": "2024-12-31",
        "strategyTypes": ["MA_CROSS"],
        "combinationMode": "OR",
        "positionRatio": 1.0,
        "stopLoss": -5,
        "takeProfit": 10,
        "initialCapital": 1000000,
    }, timeout=180)


safe("run_multi_backtest(600519 + 000001)", test_multi_backtest)


# ============================================================
# 2. auto_tune - 参数寻优（小范围）
#    止损: -10, -5, 0         → 3 个值
#    止盈: 0, 5, 10, 15, 20   → 5 个值
#    总共 3 × 5 = 15 个组合，预计几秒~几十秒
# ============================================================
section("[2] auto_tune - 参数寻优（15 个组合）")


def test_auto_tune():
    return client.call("POST", "/auto-tune/run", json={
        "codes": ["600519"],
        "startDate": "2024-01-01",
        "endDate": "2024-06-30",       # 缩短周期，加速
        "strategyType": "MA_CROSS",
        "positionRatio": 1.0,
        "minStopLoss": -10,
        "maxStopLoss": 0,
        "stepStopLoss": 5,             # 3 个值：-10, -5, 0
        "minTakeProfit": 0,
        "maxTakeProfit": 20,
        "stepTakeProfit": 5,           # 5 个值：0, 5, 10, 15, 20
        "optimizeTarget": "RETURN",
    }, timeout=300)


safe("auto_tune(600519, 15 combos)", test_auto_tune)


# ============================================================
# 3. get_fin_history - 财务历史
# ============================================================
section("[3] get_fin_history - 财务历史")


def test_fin_history():
    return client.call("GET", "/fin/history/600519", params={"n": 8})


safe("get_fin_history(600519, n=8)", test_fin_history)


# ============================================================
# 4. generate_strategy_code - AI 生成策略代码
# ============================================================
section("[4] generate_strategy_code - AI 生成策略代码")


def test_generate_code():
    return client.call("POST", "/ai/generate-code", json={
        "prompt": "帮我写一个茅台的双均线金叉回测策略",
        "language": "python",
    }, timeout=120)


safe("generate_strategy_code(双均线金叉)", test_generate_code)


# ============================================================
# 5. analyze_stock - 组合分析
#    注意：这个工具在 server.py 里实现，不在 client 里，
#    所以直接模拟它内部的调用逻辑
# ============================================================
section("[5] analyze_stock - 组合分析")


def test_analyze_stock():
    """模拟 server.py 里 analyze_stock 的调用逻辑"""
    import asyncio

    async def _run():
        loop = asyncio.get_event_loop()

        def safe_call(method, path, **kwargs):
            try:
                return client.call(method, path, **kwargs)
            except Exception as e:
                return {"error": str(e)}

        realtime, kline, fin, factor = await asyncio.gather(
            loop.run_in_executor(None, lambda: safe_call("GET", "/stock/realtime/600519")),
            loop.run_in_executor(None, lambda: safe_call("GET", "/stock/detail/600519")),
            loop.run_in_executor(None, lambda: safe_call("GET", "/fin/latest/600519")),
            loop.run_in_executor(None, lambda: safe_call("GET", "/factor/ranking", params={"topN": 500})),
        )

        factor_rank = None
        if isinstance(factor, list):
            for item in factor:
                if item.get("code") == "600519":
                    factor_rank = item
                    break

        signal = None
        if isinstance(kline, list) and len(kline) >= 20:
            closes = [b["close"] for b in kline if b.get("close")]
            if len(closes) >= 20:
                ma5 = sum(closes[-5:]) / 5
                ma20 = sum(closes[-20:]) / 20
                signal = {
                    "ma5": round(ma5, 2),
                    "ma20": round(ma20, 2),
                    "trend": "多头" if ma5 > ma20 else "空头",
                    "last_close": closes[-1],
                }

        return {
            "code": "600519",
            "realtime": realtime,
            "kline_summary": {
                "count": len(kline) if isinstance(kline, list) else 0,
                "latest": kline[-1] if isinstance(kline, list) and kline else None,
            },
            "financial": fin,
            "factor_rank": factor_rank,
            "technical_signal": signal,
        }

    return asyncio.run(_run())


safe("analyze_stock(600519)", test_analyze_stock)


# ============================================================
print()
print("=" * 60)
print("全部测试完成")
print("=" * 60)

client.close()