"""画像分类规则（demo md §1）+ 套餐推断（§9 v3.1）。

提取自 april_report/join_v2.py，作为 MCP 工具的核心规则。
"""
from __future__ import annotations
import pandas as pd

# ============== §1 画像判定阈值 ==============
HM_THRESHOLD = 10      # 月度热图查看次数
PUBLISH_THRESHOLD = 2  # 月度发布次数 (AB / non-AB 各自)
VIEW_THRESHOLD = 10    # 月度报告查看次数

PORTRAITS = ["页面分析", "AB 测试", "优化页面", "其他", "沉默"]


def classify_account_month(
    home_hm_view: int,
    hp_pagescenelist_view: int,
    exp_publish_ab: int,
    exp_publish_non_ab: int,
    exp_view_abtest_report: int,
    exp_view_report: int,
) -> str:
    """单个 account（或 project）当月的画像分类。"""
    hm_total = home_hm_view + hp_pagescenelist_view
    active_hm = hm_total >= HM_THRESHOLD
    active_ab = exp_publish_ab >= PUBLISH_THRESHOLD or exp_view_abtest_report >= VIEW_THRESHOLD
    active_non_ab = exp_publish_non_ab >= PUBLISH_THRESHOLD or exp_view_report >= VIEW_THRESHOLD

    if active_hm and not active_ab and not active_non_ab:
        return "页面分析"
    if not active_hm and active_ab:
        return "AB 测试"
    if active_hm and active_ab:
        return "优化页面"
    if not active_hm and not active_ab and active_non_ab:
        return "其他"
    return "沉默"


# ============== §9 套餐推断（v3.1 校正） ==============
PAID_PACKAGE_TYPES = {"GROWTH", "PROFESSIONAL", "PTI-PAID", "PTX-PAID", "ENTERPRISE"}
ENTERPRISE_TYPES = {"ENTERPRISE"}


def infer_plan(pti_package_type: str | None, ptx_package_type: str | None,
                master_account_email: str | None = "x") -> str:
    """根据 BI Project Report 的 pti/ptx_package_type 推断 plan。

    取值（v3.1）：
      Bundle Enterprise / Bundle / Pti-only / Ptx-only / Trial / Free / (BI 无匹配) / (其他未识别)
    """
    def upper(v): return str(v).upper() if v and pd.notna(v) else ""
    pti = upper(pti_package_type)
    ptx = upper(ptx_package_type)
    pti_paid = pti in PAID_PACKAGE_TYPES
    ptx_paid = ptx in PAID_PACKAGE_TYPES

    if pti in ENTERPRISE_TYPES and ptx in ENTERPRISE_TYPES:
        return "Bundle Enterprise"
    if pti_paid and ptx_paid:
        return "Bundle"
    if pti_paid:
        return "Pti-only"
    if ptx_paid:
        return "Ptx-only"
    if pti == "TRIAL" or ptx == "TRIAL":
        return "Trial"
    if pti == "FREE" or ptx == "FREE":
        return "Free"
    if not master_account_email or master_account_email == "" or pd.isna(master_account_email):
        return "(BI 无匹配)"
    return "(其他未识别)"


# ============== §19 风险等级 ==============
SILENT_STATES = {"沉默", "未出现"}


def risk_level(portrait_seq: list[str]) -> str:
    """根据 N 月画像序列（最旧→最新）判定风险等级。

    用法：risk_level(["沉默", "沉默", "沉默"]) -> "🔴 持续沉默 (3 月)"
    """
    if not portrait_seq:
        return "未知"
    latest = portrait_seq[-1]
    prev = portrait_seq[:-1]

    if latest in SILENT_STATES:
        prev_silent = sum(1 for p in prev if p in SILENT_STATES)
        if prev_silent == len(prev) and prev_silent > 0:
            # 全部历史都是沉默
            if all(p == "未出现" for p in portrait_seq):
                return "新项目低活跃"
            return f"🔴 持续沉默 ({len(portrait_seq)} 月)"
        elif prev_silent >= 1:
            return f"🟠 持续沉默 ({prev_silent + 1} 月)"
        else:
            return "🟡 新增沉默 (本月)"
    else:
        if all(p in SILENT_STATES for p in prev) and prev:
            return "🟢 沉默反弹"
        return "🟢 正常"


# ============== Plan 排序权重（CSM 联系优先级） ==============
PLAN_RANK = {
    "Bundle Enterprise": 0,
    "Bundle": 1,
    "Pti-only": 2,
    "Ptx-only": 3,
    "Trial": 90,
    "Free": 95,
    "(其他未识别)": 98,
    "(BI 无匹配)": 99,
}

PAID_PLANS = {"Bundle Enterprise", "Bundle", "Pti-only", "Ptx-only"}
