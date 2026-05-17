"""BI (Metabase) subpackage — 内嵌的 BI 客户端，跟 metabase-mcp 同源。

ptengine-analytics-mcp 作为「一个 MCP 包揽两边」的设计选择，把 metabase-mcp
的核心三件套（client / filters / tables）原样吸纳到这里，让最终用户只配一个
MCP server 就同时拥有：
  - Ptengine 行为数据查询能力（pte_*）
  - Metabase BI 表查询能力（bi_*）
  - 高层报告抽象（report_*，内部组合两边）
"""
from .client import MetabaseClient, MetabaseError
from .filters import FilterError, translate as translate_filters
from .tables import DATABASE_ID, REGISTERED_TABLES

__all__ = [
    "MetabaseClient", "MetabaseError",
    "FilterError", "translate_filters",
    "DATABASE_ID", "REGISTERED_TABLES",
]
