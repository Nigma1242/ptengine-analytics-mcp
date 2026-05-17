# Ptengine Analytics MCP

> **一个 MCP 包揽两边**：既能查 Ptengine 用户行为（事件流），也能查 Metabase BI（财务 / 项目快照）。
> 任何人配好两个 API key，就能通过 Claude / Cursor 一行调用拿到画像分布、流失风险、客户清单。
>
> 业务规则（画像判定阈值、风险等级、套餐分类、事件黑名单）已经全部内化到代码：
> 见 [`classify.py`](src/ptengine_analytics_mcp/classify.py)、[`blocklist.py`](src/ptengine_analytics_mcp/blocklist.py)。

## 工具清单（Phase 1 · 全部 ✅）

| 类别 | 工具 | 用途 |
|---|---|---|
| Ptengine | `pte_get_events_list(sid)` | 列出 sid 的全部 events + user properties |
| Ptengine | `pte_query_event(sid, query_body)` | 通用事件查询 |
| Ptengine | `pte_query_event_by_cohort(sid, ..., cohort_emails)` | cohort 内 top events（带黑名单过滤）|
| BI | `bi_list_tables()` | 列 4 个注册的 BI 表 |
| BI | `bi_get_table_metadata(table_id)` | 表的列定义 |
| BI | `bi_preview_table(table_id, rows, filters)` | 预览前 N 行 |
| BI | `bi_export_table(table_id, filters)` | 导出 CSV 到本地 |
| Report | `report_get_portrait_distribution(sid, area, month)` | 4+1 画像分布（行为×BI）|
| Report | `report_get_chronic_silent_projects(sid, area, ref_month, lookback)` | 持续沉默付费项目清单 |

> Phase 2 / 3（cohort_top_events / aha_status / upsell_candidates / monthly_html）留待下一轮。

---

## 装机 3 步

```bash
cd ptengine-analytics-mcp
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# 编辑 .env，把 PTE_AUTH_TOKEN 和 METABASE_API_KEY 填上
```

---

## 验证（必须跑通才接进 Claude Code）

### Step 1 · 跑 smoke test

```bash
python scripts/smoke_test.py
```

预期 4 个 PASS（对照 4 月报告基准）：

| Step | 检查 | 基准（Ptmind JP · 2026-04）|
|---|---|---|
| 1 | PTE_AUTH_TOKEN 通；`list_events` 拿到 events + properties | ~63 events / ~151 user_properties |
| 2 | METABASE_API_KEY 通；BI Project Report 能 preview | 拿到前 3 行 |
| 3 | `report_get_portrait_distribution(2026-04, JP)` | total_accounts ≈ 561；沉默 ≈ 378 |
| 4 | `report_get_chronic_silent_projects(2026-04, JP, lookback=3)` | total_chronic ≈ 209 |

### Step 2 · 接到 Claude Code / Claude Desktop

加到配置文件（`~/.claude.json` 或 Claude Desktop config）：

```json
{
  "mcpServers": {
    "ptengine-analytics": {
      "command": "/绝对路径/ptengine-analytics-mcp/.venv/bin/python",
      "args": ["-m", "ptengine_analytics_mcp.server"],
      "env": {
        "PTE_AUTH_TOKEN": "eyJh...",
        "METABASE_BASE_URL": "https://bi.ptmind.com",
        "METABASE_API_KEY": "mb_..."
      }
    }
  }
}
```

重启 Claude Code，验证两个 prompt：

1. **「用 ptengine-analytics MCP 看 2026-04 JP 的画像分布」**
2. **「列出本周 CSM 该重点联系的 paid 持续沉默客户」**

两个都能拿到结构化结果 → Phase 1 收尾。

---

## 设计要点

### One MCP, two subdomains

```
ptengine_analytics_mcp/
├── server.py              # FastMCP 入口：注册全部 9 个 @tool
├── pte_client.py          # Ptengine data-query + GraphQL（urllib，无新依赖）
├── classify.py            # §1 画像 / §9 套餐 / §19 风险（规则即代码）
├── blocklist.py           # §17 事件黑名单
├── sid_area.py            # sid↔area 强制校验
├── query_builders.py      # 画像 6 metrics / cohort top events 的 query body
├── report_helper.py       # 行为×BI join + area filter + 画像聚合 共用 helper
└── bi/                    # 内嵌的 Metabase 客户端（同源 metabase-mcp）
    ├── client.py
    ├── filters.py
    └── tables.py          # 4 个 BI 表注册：2516 / 2344 / 2380 / 2318
```

### 数据返回原则
- 工具返回 ≤ 100 行 JSON；超过 → 落本地 CSV，返回 `_detail_csv_path`
- 大表（如 BI Project Report ~114K 行）**必须 filter 后再返回**
- 错误明确返回 `{"error": "...", "hint": "..."}`

### 强制 sid↔area 校验
```python
# 控制台 sid 跟 area 是 1:1 绑定（防止误把 EN 数据当 JP）
SID_AREA_MAP = {"566d12f9": "JP"}  # 见 sid_area.py
```

### 进程内缓存
- 同进程同 area + 同日期 → BI Project Report 复用同一份 CSV（避免每次 ~100MB 重复导出）
- 缓存目录：`$TMPDIR/ptengine_analytics_mcp/bi_cache/`

### 输出目录
- 报告级工具落 CSV 默认到 `~/Downloads/ptengine_analytics/`
- 可用环境变量覆盖：`PTE_ANALYTICS_OUTPUT_DIR`

---

## 排错

| 症状 | 排查 |
|---|---|
| `PTE_AUTH_TOKEN not set` | `.env` 没加载，或配置时 env 块漏了 |
| BI `401 Unauthorized` | METABASE_API_KEY 错；用浏览器访问 `${METABASE_BASE_URL}/api/user/current` 测试 |
| `sid=… 对应 area=…，不匹配` | 用错控制台 sid；JP 是 `566d12f9` |
| 画像数字跟基准差 >10% | 检查 PTE 数据是否完整；对照 april_report 中间 csv |
| BI 导出超时 | 加 filter；REGISTERED_TABLES `2318` 全量 ~130MB |

---

## License

MIT — 见 [LICENSE](LICENSE)。

## 贡献 / 反馈

欢迎 Issue 和 PR。新增 BI 表只需要在 [`bi/tables.py`](src/ptengine_analytics_mcp/bi/tables.py)
的 `REGISTERED_TABLES` 加一条；新增 report 工具在 [`server.py`](src/ptengine_analytics_mcp/server.py)
加一个 `@mcp.tool()` 函数。
