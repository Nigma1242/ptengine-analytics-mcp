"""高层报告共用 helper：BI 导出 + 行为×BI join。

封装了「拉 BI Project Report → filter area → load → 用 project_id 反查行为」这一套
重复出现在 join_v2.py 和 build_project_risk.py 里的逻辑，让 server.py 的 report_* 工具更薄。
"""
from __future__ import annotations

import datetime as dt
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from .bi import MetabaseClient, DATABASE_ID, translate_filters
from .classify import infer_plan, PORTRAITS, classify_account_month


# Project Report (table_id=2318) 我们关心的列子集（同 april_report/join_v2.py）
PROJECT_REPORT_KEEP_COLS = [
    "project_id", "master_account_email", "master_account_id",
    "master_company_name", "order_company_name", "mix_unit_id",
    "industry_jp", "industry_eu", "area", "domain", "project_name",
    "pti_package_type", "ptx_package_type", "pti_package_name", "ptx_package_name",
    "paid_status", "paid_type", "purchase_level", "customer_type",
    "pv_ceiling", "pv_level", "event_ceiling",
    "project_datain_time", "project_create_time",
    "package_start_time", "package_end_time",
    "healthy_score", "breadth_score", "depth_score", "pql_tag",
    "habituation_status", "first_guide_progress",
    "l30_active", "l30_pti_active", "l30_ptx_active",
    "master_l30_active", "collaborator_l30_active",
    "last_active_date", "master_last_active_date",
    "main_website_category",
]

PROJECT_REPORT_TABLE_ID = 2318

# 进程内缓存：key=(area, date) -> Path
_BI_CACHE: dict[tuple[str, str], Path] = {}


def _bi_cache_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "ptengine_analytics_mcp" / "bi_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def export_project_report(bi: MetabaseClient, area: str | None = "JP") -> Path:
    """导出 Project Report (filtered by area)，进程内同 area+今天 复用一份 csv。

    Args:
      bi: MetabaseClient 实例
      area: 'JP' / 'EN' / 'CN'，传 None 时不 filter（全量，谨慎使用）
    Returns:
      本地 csv 路径
    """
    today = dt.date.today().isoformat()
    cache_key = (area or "ALL", today)
    if cache_key in _BI_CACHE and _BI_CACHE[cache_key].exists():
        return _BI_CACHE[cache_key]

    filename = f"project_report_{area or 'ALL'}_{today}.csv"
    out_path = _bi_cache_dir() / filename

    # 构建 filter（用 metabase-mcp 的 filter translate 机制）
    filter_clause = None
    if area:
        name_map, display_map = bi.get_field_maps(PROJECT_REPORT_TABLE_ID)
        filter_clause = translate_filters(
            [{"column": "area", "op": "=", "value": area}], name_map, display_map
        )

    bi.export_table_csv(
        DATABASE_ID, PROJECT_REPORT_TABLE_ID, out_path, filter_clause=filter_clause
    )
    _BI_CACHE[cache_key] = out_path
    return out_path


def load_project_report(csv_path: Path) -> pd.DataFrame:
    """读 Project Report csv，统一小写列名，只保留关键列子集。"""
    df = pd.read_csv(csv_path, low_memory=False)
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    keep = [c for c in PROJECT_REPORT_KEEP_COLS if c in df.columns]
    return df[keep].copy()


def enrich_with_bi(df_behavior: pd.DataFrame, df_bi: pd.DataFrame,
                    apply_area_filter: str | None = "JP") -> tuple[pd.DataFrame, dict]:
    """行为 df × BI df left join on project_id，加 plan 和 industry 列。

    Args:
      df_behavior: 行为数据（必须有 project_id 列）
      df_bi: BI Project Report subset
      apply_area_filter: 'JP' 则只保留 area=JP + area=NaN；None 则不过滤

    Returns: (enriched_df, caveats_dict)
    """
    n_before = len(df_behavior)
    df = df_behavior.merge(df_bi, on="project_id", how="left")
    matched = df["master_account_email"].notna().sum() if "master_account_email" in df.columns else 0

    caveats = {
        "rows_before_filter": int(n_before),
        "bi_matched_rows": int(matched),
        "bi_match_rate": round(matched / max(n_before, 1), 3),
    }

    if apply_area_filter and "area" in df.columns:
        n_pre = len(df)
        df_keep = df[df["area"].isin([apply_area_filter]) | df["area"].isna()].copy()
        caveats["area_filter"] = apply_area_filter
        caveats["rows_excluded_by_area"] = int(n_pre - len(df_keep))
        df = df_keep

    # plan
    df["plan"] = df.apply(
        lambda r: infer_plan(
            r.get("pti_package_type"),
            r.get("ptx_package_type"),
            r.get("master_account_email"),
        ),
        axis=1,
    )
    # industry
    if "industry_jp" in df.columns or "industry_eu" in df.columns:
        df["industry"] = df.get("industry_jp")
        if "industry_eu" in df.columns:
            df["industry"] = df["industry"].combine_first(df["industry_eu"])

    return df, caveats


# ============== 行为数据 row → dict 的列名约定 ==============
PORTRAIT_METRIC_COLS = [
    "home_hm_view", "hp_pagescenelist_view",
    "exp_publish_ab", "exp_publish_non_ab",
    "exp_view_abtest_report", "exp_view_report",
]


def behavior_rows_to_df(rows: list, dimensions: list[str]) -> pd.DataFrame:
    """把 data-query 返回的 rows 转成有名 DataFrame。

    Args:
      rows: data.rows 数组
      dimensions: 维度列表，如 ['pt:account_email', 'pt:project_id'] 或 ['pt:project_id']
    Returns:
      DataFrame with columns: <dimensions...> + 6 metric cols + hm_total + behavior_total
    """
    # 维度列名去掉 pt: 前缀
    dim_names = [d.replace("pt:", "") for d in dimensions]
    cols = dim_names + PORTRAIT_METRIC_COLS
    df = pd.DataFrame(rows, columns=cols)
    for c in PORTRAIT_METRIC_COLS:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    df["hm_total"] = df["home_hm_view"] + df["hp_pagescenelist_view"]
    df["behavior_total"] = (
        df["hm_total"] + df["exp_publish_ab"] + df["exp_publish_non_ab"]
        + df["exp_view_abtest_report"] + df["exp_view_report"]
    )
    return df


def classify_row_portrait(r) -> str:
    """对单行（pandas Series 或 dict）应用画像规则。当 6 个 metric 都 0 时返回 '未出现'。"""
    has_anything = (
        r["home_hm_view"] + r["hp_pagescenelist_view"]
        + r["exp_publish_ab"] + r["exp_publish_non_ab"]
        + r["exp_view_abtest_report"] + r["exp_view_report"]
    ) > 0
    if not has_anything:
        return "未出现"
    return classify_account_month(
        r["home_hm_view"], r["hp_pagescenelist_view"],
        r["exp_publish_ab"], r["exp_publish_non_ab"],
        r["exp_view_abtest_report"], r["exp_view_report"],
    )
