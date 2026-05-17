"""Registered Metabase tables exposed by this MCP server.

To add a new table:
  1. Open the table in Metabase, copy the table_id from the URL.
  2. Append an entry below with a friendly name + Chinese description.
  3. Restart the MCP server (or the AI client) so the registry reloads.
"""

DATABASE_ID = 3

REGISTERED_TABLES: dict[int, dict[str, str]] = {
    2516: {
        "name": "Account MRR",
        "description": (
            "账户级月度 MRR 明细（Dm Npte Account Mrr，全量历史，多年）。\n"
            "粒度：每行 = 一个 account_email 在某一个统计月的总统计（同一 email 不同月份 = 多行）。\n"
            "关键列：\n"
            "  - account_id / account_email：PtI 或 PtX 产品内部 ID / 产品登录邮箱\n"
            "  - stat_month：采集月份（自然月 1 号，如 2026-04-01 = 2026 年 4 月数据）\n"
            "  - stat_month_index：采集月份序号\n"
            "  - area：产品设置区域（jp/en/cn）\n"
            "  - payment_type（online/offline）\n"
            "  - first_order_start_date / max_paid_end_date：首单开始日 / 最后到期日\n"
            "  - account_mrr_jpy：该账号当月 MRR（日元，主指标）\n"
            "  - account_pti_mrr_jpy / account_ptx_mrr_jpy / account_other_mrr_jpy：分产品线 MRR 拆分（日元）\n"
            "  - account_mrr_change_type：MRR 转换类型（new / renew / upsell / downsell / return / churn）\n"
            "  - account_expect_mrr_jpy / account_expect_pti_mrr_jpy / account_expect_ptx_mrr_jpy / account_expect_other_mrr_jpy：预估 MRR\n"
            "  - account_expect_mrr_change_type：预估 MRR 转换类型\n"
            "  - account_last_month_mrr_jpy / account_pti_last_month_mrr_jpy / account_ptx_last_month_mrr_jpy / account_last_month_expect_mrr_jpy：上月 MRR\n"
            "  - account_mrr_cny / account_pti_mrr_cny / account_ptx_mrr_cny / account_other_mrr_cny：人民币口径\n"
            "  - account_monthly_transaction_amount：账号每月实付款金额（区别于 MRR 概念）\n"
            "  - mix_unit_id：混合颗粒度 ID（匹配到公司时显示 SF_ID，否则显示 Email）\n"
            "  - customer_type：客户类型（Direct / Partner）\n"
            "用途：月度 MRR 总额、NRR / GRR、按 change_type 分客户数分布、预估 vs 实际 MRR 差异、Direct/Partner 维度拆分。"
        ),
    },
    2344: {
        "name": "Project MRR",
        "description": (
            "项目级月度 MRR 明细（Dm Npte Project Mrr）。粒度：project_id × stat_month（同一 project 不同月份是多行）。\n"
            "关键列：\n"
            "  - project_id：项目 ID\n"
            "  - stat_month：采集月份（自然月 1 号，type/Date）\n"
            "  - stat_month_index：采集月份序号\n"
            "  - area：产品设置区域（jp/en/cn）\n"
            "  - payment_type（online/offline）、currency（币种代码）\n"
            "  - first_order_start_date / max_paid_end_date：首单开始日 / 最后到期日\n"
            "  - mrr_jpy：总 MRR（日元，主指标）\n"
            "  - pti_mrr_jpy / ptx_mrr_jpy / other_mrr_jpy：分产品线 MRR 拆分（日元）\n"
            "  - last_month_mrr_jpy / last_month_pti_mrr_jpy / last_month_ptx_mrr_jpy：上月 MRR\n"
            "  - mrr_change_type：MRR 变化类型（new / renew / upsell / downsell / return / churn）\n"
            "  - mrr_cny / pti_mrr_cny / ptx_mrr_cny / other_mrr_cny：人民币口径\n"
            "用途：按项目维度算月度 MRR、区域/币种聚合、项目级 change_type 分布、续费转化分析。"
        ),
    },
    2380: {
        "name": "Order Detail",
        "description": (
            "订单详情表（Dm Npte Order Detail）。粒度：每行 = 一笔订单（order_id 是主键）。\n"
            "区别于 Project MRR（2344）：2344 按 project × month 展开月度 MRR 快照，"
            "2380 是订单本身的明细，一笔订单只有一行。\n"
            "关键列：\n"
            "  - order_id：订单 ID（主键）\n"
            "  - account_id / account_email / project_id：归属\n"
            "  - sf_account_id / sf_enduser_id / sf_owner_id：Salesforce 关联 ID\n"
            "  - payment_type（online/offline）、sales_channel、currency\n"
            "  - order_start_date / order_end_date / order_place_date：订单时间\n"
            "  - lastest_mrr_month / mrr_finish_month / first_order_end_date：MRR 相关时间点\n"
            "  - order_term：订单周期（月数）\n"
            "  - recurring_status：循环付款状态\n"
            "  - tax_rate：税率\n"
            "  - total_mrr / pti_mrr / ptx_mrr / other_mrr：MRR 拆分（注意：未带币种后缀，按 currency 列判断）\n"
            "  - coupon_code / coupon_type：优惠券\n"
            "用途：续费分析、coupon 使用率、销售渠道业绩、订单周期分布、SF 关联追溯。"
        ),
    },
    2318: {
        "name": "Project Report",
        "description": (
            "Profile 级别活跃统计表（Dm Npte Project Report）。粒度：每行 = 一个 project 的当前快照（无时间维度，project_id 是 key，全表唯一）。\n"
            "⚠️ **155 列、约 20 万行（包含所有历史 project，活跃/不活跃/删除都在）、全量导出 ~130 MB**。\n"
            "   实测近期活跃（last_active_date >= 最近一年）只 ~8K project / ~8 MB。**强烈建议先用 filter 裁剪**：\n"
            "     • project_status = 'Active'\n"
            "     • last_active_date >= 某个日期\n"
            "     • paid_status / pti_package_type 等\n"
            "主要列分组（用 metabase_get_table_metadata 看完整清单）：\n"
            "  - Profile 基础：project_id, master_account_email, project_name, area, industry_jp/eu,\n"
            "    project_status (Active/Deactivate/Delete/Inactivate), is_actived, timezone, domain,\n"
            "    project_create_time, project_datain_time, pv_level, web_type, ptx_enabled, pte_enabled\n"
            "  - Salesforce 关联：project_sf_id/url, master_company_sf_id/name/url, master_sf_owner_*,\n"
            "    order_company_sf_id/name/url, mix_unit_id（公司或邮箱混合 ID）, customer_type (Direct/Partner)\n"
            "  - 套餐/限额：pti_package_name/type, ptx_package_name/type (FREE/GROWTH/PROFESSIONAL/TRIAL),\n"
            "    pv_ceiling, event_ceiling, cv_ceiling, ai_usage_ceiling, collaborate_ceiling,\n"
            "    package_start_time, package_end_time, paid_status, paid_type, signing_unit\n"
            "  - 累计用量：total_pv_count, total_event_count, ai_usage_count, project_paid_count\n"
            "  - 时间窗口用量：l1/l7/l14/l30 _pv_count、_event_count\n"
            "  - 当前套餐周期用量：month_period_pv_count, year_period_pv_count, month_period_event_count,\n"
            "    month_period_pv_forecast, period_pv_suspend_days, period_event_suspend_days\n"
            "  - 设置数量：pti_filter_set_count, pti_conversion_set_count, pti_pagegroup_set_count,\n"
            "    pti_funnel_count, pti_heatmap_set_count, pti_event_set_count, ptx_event_set_count,\n"
            "    npte_event_set_count, collaborator_count\n"
            "  - Campaign/UG/Goal 统计：total_/valid_/running_ × campaign_count / with_ug / with_goal /\n"
            "    with_ab / with_ug_goal / with_ab_goal；total_/valid_ug_count；total_/valid_goal_count\n"
            "  - 活跃天数：l7/l14/l30/l90_active、l7/l14/l30 _pti_active / _ptx_active\n"
            "    master_l7/l14/l30/l90_active、collaborator_l7/l14/l30/l90_active\n"
            "  - 关键活跃时间：last_active_date, master_last_active_date, collaborator_last_active_date,\n"
            "    master_first_pti_active_date, master_first_ptx_active_date,\n"
            "    first_cv_create_date, first_event_create_date, first_history_heatmap_create_date,\n"
            "    first_campaign_create_time, first_campaign_running_time, first_free_hm_create_time,\n"
            "    first_trial_start_date, last_campaign_running_time\n"
            "  - 健康/PQL 评分：healthy_score, breadth_score, depth_score, pql_tag,\n"
            "    first_guide_progress（Onboarding 进度）, habituation_status\n"
            "  - 网站类别（SimilarWeb）：main_website_category, sub_website_category\n"
            "用途：客户健康度分析、PQL 打标、Onboarding 漏斗、功能覆盖率/深度、套餐用量水位、活跃衰减、PTX Campaign 使用度。"
        ),
    },
}
