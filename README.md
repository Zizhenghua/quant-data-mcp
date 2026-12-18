# Quant Data MCP Server

[![PyPI](https://img.shields.io/pypi/v/zizhenghua-mcp.svg)](https://pypi.org/project/zizhenghua-mcp/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python](https://img.shields.io/pypi/pyversions/zizhenghua-mcp.svg)](https://pypi.org/project/zizhenghua-mcp/)

MCP Server for [Quant Data API](https://zizhenghua.com).

让 Claude Desktop、Cursor、DeepSeek Harness 等 MCP 客户端直接调用 A 股数据、查询财务与估值、跑回测、比较策略矩阵和生成策略代码。

## 1.3.0 更新

- 每个工具的返回增加 `meta.provenance`：包含后端接口、数据源接口和各字段来源；
- `fieldSources` 把每个顶层返回字段映射到后端接口和数据源；
- 财务工具增加 `fieldDefinitions`，明确 `revenue`、`netProfit` 等字段的真实口径；
- `revenue` 标记为 AkShare 的「主营业务利润(元)」，不是营业收入；
- `netProfit` 标记为「扣除非经常性损益后的净利润(元)」，不是报表净利润总额；
- K 线工具也增加 `meta` 和来源信息；
- 所有工具描述同步提示 `meta.provenance`。

## 1.2.0 更新

- 为现有数据工具增加 `meta` 元信息：`dataAsOf`、`source`、`stale`、`methodology`、`notes`；
- 新增 `get_data_freshness`：查询市场与行业数据的新鲜度；
- 新增 `get_market_sentiment`：汇总涨跌家数、涨停跌停、涨跌幅分布、成交额集中度、量比异动和振幅极端；
- 新增 `get_stock_valuation`、`get_stock_rankings`、`get_sector_amount_ranking`、`get_top_roe`；
- 新增 `backtest_matrix`：股票 × 策略矩阵；
- 回测工具新增 `compact` 模式，默认省略 `trades`、`signals` 等大体积明细；
- 修正多策略回测的元信息说明：多策略在单只股票内部按 `AND/OR` 合并，不是各策略分别结果；
- 支持从 DSH 凭证库读取 `QUANT_API_KEY`，不在仓库中保存密钥。

## 功能

- 📈 个股实时行情
- 📊 个股 K 线
- 📉 市场统计与市场情绪
- 🏭 行业涨跌幅与成交额排行
- 🔍 多条件选股
- 💰 财务指标（最新 + 历史）
- 🧮 多因子综合排名
- 🏷️ 个股估值：PE / PE-TTM / PB / PS / 市值
- 🥇 涨幅榜、跌幅榜、换手率榜
- ⚙️ 策略回测（单股 / 多股）
- 🧩 股票 × 策略回测矩阵
- 🔧 参数自动寻优（网格搜索最佳止损/止盈）
- 🤖 AI 生成策略代码（自然语言 → Python / Java）
- 🎯 组合分析（行情 + 财务 + 因子 + 技术信号）
- 🕒 数据时间、来源和过期状态可查

## 安装

```bash
pip install zizhenghua-mcp
```

或从源码安装：

```bash
git clone https://github.com/Zizhenghua/quant-data-mcp.git
cd quant-data-mcp
pip install -e .
```

## 配置

### Claude Desktop

编辑配置文件：

```text
Windows: %APPDATA%\Claude\claude_desktop_config.json
Mac: ~/Library/Application Support/Claude/claude_desktop_config.json
```

示例：

```json
{
  "mcpServers": {
    "quant-data": {
      "command": "python",
      "args": ["-m", "quant_data_mcp.server"],
      "env": {
        "QUANT_API_KEY": "your_api_key_here"
      }
    }
  }
}
```

### Cursor

在 Cursor 设置里添加 MCP Server，或编辑 `~/.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "quant-data": {
      "command": "python",
      "args": ["-m", "quant_data_mcp.server"],
      "env": {
        "QUANT_API_KEY": "your_api_key_here"
      }
    }
  }
}
```

### DeepSeek Harness / 其他 MCP 客户端

把 `python -m quant_data_mcp.server` 配置为 stdio MCP Server 即可。MCP Server 以标准输入输出（stdio）方式工作，不直接监听 HTTP 端口。

## API Key

默认匿名调用（约 10 次/分钟）。要提升限额，在 MCP 配置的 `env` 中设置：

```text
QUANT_API_KEY=your_api_key_here
```

注册并获取 API Key：<https://zizhenghua.com>

注意：

- 不要把真实 API Key 提交到 Git；
- 多个 MCP 客户端共用同一个 Key 时会共享同一份额度；
- 公开 MCP 服务前，应在网关层做鉴权、限流和审计，不要让客户端直接代理真实 Key。

## 返回元信息

工具会尽量在原有字段旁附加 `meta`，不要求客户端使用固定的统一包裹结构：

```json
{
  "code": "600519",
  "latestPrice": 1516.44,
  "meta": {
    "dataAsOf": "2026-12-18 15:30:02",
    "source": "realtime",
    "stale": false,
    "methodology": "个股实时快照",
    "notes": []
  }
}
```

列表工具会在每行附加 `meta`。部分历史数据本身已有日期字段：

- K 线行内有 `date`；
- 财务历史行内有 `endDate`、`updateTime`。

字段含义：

| 字段 | 说明 |
|---|---|
| `dataAsOf` | 数据时间或报告期 |
| `source` | 数据来源或平台接口来源 |
| `stale` | 数据是否早于当前日期，或早于市场最新数据 |
| `methodology` | 计算口径说明 |
| `notes` | 已知数据风险或使用限制 |
| `lagMinutes` | 数据延迟分钟数（部分工具） |
| `updatedAt` | 入库刷新时间（财务工具） |

### 后端接口与数据源追溯

每个工具返回都会增加 `meta.provenance`：

```json
{
  "meta": {
    "provenance": {
      "backends": [
        {
          "method": "GET",
          "path": "/api/stock/realtime/600519",
          "url": "https://zizhenghua.com/api/stock/realtime/600519"
        }
      ],
      "dataSources": [
        {
          "platform": "Tencent",
          "interface": "pqquotation.market_snapshot('tencent')",
          "table": "realtime"
        }
      ],
      "fieldSources": {
        "latestPrice": {
          "backend": "GET /api/stock/realtime/600519",
          "dataSource": "Tencent / pqquotation.market_snapshot('tencent') / realtime"
        }
      }
    }
  }
}
```

`provenance` 字段含义：

| 字段 | 说明 |
|---|---|
| `backends` | 本次返回实际调用的后端 REST 接口 |
| `dataSources` | 后端接口使用的数据源接口、平台或数据库表 |
| `fieldSources` | 每个顶层返回字段对应的后端接口和数据源 |
| `fieldDefinitions` | 财务字段的真实语义、源字段、单位与风险提示 |

组合工具会有多个后端接口：

```text
analyze_stock
  → /api/stock/realtime/{code}
  → /api/stock/detail/{code}
  → /api/fin/latest/{code}
  → /api/factor/ranking
  → MCP 计算 MA5/MA20

get_market_sentiment
  → /api/market/stats
  → /api/market/histogram
  → /api/market/concentration
  → /api/market/volume-spike
  → /api/market/amplitude-extreme
  → /api/market/freshness
```

## 可用工具

| 工具 | 说明 | 类型 |
|---|---|---|
| `get_stock_realtime` | 个股实时行情 | 行情 |
| `get_stock_kline` | 个股日 K 线（平台历史数据） | 行情 |
| `get_market_stats` | 涨跌家数、涨跌停家数 | 市场 |
| `get_sector_performance` | 申万一级行业涨跌幅 | 行业 |
| `filter_stocks` | 多条件选股 | 选股 |
| `get_fin_latest` | 最新财务指标 | 财务 |
| `get_fin_history` | 财务历史（N 期） | 财务 |
| `get_factor_ranking` | 多因子综合排名 | 因子 |
| `get_stock_valuation` | PE、PE-TTM、PB、PS、市值 | 估值 |
| `get_stock_rankings` | 涨幅榜、跌幅榜、换手率榜 | 榜单 |
| `get_sector_amount_ranking` | 行业成交额排行 | 行业 |
| `get_top_roe` | ROE 排行 | 财务 |
| `get_data_freshness` | 市场/行业数据新鲜度 | 运维 |
| `get_market_sentiment` | 市场情绪汇总 | 市场 |
| `run_backtest` | 单股策略回测 | 回测 |
| `run_multi_backtest` | 多股批量回测 | 回测 |
| `backtest_matrix` | 股票 × 策略矩阵 | 回测 |
| `auto_tune` | 参数自动寻优 | 回测 |
| `generate_strategy_code` | AI 生成策略代码 | AI |
| `analyze_stock` | 行情 + 财务 + 因子 + 技术信号 | 组合 |

## 回测说明

`run_backtest` 和 `run_multi_backtest` 支持：

```text
compact
combinationMode
positionRatio
initialCapital
stopLoss
takeProfit
enableMarketFilter
marketIndexCode
```

默认：

```text
compact=true
```

默认返回收益、回撤、胜率、交易次数、夏普等摘要；完整交易明细需要显式传 `compact=false`。

多策略语义：

```text
同一只股票内部的多个策略 → 按 combinationMode（AND/OR）合成一个信号
多只股票 → 每只股票独立回测，最后汇总
```

`backtest_matrix` 不同：

```text
每只股票 × 每个策略 → 分别调用单策略回测 → 汇总成矩阵
```

它仍然不是多股票共享资金的组合净值，只是把现有批量回测结果整理成矩阵。

## 数据使用限制

- `get_sector_performance` 的行业数据可能因采集权限或任务失败而停在旧日期，使用前请检查 `meta.stale`；
- `get_fin_latest` / `get_fin_history` 的 `revenue` 实际是 AkShare 的「主营业务利润(元)」÷10000（万元），不是营业收入；`netProfit` 实际是扣非净利润；具体字段定义见 `meta.provenance.fieldDefinitions`；
- `get_stock_kline` 返回平台历史行情，策略回测内部使用复权逻辑；
- 回测结果依赖数据质量、复权、费用、成交规则和样本期，不能作为未来收益保证；
- 本项目的回测引擎仍需独立审计 T+1、跳空成交、涨跌停、停牌、费用和样本外验证；
- 以上内容不构成投资建议。

## 示例

```text
茅台现在多少钱？
帮我看看 600519 最近 8 期 ROE。
当前市场情绪如何？
今天市场上涨和下跌家数分别是多少？
查一下 600519 的 PE 和 PB。
帮我回测茅台 2024 年布林带策略。
对比 600519 和 000858 在 BOLLINGER、KDJ 下的矩阵结果。
帮我找茅台 KDJ 策略的最佳止损止盈参数。
写一个布林带回测策略的 Python 代码。
```

## 开发

```bash
git clone https://github.com/Zizhenghua/quant-data-mcp.git
cd quant-data-mcp

python -m venv .venv
.venv\Scripts\activate  # Windows
# source .venv/bin/activate  # Mac / Linux

pip install -e ".[dev]"

# 设置 API Key（可选）
$env:QUANT_API_KEY="your_key"   # Windows
# export QUANT_API_KEY="your_key"  # Mac / Linux

python test_tools.py
python -m quant_data_mcp.server
```

## 数据源与审计

MCP 只是接口和编排层；生产数据来自 Quant Data API 及其上游采集链路。代码层可以查看：

- MCP 工具实现和聚合计算；
- 后端接口和数据库表；
- 回测引擎和指标计算；
- 数据新鲜度与字段说明。

上游供应商的字段修正、数据延迟和数据授权属于外部依赖，公开使用时需要做数据校验和合规审查。

## 讨论

有问题？来 [GitHub Discussions](https://github.com/Zizhenghua/quant-data-mcp/discussions) 提问。

## 相关项目

- [quant-data-sdk](https://github.com/Zizhenghua/quant-data-sdk) — Python / JS SDK
- [Quant Data API](https://zizhenghua.com) — 数据接口

## License

[MIT](LICENSE)
