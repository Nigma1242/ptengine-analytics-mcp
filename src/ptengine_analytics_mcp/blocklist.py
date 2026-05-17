"""事件排名黑名单（demo md §17）— 跑 top events 时必须过滤这些。"""

# 完全匹配
BLOCKLIST_EXACT = {
    # 访客侧曝光 / 通用事件
    "engage_impression", "gallery_item_impression", "engage_close",
    "click", "stay",
    # 系统会话
    "session_start", "session_end",
    # 粗粒度页面访问（带 path filter 时才有意义）
    "page_view", "home_view",
    # 营销 / 系统操作
    "20230801_altGO-cta-click_login-page",
    "project_select_product",
}

# 前缀匹配
BLOCKLIST_PREFIX = (
    "release_popup_",  # 任何 release_popup_<date> 形式
)


def is_blocked(event_name: str) -> bool:
    if event_name in BLOCKLIST_EXACT:
        return True
    return any(event_name.startswith(p) for p in BLOCKLIST_PREFIX)


# 保留命名空间（有意义的操作行为）
MEANINGFUL_PREFIXES = (
    "home_hm_", "hp_pagescenelist_",   # 进入热图
    "page_hm_",                         # 热图内分析
    "page_comparison_", "page_segment", "page_switch_",  # 分析操作
    "cp_",                              # Campaign / Experience
    "dc_",                              # DataCenter
    "cv_",                              # Conversion
    "lp_",                              # Landing Page
    "guide_",                           # Onboarding
)
