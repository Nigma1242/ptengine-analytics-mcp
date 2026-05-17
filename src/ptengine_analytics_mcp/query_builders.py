"""data-query query body 构造器 — 把 4 月报告里常用的 query 模式封装成函数。"""
from __future__ import annotations


def build_portrait_metrics_query(sid: str, start_date: str, end_date: str,
                                  dimensions: list[str] | None = None,
                                  limit: int = 5000) -> dict:
    """构造画像判定 6 metrics 的 query body。

    参数：
      sid: 控制台 sid
      start_date / end_date: YYYY-MM-DD
      dimensions: 想 group by 的 user/event property（默认按 account_email × project_id）
      limit: 返回行数上限
    """
    if dimensions is None:
        dimensions = ["pt:account_email", "pt:project_id"]
    dim_list = [{"fieldCategory": "userProperty", "field": d, "fieldType": "string"}
                for d in dimensions]

    return {
        "analysisModel": "insight",
        "profileId": sid,
        "metadata": {"name": f"portrait_metrics_{start_date}_to_{end_date}"},
        "timeRange": {"key": "custom", "startTime": start_date, "endTime": end_date},
        "metrics": [
            {"fieldCategory": "event", "fields": [{"name": "pt:home_hm_view"}],
             "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{"name": "pt:hp_pagescenelist_view"}],
             "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{
                "name": "pt:cp_set_live",
                "filters": {"logic": "and", "conditions": [{
                    "fieldCategory": "eventProperty", "field": "pt:is_abtest",
                    "fieldType": "string", "operator": "equal", "value": ["Y"],
                }]}
            }], "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{
                "name": "pt:cp_set_live",
                "filters": {"logic": "and", "conditions": [{
                    "fieldCategory": "eventProperty", "field": "pt:is_abtest",
                    "fieldType": "string", "operator": "equal", "value": ["N"],
                }]}
            }], "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{
                "name": "pt:eventPageView",
                "filters": {"logic": "and", "conditions": [
                    {"fieldCategory": "pageProperty", "field": "pt:pageUrl",
                     "fieldType": "string", "operator": "contain",
                     "value": ["/experience/"]},
                    {"fieldCategory": "pageProperty", "field": "pt:pageUrl",
                     "fieldType": "string", "operator": "contain", "value": ["/abTest"]},
                ]}
            }], "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{
                "name": "pt:eventPageView",
                "filters": {"logic": "and", "conditions": [
                    {"fieldCategory": "pageProperty", "field": "pt:pageUrl",
                     "fieldType": "string", "operator": "contain",
                     "value": ["/experience/"]},
                    {"fieldCategory": "pageProperty", "field": "pt:pageUrl",
                     "fieldType": "string", "operator": "contain", "value": ["/report"]},
                ]}
            }], "measureType": "totalEvent", "fieldType": "number"},
        ],
        "dimensions": dim_list,
        "limit": limit,
        "sort": [{"field": "pt:home_hm_view", "order": "DESC"}],
    }


def build_cohort_top_events_query(sid: str, start_date: str, end_date: str,
                                   cohort_emails: list[str], limit: int = 100) -> dict:
    """构造某 cohort 内 top events 的 query body（黑名单过滤要在客户端做）。"""
    return {
        "analysisModel": "insight",
        "profileId": sid,
        "metadata": {"name": f"cohort_top_events_{start_date}_to_{end_date}"},
        "timeRange": {"key": "custom", "startTime": start_date, "endTime": end_date},
        "metrics": [
            {"fieldCategory": "event", "fields": [{"name": "pt:eventCount"}],
             "measureType": "totalEvent", "fieldType": "number"},
            {"fieldCategory": "event", "fields": [{"name": "pt:eventCount"}],
             "measureType": "uniqueUser", "fieldType": "number"},
        ],
        "dimensions": [
            {"fieldCategory": "eventProperty", "field": "pt:eventName", "fieldType": "string"}
        ],
        "filters": {"logic": "and", "conditions": [
            {"fieldCategory": "userProperty", "field": "pt:account_email",
             "fieldType": "string", "operator": "equal", "value": cohort_emails}
        ]},
        "limit": limit,
        "sort": [{"field": "pt:eventCount", "order": "DESC"}],
    }
