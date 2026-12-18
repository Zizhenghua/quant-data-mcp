"""
Quant Data MCP Server

把 Quant Data API 包装成 MCP 工具。
"""

import asyncio
import copy
import json
from datetime import date, datetime
from typing import Any, Dict, List

import mcp.server.stdio
import mcp.types as types
from mcp.server import Server

from .client import QuantDataClient


# 创建 MCP Server
app = Server("quant-data-mcp")

# 全局 client
_client: QuantDataClient = None
_tools_cache: List[Dict[str, Any]] = []


def get_client() -> QuantDataClient:
    global _client
    if _client is None:
        _client = QuantDataClient()
    return _client


def load_tools() -> List[Dict[str, Any]]:
    """从后端加载工具列表"""
    global _tools_cache
    if not _tools_cache:
        client = get_client()
        _tools_cache = client.get_tools()
    return _tools_cache


def _tool(name: str, description: str, properties: Dict[str, Any] = None,
          required: List[str] = None) -> Dict[str, Any]:
    schema = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


def _meta(as_of=None, source=None, stale=None, methodology=None, notes=None, **extra):
    value = {}
    if as_of is not None:
        value["dataAsOf"] = as_of
    if source is not None:
        value["source"] = source
    if stale is not None:
        value["stale"] = stale
    if methodology:
        value["methodology"] = methodology
    if notes:
        value["notes"] = notes if isinstance(notes, list) else [notes]
    value.update(extra)
    return value


def _attach_meta(data, meta):
    """Attach additive metadata without changing the existing data shape."""
    if not meta:
        return data
    if isinstance(data, dict):
        existing = data.get("meta")
        data["meta"] = {**meta, **existing} if isinstance(existing, dict) else meta
        return data
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "meta" not in item:
                item["meta"] = meta
    return data


def _parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except Exception:
        return None


def _is_stale(as_of):
    parsed = _parse_date(as_of)
    return parsed < date.today() if parsed else None


def _safe_call(client, method, path, **kwargs):
    try:
        return client.call(method, path, **kwargs)
    except Exception as exc:
        return {"error": str(exc)}


def _market_meta(client):
    freshness = _safe_call(client, "GET", "/market/freshness")
    as_of = freshness.get("lastUpdate") if isinstance(freshness, dict) else None
    meta = _meta(
        as_of,
        "realtime",
        _is_stale(as_of),
        "涨跌家数、涨跌停家数基于 realtime 表；涨停/跌停按涨跌幅阈值统计，与媒体实际封板口径可能不同。",
        ["数据早于今天时 stale=true，请先确认数据日期。"] if as_of else [],
    )
    if isinstance(freshness, dict):
        for key in ("lagMinutes", "totalCount"):
            if key in freshness:
                meta[key] = freshness[key]
    return meta


def _sector_meta(client):
    sector = _safe_call(client, "GET", "/sector/freshness")
    market = _safe_call(client, "GET", "/market/freshness")
    as_of = sector.get("lastUpdate") if isinstance(sector, dict) else None
    market_as_of = market.get("lastUpdate") if isinstance(market, dict) else None
    stale = _is_stale(as_of)
    if as_of and market_as_of:
        stale = _parse_date(as_of) < _parse_date(market_as_of)
    return _meta(
        as_of,
        "sw_index_daily",
        stale,
        "行业涨跌幅取 sw_index_daily 最新交易日；stale=true 表示落后于市场最新数据。",
        ["行业数据可能因采集权限或任务失败而停留在旧日期。"] if stale else [],
        marketDataAsOf=market_as_of,
    )


def _financial_meta(data):
    rows = data if isinstance(data, list) else [data]
    rows = [row for row in rows if isinstance(row, dict)]
    as_of = max((row.get("endDate") for row in rows if row.get("endDate")), default=None)
    updated = max((row.get("updateTime") for row in rows if row.get("updateTime")), default=None)
    return _meta(
        as_of,
        "fin_indicator",
        None,
        "财务指标为报告期口径；endDate 是报告期，updateTime 是入库刷新时间。",
        ["revenue 字段已发现与部分公司公开合并报表不一致，请以正式财报核对；净利润通常较接近。"],
        updatedAt=updated,
    )


def _compact_single_result(data):
    if not isinstance(data, dict):
        return data
    result = dict(data)
    for key in ("trades", "signals"):
        value = result.pop(key, None)
        if isinstance(value, list):
            result[f"{key}Count"] = len(value)
    return result


def _compact_multi_result(data):
    if not isinstance(data, dict):
        return data
    result = dict(data)
    for key in ("dates", "strategyValues", "holdValues",
                "benchmarkShValues", "benchmarkZz500Values"):
        result.pop(key, None)
    if isinstance(result.get("results"), list):
        result["results"] = [_compact_single_result(row) for row in result["results"]]
    return result


NEW_TOOLS = [
    _tool(
        "get_data_freshness",
        "查询市场行情和行业数据的最新日期、条数与更新延迟；不缓存。"
        "返回的 meta 字段说明该次检查的时间。",
    ),
    _tool(
        "get_market_sentiment",
        "汇总当前市场情绪：涨跌家数、涨停跌停、涨跌幅分布、成交额集中度、量比异动和振幅极端。"
        "只使用 realtime 市场数据；行业数据需另行查看 get_sector_performance 的 meta.stale。",
    ),
    _tool(
        "get_stock_valuation",
        "查询个股最新估值：PE、PE-TTM、PB、PS、总市值、流通市值和估值日期。",
        {"code": {"type": "string", "description": "股票代码，如 600519"}},
        ["code"],
    ),
    _tool(
        "get_stock_rankings",
        "查询实时涨幅榜、跌幅榜或换手率榜（后端各返回前 20 只，排除指数）。",
        {
            "type": {
                "type": "string",
                "enum": ["gainers", "losers", "turnover"],
                "default": "gainers",
                "description": "gainers=涨幅榜，losers=跌幅榜，turnover=换手率榜",
            }
        },
    ),
    _tool(
        "get_sector_amount_ranking",
        "查询最新行业成交额排行；返回行带 meta.dataAsOf 和 meta.stale。",
    ),
    _tool(
        "get_top_roe",
        "查询后端提供的 ROE 排名数据。",
    ),
    _tool(
        "backtest_matrix",
        "对多只股票 × 多个策略逐策略运行回测，返回每个股票每个策略的收益、回撤、胜率、交易次数和最佳策略。"
        "该工具在 MCP 层循环调用现有 multi-backtest 接口；每只股票独立计算，不生成组合净值。"
        "默认会省略 trades/signals 明细。",
        {
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "股票代码列表，如 [\"600519\", \"000858\"]",
            },
            "strategies": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["MA_CROSS", "MACD", "RSI", "BOLLINGER", "KDJ", "VOLUME_BREAKOUT"],
                },
                "description": "策略列表；不传则跑全部 6 个",
            },
            "startDate": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
            "endDate": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
            "stopLoss": {"type": "number", "default": -5},
            "takeProfit": {"type": "number", "default": 10},
            "positionRatio": {"type": "number", "default": 1.0},
            "initialCapital": {"type": "number", "default": 1000000},
            "enableMarketFilter": {"type": "boolean", "default": False},
            "marketIndexCode": {"type": "string", "default": "sh000300"},
        },
        ["codes", "startDate", "endDate"],
    ),
]


def _enrich_backend_tool(tool):
    fn = copy.deepcopy(tool.get("function", {}))
    name = fn.get("name", "")
    desc = fn.get("description", "")
    if "meta" not in desc:
        desc += " 返回数据或行中可能带 meta 字段（dataAsOf/source/stale/notes）。"
    params = fn.setdefault("parameters", {})
    props = params.setdefault("properties", {})

    if name == "run_backtest":
        props["compact"] = {
            "type": "boolean",
            "default": True,
            "description": "true 时省略 trades/signals 明细，只保留摘要；false 返回完整结果",
        }
        props["combinationMode"] = {
            "type": "string",
            "enum": ["AND", "OR"],
            "default": "OR",
            "description": "多策略同时传入时使用；AND=全部满足，OR=任一满足",
        }
        props["positionRatio"] = {"type": "number", "default": 1.0}
        props["initialCapital"] = {"type": "number", "default": 1000000}
        desc += " 多策略会被合成一个信号，不会返回每个策略各自的结果；默认 OR。"
    elif name == "run_multi_backtest":
        props["compact"] = {
            "type": "boolean",
            "default": True,
            "description": "true 时省略每只股票的 trades/signals 明细和净值曲线",
        }
        desc += " 每只股票独立回测；不会合成组合净值。多策略在单只股票内部按 combinationMode 合并。"
    elif name == "get_market_stats":
        desc += " 涨停/跌停按涨跌幅阈值统计，可能与媒体实际封板数字不同。"
    elif name == "get_sector_performance":
        desc += " meta.stale=true 表示行业数据不是最新交易日。"
    elif name in ("get_fin_latest", "get_fin_history"):
        desc += " revenue 字段已发现与部分公开合并报表不一致，使用前需核对。"
    elif name == "get_stock_kline":
        desc += " 每行带 date；数据为平台历史行情。"
    fn["description"] = desc
    return fn


@app.list_tools()
async def list_tools() -> List[types.Tool]:
    """MCP 协议：列出所有工具"""
    tools = load_tools()
    result = []
    names = set()
    for t in tools:
        fn = _enrich_backend_tool(t)
        result.append(
            types.Tool(
                name=fn.get("name", ""),
                description=fn.get("description", ""),
                inputSchema=fn.get("parameters", {"type": "object", "properties": {}}),
            )
        )
        names.add(fn.get("name", ""))
    for t in NEW_TOOLS:
        if t["name"] in names:
            continue
        result.append(
            types.Tool(
                name=t["name"],
                description=t["description"],
                inputSchema=t["inputSchema"],
            )
        )
    return result


@app.call_tool()
async def call_tool(name: str, arguments: Dict[str, Any]) -> List[types.TextContent]:
    """MCP 协议：调用工具"""
    client = get_client()

    try:
        meta = {}
        if name == "get_stock_realtime":
            code = arguments["code"]
            data = client.call("GET", f"/stock/realtime/{code}")
            if isinstance(data, dict):
                as_of = data.get("updateTime")
                meta = _meta(
                    as_of, "realtime", _is_stale(as_of),
                    "个股实时快照；价格、成交量来自平台 realtime 表。",
                )

        elif name == "get_stock_kline":
            code = arguments["code"]
            params = {}
            if arguments.get("startDate"):
                params["startDate"] = arguments["startDate"]
            if arguments.get("endDate"):
                params["endDate"] = arguments["endDate"]
            data = client.call("GET", f"/stock/detail/{code}", params=params)
            # 每行本身有 date；不为上千行重复附加 meta。

        elif name == "get_market_stats":
            data = client.call("GET", "/market/stats")
            meta = _market_meta(client)

        elif name == "get_sector_performance":
            data = client.call("GET", "/sector/performance")
            meta = _sector_meta(client)

        elif name == "filter_stocks":
            data = client.call("POST", "/stock/filter", json=arguments)
            meta = _market_meta(client)

        elif name == "get_fin_latest":
            code = arguments["code"]
            data = client.call("GET", f"/fin/latest/{code}")
            meta = _financial_meta(data)

        # ============================================================
        # 原有新增工具
        # ============================================================

        elif name == "run_backtest":
            payload = {
                "codes": [arguments["code"]],
                "startDate": arguments["startDate"],
                "endDate": arguments["endDate"],
                "strategyTypes": arguments.get("strategyTypes", ["MA_CROSS"]),
                "combinationMode": arguments.get("combinationMode", "OR"),
                "positionRatio": arguments.get("positionRatio", 1.0),
                "stopLoss": arguments.get("stopLoss", -5),
                "takeProfit": arguments.get("takeProfit", 10),
                "initialCapital": arguments.get("initialCapital", 1000000),
                "enableMarketFilter": arguments.get("enableMarketFilter", False),
                "marketIndexCode": arguments.get("marketIndexCode", "sh000300"),
            }
            result = client.call("POST", "/multi-backtest/run", json=payload, timeout=120)
            if isinstance(result, dict) and result.get("results"):
                data = result["results"][0]
            else:
                data = result
            if arguments.get("compact", True):
                data = _compact_single_result(data)
            meta = _meta(
                arguments["endDate"], "backtest", False,
                "回测使用平台 history、adj_factor、stk_limit；按区间末日前复权，计入佣金、滑点和印花税。",
                [
                    "多策略同时传入时会合成一个信号（combinationMode），不是各策略分别结果。",
                    "compact=true 会省略 trades/signals 明细。",
                ],
                strategies=arguments.get("strategyTypes"),
            )

        elif name == "run_multi_backtest":
            payload = {
                "codes": arguments["codes"],
                "startDate": arguments["startDate"],
                "endDate": arguments["endDate"],
                "strategyTypes": arguments.get("strategyTypes", ["MA_CROSS"]),
                "combinationMode": arguments.get("combinationMode", "OR"),
                "positionRatio": arguments.get("positionRatio", 1.0),
                "stopLoss": arguments.get("stopLoss", -5),
                "takeProfit": arguments.get("takeProfit", 10),
                "initialCapital": arguments.get("initialCapital", 1000000),
                "enableMarketFilter": arguments.get("enableMarketFilter", False),
                "marketIndexCode": arguments.get("marketIndexCode", "sh000300"),
            }
            data = client.call("POST", "/multi-backtest/run", json=payload, timeout=180)
            if arguments.get("compact", True):
                data = _compact_multi_result(data)
            meta = _meta(
                arguments["endDate"], "backtest", False,
                "每只股票独立回测后汇总；不会合成共享资金的组合净值。",
                ["compact=true 会省略 trades/signals 和净值曲线明细。"],
                strategies=arguments.get("strategyTypes"),
            )

        elif name == "auto_tune":
            payload = {
                "codes": arguments["codes"],
                "startDate": arguments["startDate"],
                "endDate": arguments["endDate"],
                "strategyType": arguments["strategyType"],
                "positionRatio": arguments.get("positionRatio", 1.0),
                "minStopLoss": arguments["minStopLoss"],
                "maxStopLoss": arguments["maxStopLoss"],
                "stepStopLoss": arguments["stepStopLoss"],
                "minTakeProfit": arguments["minTakeProfit"],
                "maxTakeProfit": arguments["maxTakeProfit"],
                "stepTakeProfit": arguments["stepTakeProfit"],
                "optimizeTarget": arguments.get("optimizeTarget", "RETURN"),
            }
            data = client.call("POST", "/auto-tune/run", json=payload, timeout=300)
            meta = _meta(
                arguments["endDate"], "backtest", False,
                "平台参数寻优使用与回测相同的复权、费用和涨跌停口径。",
                ["参数寻优是历史样本内优化，不代表未来收益。"],
            )

        elif name == "get_factor_ranking":
            params = {"topN": arguments.get("topN", 20)}
            data = client.call("GET", "/factor/ranking", params=params)
            meta = _market_meta(client)

        elif name == "get_fin_history":
            code = arguments["code"]
            params = {"n": arguments.get("n", 8)}
            data = client.call("GET", f"/fin/history/{code}", params=params)
            meta = _financial_meta(data)

        elif name == "generate_strategy_code":
            payload = {
                "prompt": arguments["prompt"],
                "language": arguments.get("language", "python"),
            }
            data = client.call("POST", "/ai/generate-code", json=payload, timeout=120)
            meta = _meta(
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "ai", None,
                "由后端 AI 生成，仅作为代码草稿，运行前必须人工审查。",
            )

        elif name == "analyze_stock":
            code = arguments["code"]
            data = await analyze_stock(client, code)
            as_of = None
            if isinstance(data, dict) and isinstance(data.get("realtime"), dict):
                as_of = data["realtime"].get("updateTime")
            meta = _meta(
                as_of, "composite", _is_stale(as_of),
                "组合行情、近 1 年 K 线、最新财务、因子排名和 MA5/MA20 信号。",
                [
                    "财务数值为平台指标口径，revenue 字段需与正式财报核对。",
                    "K 线为未复权历史行情；回测另用前复权。",
                ],
            )

        # ============================================================
        # 新增 MCP 聚合/覆盖工具
        # ============================================================

        elif name == "get_data_freshness":
            market = _safe_call(client, "GET", "/market/freshness")
            sector = _safe_call(client, "GET", "/sector/freshness")
            checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            data = {
                "market": market,
                "sector": sector,
                "checkedAt": checked_at,
            }
            meta = _meta(
                None, "freshness", False,
                "直接读取 /market/freshness 与 /sector/freshness；不缓存。",
                checkedAt=checked_at,
            )

        elif name == "get_market_sentiment":
            data = await market_sentiment(client)
            meta = _market_meta(client)
            meta["notes"] = (meta.get("notes") or []) + [
                "本结果只使用 realtime 市场数据；行业数据可能过期，不在此工具中混入。",
            ]

        elif name == "get_stock_valuation":
            code = arguments["code"]
            data = client.call("GET", f"/stock/basic/{code}")
            as_of = data.get("date") if isinstance(data, dict) else None
            meta = _meta(
                as_of, "daily_basic", _is_stale(as_of),
                "PE、PB、PS、总市值和流通市值的估值口径由平台 daily_basic 计算。",
            )

        elif name == "get_stock_rankings":
            ranking_type = arguments.get("type", "gainers")
            paths = {
                "gainers": "/stock/ranking",
                "losers": "/stock/losers",
                "turnover": "/stock/turnover-ranking",
            }
            if ranking_type not in paths:
                raise ValueError("type 必须是 gainers、losers 或 turnover")
            data = client.call("GET", paths[ranking_type])
            meta = _market_meta(client)

        elif name == "get_sector_amount_ranking":
            data = client.call("GET", "/sector/amount-ranking")
            meta = _sector_meta(client)

        elif name == "get_top_roe":
            data = client.call("GET", "/fin/top/roe")
            meta = _financial_meta(data)

        elif name == "backtest_matrix":
            data = await backtest_matrix(client, arguments)
            meta = _meta(
                arguments["endDate"], "backtest", False,
                "逐策略调用现有 multi-backtest 接口，再在 MCP 层汇总为股票 × 策略矩阵。",
                [
                    "每只股票独立计算，不是共享资金的组合回测。",
                    "每个单元格是单策略结果，不包含 trades/signals 明细。",
                ],
            )

        else:
            return _json_result({
                "success": False,
                "error": {"type": "unknown_tool", "message": f"未知工具: {name}"},
            })

        data = _attach_meta(data, meta)
        return _json_result(data)

    except Exception as e:
        return _json_result({
            "success": False,
            "error": {
                "type": "tool_error",
                "message": f"调用失败: {e}",
            },
        })


def _json_result(data) -> List[types.TextContent]:
    return [
        types.TextContent(
            type="text",
            text=json.dumps(data, ensure_ascii=False, indent=2),
        )
    ]


# ============================================================
# 🆕 组合工具实现
# ============================================================

async def market_sentiment(client: QuantDataClient) -> Dict[str, Any]:
    """Use only the current realtime market endpoints to summarize sentiment."""
    paths = [
        "/market/stats",
        "/market/histogram",
        "/market/concentration",
        "/market/volume-spike",
        "/market/amplitude-extreme",
    ]
    results = await asyncio.gather(
        *(asyncio.to_thread(_safe_call, client, "GET", path) for path in paths)
    )
    stats, histogram, concentration, volume_spike, amplitude_extreme = results

    ratios = {}
    if isinstance(stats, dict) and not stats.get("error"):
        total = stats.get("total") or 0
        up = stats.get("up") or 0
        down = stats.get("down") or 0
        flat = stats.get("flat") or 0
        limit_up = stats.get("limit_up") or 0
        limit_down = stats.get("limit_down") or 0
        ratios = {
            "upRatioPct": round(up / total * 100, 2) if total else None,
            "downRatioPct": round(down / total * 100, 2) if total else None,
            "flatRatioPct": round(flat / total * 100, 2) if total else None,
            "advanceDeclineRatio": round(up / down, 2) if down else None,
            "limitUpDownRatio": round(limit_up / limit_down, 2) if limit_down else None,
        }

    return {
        "breadth": stats,
        "ratios": ratios,
        "histogram": histogram,
        "concentration": concentration,
        "volumeSpike": volume_spike[:10] if isinstance(volume_spike, list) else volume_spike,
        "amplitudeExtreme": amplitude_extreme[:10] if isinstance(amplitude_extreme, list) else amplitude_extreme,
    }


BACKTEST_METRIC_KEYS = (
    "strategyReturn",
    "holdReturn",
    "cagr",
    "maxDrawdown",
    "tradeCount",
    "winRate",
    "sharpe",
    "sortino",
    "calmar",
    "profitLossRatio",
    "annualVolatility",
    "downsideVolatility",
)


async def backtest_matrix(client: QuantDataClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    codes = list(arguments.get("codes") or [])
    if not codes:
        raise ValueError("codes 不能为空")
    strategies = list(arguments.get("strategies") or [
        "MA_CROSS", "MACD", "RSI", "BOLLINGER", "KDJ", "VOLUME_BREAKOUT"
    ])
    start_date = arguments["startDate"]
    end_date = arguments["endDate"]
    stop_loss = arguments.get("stopLoss", -5)
    take_profit = arguments.get("takeProfit", 10)
    position_ratio = arguments.get("positionRatio", 1.0)
    initial_capital = arguments.get("initialCapital", 1000000)
    market_filter = arguments.get("enableMarketFilter", False)
    market_index = arguments.get("marketIndexCode", "sh000300")

    async def run_one(strategy: str):
        payload = {
            "codes": codes,
            "startDate": start_date,
            "endDate": end_date,
            "strategyTypes": [strategy],
            "combinationMode": "OR",
            "positionRatio": position_ratio,
            "stopLoss": stop_loss,
            "takeProfit": take_profit,
            "initialCapital": initial_capital,
            "enableMarketFilter": market_filter,
            "marketIndexCode": market_index,
        }
        return await asyncio.to_thread(
            client.call, "POST", "/multi-backtest/run",
            json=payload, timeout=300,
        )

    responses = await asyncio.gather(
        *(run_one(strategy) for strategy in strategies),
        return_exceptions=True,
    )

    records = {
        code: {"code": code, "name": None, "strategies": {}}
        for code in codes
    }
    errors = {}
    for strategy, response in zip(strategies, responses):
        if isinstance(response, Exception):
            errors[strategy] = str(response)
            continue
        if not isinstance(response, dict) or not isinstance(response.get("results"), list):
            errors[strategy] = "后端返回结构中没有 results"
            continue
        for row in response["results"]:
            if not isinstance(row, dict) or not row.get("code"):
                continue
            code = row["code"]
            record = records.setdefault(
                code, {"code": code, "name": None, "strategies": {}}
            )
            if row.get("name"):
                record["name"] = row["name"]
            record["strategies"][strategy] = {
                key: row.get(key) for key in BACKTEST_METRIC_KEYS
            }

    strategy_averages = {}
    for strategy in strategies:
        values = [
            record["strategies"][strategy]["strategyReturn"]
            for record in records.values()
            if strategy in record["strategies"]
            and record["strategies"][strategy].get("strategyReturn") is not None
        ]
        strategy_averages[strategy] = (
            round(sum(values) / len(values), 4) if values else None
        )

    for record in records.values():
        candidates = [
            (strategy, metrics["strategyReturn"])
            for strategy, metrics in record["strategies"].items()
            if metrics.get("strategyReturn") is not None
        ]
        if candidates:
            best_strategy, best_return = max(candidates, key=lambda item: item[1])
            record["bestStrategy"] = best_strategy
            record["bestReturn"] = best_return

    return {
        "startDate": start_date,
        "endDate": end_date,
        "strategies": strategies,
        "stocks": list(records.values()),
        "strategyAverages": strategy_averages,
        "errors": errors,
    }


async def analyze_stock(client: QuantDataClient, code: str) -> Dict[str, Any]:
    """
    组合调用多个接口，返回完整分析。

    并行调用：
      - 实时行情
      - K 线（近 1 年）
      - 最新财务
      - 多因子排名
    """
    loop = asyncio.get_event_loop()

    def safe_call(method, path, **kwargs):
        try:
            return client.call(method, path, **kwargs)
        except Exception as e:
            return {"error": str(e)}

    # 4 个接口并行调
    realtime, kline, fin, factor = await asyncio.gather(
        loop.run_in_executor(None, lambda: safe_call("GET", f"/stock/realtime/{code}")),
        loop.run_in_executor(None, lambda: safe_call("GET", f"/stock/detail/{code}")),
        loop.run_in_executor(None, lambda: safe_call("GET", f"/fin/latest/{code}")),
        loop.run_in_executor(None, lambda: safe_call("GET", "/factor/ranking", params={"topN": 500})),
    )

    # 从因子排名里找这只股票
    factor_rank = None
    if isinstance(factor, list):
        for item in factor:
            if item.get("code") == code:
                factor_rank = item
                break

    # 简单技术信号
    signal = calc_simple_signal(kline) if isinstance(kline, list) else None

    return {
        "code": code,
        "realtime": realtime,
        "kline_summary": {
            "count": len(kline) if isinstance(kline, list) else 0,
            "latest": kline[-1] if isinstance(kline, list) and kline else None,
        },
        "financial": fin,
        "factor_rank": factor_rank,
        "technical_signal": signal,
    }


def calc_simple_signal(kline: list) -> Dict[str, Any]:
    """简单技术信号：MA5 vs MA20"""
    if not kline or len(kline) < 20:
        return None

    closes = [b["close"] for b in kline if b.get("close")]
    if len(closes) < 20:
        return None

    ma5 = sum(closes[-5:]) / 5
    ma20 = sum(closes[-20:]) / 20
    trend = "多头" if ma5 > ma20 else "空头"

    return {
        "ma5": round(ma5, 2),
        "ma20": round(ma20, 2),
        "trend": trend,
        "last_close": closes[-1],
    }


# ============================================================
# 启动
# ============================================================

async def run():
    """启动 MCP Server"""
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options(),
        )


def main():
    """入口"""
    asyncio.run(run())


if __name__ == "__main__":
    main()
