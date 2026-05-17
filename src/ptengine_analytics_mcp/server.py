"""Ptengine Analytics MCP server — 一个 MCP 包揽两边的设计。

工具分组（9 个，一个 server 全部注册）：
  pte_*    — Ptengine 行为数据（基于 /schema-query/process 和 /graphql）
  bi_*     — Metabase BI 数据（4 个表：Account MRR / Project MRR / Order Detail / Project Report）
  report_* — 高层抽象，组合两边（画像分布 / 持续沉默项目）

设计原则：
  - 单工具最多返回 100 行 JSON；大数据落本地 CSV，返回路径 + 预览
  - 强制 sid↔area 校验（避免误把 EN 数据当 JP 跑）
  - 不暴露自由 SQL；BI 用 filter spec
  - 复用 classify.py / blocklist.py 已封装好的规则
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import re
import tempfile
import calendar
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # pragma: no cover — 仅在本地调试 stub
    class FastMCP:
        def __init__(self, name): self.name = name
        def tool(self):
            def wrap(fn): return fn
            return wrap
        def run(self): print("FastMCP not installed; install with `pip install mcp`.")

from .pte_client import PteClient
from .sid_area import validate_sid_area
from .classify import (
    classify_account_month, infer_plan, risk_level,
    PORTRAITS, PAID_PLANS, PLAN_RANK,
)
from .blocklist import is_blocked
from .query_builders import (
    build_portrait_metrics_query,
    build_cohort_top_events_query,
)
from .bi import (
    MetabaseClient, MetabaseError,
    FilterError, translate_filters,
    DATABASE_ID, REGISTERED_TABLES,
)
from .report_helper import (
    export_project_report, load_project_report, enrich_with_bi,
    behavior_rows_to_df, classify_row_portrait,
    PORTRAIT_METRIC_COLS, PROJECT_REPORT_TABLE_ID,
)


mcp = FastMCP("ptengine-analytics")

# 延迟初始化（懒加载），避免缺一个 key 就整个 server 起不来
_pte: PteClient | None = None
_bi: MetabaseClient | None = None


def _get_pte() -> PteClient:
    global _pte
    if _pte is None:
        _pte = PteClient()
    return _pte


def _get_bi() -> MetabaseClient:
    global _bi
    if _bi is None:
        _bi = MetabaseClient()
    return _bi


def _month_range(month: str) -> tuple[str, str]:
    """'2026-04' -> ('2026-04-01', '2026-04-30')"""
    y, m = map(int, month.split("-"))
    last_day = calendar.monthrange(y, m)[1]
    return f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{last_day:02d}"


def _months_lookback(ref_month: str, lookback: int) -> list[str]:
    """'2026-04' + lookback=3 -> ['2026-02', '2026-03', '2026-04']"""
    y, m = map(int, ref_month.split("-"))
    out = []
    for i in range(lookback - 1, -1, -1):
        mm = m - i
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        out.append(f"{yy:04d}-{mm:02d}")
    return out


def _outdir() -> Path:
    d = Path(os.getenv("PTE_ANALYTICS_OUTPUT_DIR",
                       str(Path.home() / "Downloads" / "ptengine_analytics"))).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _csv_dump_rows(rows: list, headers: list[str], prefix: str) -> str:
    """大数据落本地 CSV，返回路径。"""
    out_path = _outdir() / f"{prefix}_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(r)
    return str(out_path)


def _csv_dump_df(df: pd.DataFrame, prefix: str) -> str:
    out_path = _outdir() / f"{prefix}_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    df.to_csv(out_path, index=False)
    return str(out_path)


def _sanitize(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_").lower() or "table"


# =============================================================
# 底层 · Ptengine 行为
# =============================================================

@mcp.tool()
def pte_get_events_list(sid: str) -> dict:
    """List all custom events + user properties registered on a Ptengine sid.

    First thing to call when working with a new sid — confirms data scope.

    Args:
        sid: Ptengine console sid (e.g. '566d12f9' for JP console).

    Returns dict with: sid, event_count, events[], user_property_count, user_properties[].
    """
    try:
        result = _get_pte().list_events(sid)
    except Exception as e:
        return {"error": f"PTE list_events failed: {e}",
                "hint": "Check PTE_AUTH_TOKEN env var."}
    # 大列表时落 CSV 方便查看；返回里只塞前 20 个
    if result["event_count"] > 30 or result["user_property_count"] > 30:
        ev_csv = _csv_dump_rows(
            [[e["key"], len(e["event_properties"])] for e in result["events"]],
            ["event_key", "property_count"],
            f"pte_events_{sid}",
        )
        up_csv = _csv_dump_rows(
            [[p["key"], p["type"], p.get("source")] for p in result["user_properties"]],
            ["key", "type", "source"],
            f"pte_user_properties_{sid}",
        )
        return {
            "sid": sid,
            "event_count": result["event_count"],
            "events_preview": result["events"][:20],
            "events_csv_path": ev_csv,
            "user_property_count": result["user_property_count"],
            "user_properties_preview": result["user_properties"][:20],
            "user_properties_csv_path": up_csv,
        }
    return result


@mcp.tool()
def pte_query_event(sid: str, query_body: dict) -> dict:
    """Generic Ptengine event query (routes through /schema-query/process).

    Use when you need a custom slice not covered by report_* tools. Provide a query body
    following the data-query schema (see ../data-query/SKILL.md). The tool will inject
    profileId=sid if missing. Large results (>100 rows) are dumped to a CSV.

    Args:
        sid: Ptengine console sid.
        query_body: data-query body dict — typically contains analysisModel,
            timeRange, metrics, dimensions, filters, limit, sort.
    """
    try:
        body = dict(query_body)
        body.setdefault("profileId", sid)
        resp = _get_pte().query(body, route="process")
    except Exception as e:
        return {"error": f"PTE query failed: {e}"}

    data = resp.get("data") or {}
    rows = data.get("rows") or []
    headers = [h.get("name") for h in (data.get("columnHeaders") or [])]
    if len(rows) > 100:
        csv_path = _csv_dump_rows(rows, headers, "pte_query")
        return {
            "status": resp.get("status"),
            "row_count": len(rows),
            "columns": headers,
            "preview": rows[:3],
            "csv_path": csv_path,
            "metadata": resp.get("metadata", {}),
        }
    return {
        "status": resp.get("status"),
        "row_count": len(rows),
        "columns": headers,
        "rows": rows,
        "metadata": resp.get("metadata", {}),
    }


@mcp.tool()
def pte_query_event_by_cohort(sid: str, start_date: str, end_date: str,
                               cohort_emails: list[str], top_n: int = 15,
                               apply_blocklist: bool = True) -> dict:
    """Top events ranking within a cohort (account_email list), with optional blocklist filter.

    Args:
        sid: Ptengine console sid.
        start_date / end_date: 'YYYY-MM-DD'.
        cohort_emails: account_email list (usually obtained via prior portrait classification).
        top_n: how many top events to return after blocklist filtering.
        apply_blocklist: filter out demo md §17 exposure/system/marketing events (default True).
    """
    try:
        body = build_cohort_top_events_query(sid, start_date, end_date, cohort_emails, limit=100)
        resp = _get_pte().query(body, route="process")
    except Exception as e:
        return {"error": f"PTE cohort query failed: {e}"}

    rows = (resp.get("data") or {}).get("rows") or []
    cohort_size = len(cohort_emails)

    if apply_blocklist:
        rows = [r for r in rows if not is_blocked(r[0])]
    rows = rows[:top_n]

    return {
        "cohort_size": cohort_size,
        "start_date": start_date, "end_date": end_date,
        "blocklist_applied": apply_blocklist,
        "top_events": [
            {
                "name": r[0],
                "total_event": int(r[1]) if r[1] is not None else 0,
                "unique_user": int(r[2]) if r[2] is not None else 0,
                "user_rate": round((int(r[2]) if r[2] is not None else 0) / max(cohort_size, 1), 3),
            }
            for r in rows
        ],
    }


# =============================================================
# 底层 · Metabase BI（沿用 metabase-mcp 的 4 个 @tool，前缀改 bi_）
# =============================================================

def _build_bi_filter(table_id: int, filters: list[dict] | None) -> list | None:
    if not filters:
        return None
    name_map, display_map = _get_bi().get_field_maps(table_id)
    return translate_filters(filters, name_map, display_map)


def _filter_suffix(filters: list[dict] | None) -> str:
    if not filters:
        return ""
    bits = []
    for f in filters[:2]:
        col = str(f.get("column", "?")).replace("/", "_")
        op = str(f.get("op", "?")).replace("/", "_")
        bits.append(f"{col}{op}")
    raw = "_".join(bits)
    return "_" + re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_")[:40]


@mcp.tool()
def bi_list_tables() -> list[dict]:
    """List Metabase tables registered in this MCP server.

    Returns id, friendly name, and Chinese description for each. Call FIRST to discover
    what tables are available.
    """
    return [
        {"id": tid, "name": info["name"], "description": info["description"]}
        for tid, info in REGISTERED_TABLES.items()
    ]


@mcp.tool()
def bi_get_table_metadata(table_id: int) -> dict:
    """Return column metadata (name, display_name, type, description) for a BI table.

    Use BEFORE bi_export_table / bi_preview_table to learn exact snake_case column names for filters.
    """
    if table_id not in REGISTERED_TABLES:
        return {
            "error": f"table_id {table_id} not registered.",
            "registered_ids": list(REGISTERED_TABLES.keys()),
            "hint": "Call bi_list_tables to see available tables.",
        }
    try:
        meta = _get_bi().get_table_metadata(table_id)
    except MetabaseError as e:
        return {"error": str(e)}
    info = REGISTERED_TABLES[table_id]
    meta["friendly_name"] = info["name"]
    meta["friendly_description"] = info["description"]
    return meta


@mcp.tool()
def bi_preview_table(table_id: int, rows: int = 10,
                      filters: list[dict] | None = None) -> dict:
    """Return the first N rows of a BI table (optionally filtered) as JSON.

    Args:
        table_id: BI table id.
        rows: 1-100 (default 10).
        filters: list of filter specs. Each spec:
            {"column": <snake_case>, "op": "=|!=|>|>=|<|<=|in|between|contains|...", "value": ...}
            See demo md §1.2 examples or the metabase-mcp filter docs.
    """
    if table_id not in REGISTERED_TABLES:
        return {"error": f"table_id {table_id} not registered.",
                "registered_ids": list(REGISTERED_TABLES.keys())}
    rows = min(max(1, rows), 100)
    try:
        filter_clause = _build_bi_filter(table_id, filters)
    except (FilterError, MetabaseError) as e:
        return {"error": f"filter error: {e}"}
    try:
        result = _get_bi().preview_table(DATABASE_ID, table_id, rows, filter_clause=filter_clause)
    except MetabaseError as e:
        return {"error": str(e)}
    return {
        "table_id": table_id,
        "friendly_name": REGISTERED_TABLES[table_id]["name"],
        "columns": result["columns"],
        "rows": result["rows"],
        "row_count": len(result["rows"]),
        "filters_applied": filters or [],
    }


@mcp.tool()
def bi_export_table(table_id: int, output_dir: str | None = None,
                     filename: str | None = None,
                     filters: list[dict] | None = None) -> dict:
    """Export a BI table (optionally filtered) to a local CSV.

    Returns file_path + preview only — does NOT load the data into the conversation.
    After this call, use Bash/Python to read the CSV for further analysis.

    Args:
        table_id: BI table id (use bi_list_tables to discover).
        output_dir: default ~/Downloads/ptengine_analytics.
        filename: optional override; default <table>_<date>_<filter-suffix>.csv.
        filters: same filter spec as bi_preview_table.
    """
    if table_id not in REGISTERED_TABLES:
        return {"error": f"table_id {table_id} not registered."}
    info = REGISTERED_TABLES[table_id]
    try:
        filter_clause = _build_bi_filter(table_id, filters)
    except (FilterError, MetabaseError) as e:
        return {"error": f"filter error: {e}"}

    if not filename:
        filename = f"{_sanitize(info['name'])}_{dt.date.today().isoformat()}{_filter_suffix(filters)}.csv"
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else _outdir()
    out_path = out_dir / filename

    try:
        size = _get_bi().export_table_csv(
            DATABASE_ID, table_id, out_path, filter_clause=filter_clause
        )
    except MetabaseError as e:
        return {"error": str(e)}

    # 预览
    row_count = 0
    columns: list[str] = []
    preview_lines: list[str] = []
    with out_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is not None:
            columns = header
            preview_lines.append(",".join(header))
        for i, row in enumerate(reader):
            row_count += 1
            if i < 3:
                preview_lines.append(",".join(row))

    return {
        "file_path": str(out_path),
        "file_size_bytes": size,
        "row_count": row_count,
        "columns": columns,
        "preview": "\n".join(preview_lines),
        "table_id": table_id,
        "friendly_name": info["name"],
        "filters_applied": filters or [],
        "next_step_hint": "Use Bash/Python (pandas) to read CSV; do NOT load full file into chat.",
    }


# =============================================================
# 高层 · 报告级抽象
# =============================================================

@mcp.tool()
def report_get_portrait_distribution(sid: str, area: str, month: str) -> dict:
    """4+1 portrait distribution for one month, with BI join (plan / role).

    Args:
        sid: console sid (e.g. '566d12f9' for JP).
        area: 'JP' / 'EN' / 'CN' — must match sid.
        month: 'YYYY-MM'.

    Returns: {total_accounts, distribution, by_plan, by_role, _detail_csv_path, _caveats}
    Pipeline follows april_report/join_v2.py: behavior query → BI Project Report join by
    project_id → area filter → groupby account_email (主项目=behavior_total 最大的 project) →
    portrait classification.
    """
    try:
        validate_sid_area(sid, area)
    except ValueError as e:
        return {"error": str(e)}

    start, end = _month_range(month)

    # 1. 拉行为
    try:
        body = build_portrait_metrics_query(
            sid, start, end, dimensions=["pt:account_email", "pt:project_id"]
        )
        resp = _get_pte().query(body)
    except Exception as e:
        return {"error": f"PTE behavior query failed: {e}"}
    rows = (resp.get("data") or {}).get("rows") or []
    if not rows:
        return {"error": "behavior query returned no rows",
                "month": month, "area": area, "sid": sid}

    df_b = behavior_rows_to_df(rows, ["pt:account_email", "pt:project_id"])

    # 2. BI
    try:
        csv_path = export_project_report(_get_bi(), area=area)
        df_bi = load_project_report(csv_path)
    except Exception as e:
        return {"error": f"BI export/load failed: {e}",
                "hint": "Check METABASE_API_KEY / METABASE_BASE_URL env vars."}

    # 3. join + area filter + plan
    df, caveats = enrich_with_bi(df_b, df_bi, apply_area_filter=area)

    # 4. 行级 portrait（用于 detail csv 落盘）
    df["portrait_row"] = df.apply(classify_row_portrait, axis=1)

    # 5. 聚合到 account（每 account 取 behavior_total 最大的 project 作主项目）
    df_named = df[df["account_email"].notna() & (df["account_email"] != "")].copy()
    df_anon = df[df["account_email"].isna() | (df["account_email"] == "")].copy()

    def agg(g):
        main = g.loc[g["behavior_total"].idxmax()]
        return pd.Series({
            "main_project_id": main["project_id"],
            "project_count": len(g),
            **{c: int(g[c].sum()) for c in PORTRAIT_METRIC_COLS},
            "hm_total": int(g["hm_total"].sum()),
            "master_account_email": main.get("master_account_email"),
            "master_company_name": main.get("master_company_name"),
            "plan": main.get("plan"),
            "industry": main.get("industry"),
            "domain": main.get("domain"),
            "area": main.get("area"),
            "pv_ceiling": main.get("pv_ceiling"),
            "healthy_score": main.get("healthy_score"),
        })

    if df_named.empty:
        df_acc = pd.DataFrame(columns=["account_email"])
    else:
        df_acc = (
            df_named.groupby("account_email", as_index=True)
            .apply(agg, include_groups=False)
            .reset_index()
        )
        # 用聚合后的 metric 重判 portrait
        df_acc["portrait"] = df_acc.apply(classify_row_portrait, axis=1)
        # role
        df_acc["account_role"] = df_acc.apply(
            lambda r: "Master" if r["account_email"] == r.get("master_account_email")
            else ("Collaborator" if pd.notna(r.get("master_account_email")) else "(无 BI 匹配)"),
            axis=1,
        )

    # 6. 输出落盘
    csv_out = _csv_dump_df(df_acc, f"portrait_{area}_{month}")

    # 7. 分布
    if df_acc.empty:
        dist = {p: 0 for p in PORTRAITS}
        by_plan = {}
        by_role = {}
    else:
        # 把 '未出现' 折叠回 '沉默'（pipline 里 'classify_row_portrait' 会输出 '未出现'，
        # 但 portrait_distribution 视角下空行为=沉默，跟 join_v2.py 对齐）
        df_acc["portrait_final"] = df_acc["portrait"].replace({"未出现": "沉默"})
        vc = df_acc["portrait_final"].value_counts()
        dist = {p: int(vc.get(p, 0)) for p in PORTRAITS}

        ct = pd.crosstab(df_acc["portrait_final"], df_acc["plan"].fillna("(BI 无匹配)"))
        by_plan = {plan: {p: int(ct.at[p, plan]) for p in PORTRAITS if p in ct.index}
                   for plan in ct.columns}

        by_role = df_acc["account_role"].value_counts().to_dict()
        by_role = {k: int(v) for k, v in by_role.items()}

    caveats["anonymous_rows"] = int(len(df_anon))
    caveats_list = [f"{k}: {v}" for k, v in caveats.items()]

    return {
        "month": month,
        "area": area,
        "sid": sid,
        "total_accounts": int(len(df_acc)),
        "distribution": dist,
        "by_plan": by_plan,
        "by_role": by_role,
        "_detail_csv_path": csv_out,
        "_caveats": caveats_list,
    }


@mcp.tool()
def report_get_chronic_silent_projects(
    sid: str, area: str, ref_month: str,
    lookback_months: int = 3,
    plan_filter: str = "paid",
    top_n: int = 20,
) -> dict:
    """List chronically silent paid projects (demo md §19 rule).

    For each project_id, classifies its portrait across N consecutive months, then flags
    those that have been silent for ≥2 consecutive months and belong to a paid plan.

    Args:
        sid: console sid.
        area: 'JP' / 'EN' / 'CN' (must match sid).
        ref_month: reference month 'YYYY-MM' (typically last completed month).
        lookback_months: how many months to inspect including ref_month (default 3).
        plan_filter: 'paid' (default — Bundle Enterprise/Bundle/Pti-only/Ptx-only),
            'enterprise' (only Bundle Enterprise/Bundle), or 'all'.
        top_n: how many records to return inline (rest in CSV).

    Returns: {ref_month, lookback, area, total_chronic, by_plan, top_n_preview[], _detail_csv_path}
    """
    try:
        validate_sid_area(sid, area)
    except ValueError as e:
        return {"error": str(e)}

    months = _months_lookback(ref_month, lookback_months)

    # 1. 逐月拉 project 级 metrics
    project_metric_per_month: dict[str, dict[str, list[int]]] = {}  # month -> pid -> 6 metrics
    for month in months:
        start, end = _month_range(month)
        try:
            body = build_portrait_metrics_query(
                sid, start, end, dimensions=["pt:project_id"], limit=10000
            )
            resp = _get_pte().query(body)
        except Exception as e:
            return {"error": f"PTE behavior query failed for {month}: {e}"}
        rows = (resp.get("data") or {}).get("rows") or []
        for r in rows:
            pid = r[0]
            metrics = [int(x or 0) for x in r[1:7]]
            project_metric_per_month.setdefault(month, {})[pid] = metrics

    all_pids = sorted({pid for pidmap in project_metric_per_month.values() for pid in pidmap})
    if not all_pids:
        return {"error": "no projects with behavior found across the lookback window",
                "ref_month": ref_month, "lookback": lookback_months}

    # 2. 拼装 per-project 序列（每月 portrait + total）
    records = []
    for pid in all_pids:
        rec = {"project_id": pid}
        seq = []
        totals = []
        for month in months:
            metrics = project_metric_per_month.get(month, {}).get(pid)
            if metrics is None:
                portrait = "未出现"
                total = 0
            else:
                r = dict(zip(PORTRAIT_METRIC_COLS, metrics))
                r["hm_total"] = r["home_hm_view"] + r["hp_pagescenelist_view"]
                portrait = classify_row_portrait(r)
                total = sum(metrics)
            rec[f"{month}_portrait"] = portrait
            rec[f"{month}_total"] = total
            seq.append(portrait)
            totals.append(total)
        rec["portrait_sequence"] = " → ".join(seq)
        rec["risk_level"] = risk_level(seq)
        rec["monthly_totals"] = totals
        records.append(rec)

    df = pd.DataFrame(records)

    # 3. BI join
    try:
        csv_path = export_project_report(_get_bi(), area=area)
        df_bi = load_project_report(csv_path)
    except Exception as e:
        return {"error": f"BI export/load failed: {e}",
                "hint": "Check METABASE_API_KEY / METABASE_BASE_URL env vars."}

    # 4. enrich
    df, caveats = enrich_with_bi(df, df_bi, apply_area_filter=area)

    # 5. is_paid + plan_filter
    if plan_filter == "enterprise":
        target_plans = {"Bundle Enterprise", "Bundle"}
    elif plan_filter == "all":
        target_plans = None  # 不过滤
    else:  # paid (default)
        target_plans = PAID_PLANS

    df["is_target"] = True if target_plans is None else df["plan"].isin(target_plans)

    chronic_mask = df["risk_level"].fillna("").str.contains("持续沉默")
    chronic = df[chronic_mask & df["is_target"]].copy()

    # 6. 排序
    chronic["plan_rank"] = chronic["plan"].map(PLAN_RANK).fillna(99)
    chronic["pv_ceiling_safe"] = pd.to_numeric(chronic["pv_ceiling"], errors="coerce").fillna(0)
    chronic = chronic.sort_values(["plan_rank", "pv_ceiling_safe"], ascending=[True, False])

    # 7. 落盘
    csv_out = _csv_dump_df(chronic, f"chronic_silent_{area}_{ref_month}_lb{lookback_months}")

    # 8. 分布 + top_n
    by_plan = chronic["plan"].value_counts().to_dict()
    by_plan = {k: int(v) for k, v in by_plan.items()}

    preview_cols = [
        "project_id", "master_account_email", "master_company_name",
        "plan", "pv_ceiling", "healthy_score",
        "portrait_sequence", "risk_level", "monthly_totals",
    ]
    preview_cols = [c for c in preview_cols if c in chronic.columns]
    top = chronic[preview_cols].head(top_n).fillna("").to_dict("records")
    # 强转 numpy 类型，避免 mcp 序列化报错
    for rec in top:
        for k, v in list(rec.items()):
            if isinstance(v, (pd.Timestamp,)):
                rec[k] = str(v)
            elif hasattr(v, "item"):
                rec[k] = v.item()

    caveats_list = [f"{k}: {v}" for k, v in caveats.items()]
    caveats_list.append(f"months_inspected: {months}")
    caveats_list.append(f"plan_filter: {plan_filter}")

    return {
        "ref_month": ref_month,
        "lookback": lookback_months,
        "area": area,
        "sid": sid,
        "total_chronic": int(len(chronic)),
        "by_plan": by_plan,
        "top_n_preview": top,
        "_detail_csv_path": csv_out,
        "_caveats": caveats_list,
    }


# =============================================================
# 入口
# =============================================================

def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
