"""Smoke test — 验证 ptengine-analytics-mcp 的 PTE + BI 端到端能跑。

跑法：
    cd ptengine-analytics-mcp
    source .venv/bin/activate
    # .env 已配好 PTE_AUTH_TOKEN + METABASE_API_KEY + METABASE_BASE_URL
    python scripts/smoke_test.py

预期通过条件（对照 april_report 4 月数据）：
    Step 1: PTE list_events 返回 ~63 events / ~151 user_properties
    Step 2: BI 连通，能 preview Project Report 前 5 行
    Step 3: report_get_portrait_distribution(2026-04, JP):
              total_accounts ≈ 561
              沉默 ≈ 378 / AB 测试 ≈ 144 / 页面分析 ≈ 56 / 其他 ≈ 49 / 优化页面 ≈ 12
    Step 4: report_get_chronic_silent_projects(2026-04, JP, lookback=3):
              total_chronic ≈ 209 (paid)
"""
from __future__ import annotations

import json
import sys
import os
from pathlib import Path

# 让脚本能直接跑（即使没 pip install -e .）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# 加载 .env（避免要求用户先 export）
def _load_dotenv():
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())

_load_dotenv()


def _section(n: int, title: str):
    print(f"\n{'=' * 70}\nStep {n} · {title}\n{'=' * 70}")


def _ok(msg: str):
    print(f"  ✅ {msg}")


def _fail(msg: str):
    print(f"  ❌ {msg}")


def _info(msg: str):
    print(f"  ℹ {msg}")


SID = os.getenv("PTE_DEFAULT_SID", "566d12f9")
AREA = os.getenv("PTE_DEFAULT_AREA", "JP")
MONTH = "2026-04"  # 对照 april_report 基准
LOOKBACK = 3


def step1_pte_list_events():
    _section(1, "PTE list_events (GraphQL)")
    from ptengine_analytics_mcp.pte_client import PteClient
    try:
        result = PteClient().list_events(SID)
    except Exception as e:
        _fail(f"list_events failed: {e}")
        return False
    ev = result.get("event_count", 0)
    up = result.get("user_property_count", 0)
    _info(f"event_count = {ev}, user_property_count = {up}")
    if ev > 0 and up > 0:
        _ok(f"PTE_AUTH_TOKEN works · 抓到 {ev} events / {up} user_properties")
        # 示例
        for e in result["events"][:3]:
            _info(f"sample event: {e['key']} ({len(e['event_properties'])} props)")
        return True
    _fail("got empty response")
    return False


def step2_bi_connect():
    _section(2, "BI 连通 (Metabase preview Project Report)")
    from ptengine_analytics_mcp.bi import MetabaseClient, DATABASE_ID
    try:
        bi = MetabaseClient()
        result = bi.preview_table(DATABASE_ID, 2318, rows=3)
    except Exception as e:
        _fail(f"BI preview failed: {e}")
        return False
    _info(f"columns: {result['columns'][:8]}…")
    _info(f"rows returned: {len(result['rows'])}")
    if len(result["rows"]) > 0:
        _ok(f"METABASE_API_KEY works · Project Report 拿到前 {len(result['rows'])} 行")
        return True
    _fail("got 0 rows")
    return False


def step3_portrait_distribution():
    _section(3, f"report_get_portrait_distribution({SID}, {AREA}, {MONTH})")
    from ptengine_analytics_mcp.server import report_get_portrait_distribution
    try:
        result = report_get_portrait_distribution(SID, AREA, MONTH)
    except Exception as e:
        _fail(f"tool raised: {e}")
        return False
    if "error" in result:
        _fail(result["error"])
        return False
    total = result.get("total_accounts", 0)
    dist = result.get("distribution", {})
    _info(f"total_accounts = {total} (基准 ≈ 561)")
    _info(f"distribution = {dist}")
    _info(f"by_role = {result.get('by_role', {})}")
    _info(f"caveats = {result.get('_caveats', [])}")
    _info(f"detail csv: {result.get('_detail_csv_path')}")

    # 大致判定
    if total >= 400 and dist.get("沉默", 0) >= 200:
        _ok("画像分布结果在合理范围内")
        return True
    _fail(f"数字偏离基准较大 (total={total}, 沉默={dist.get('沉默', 0)})")
    return False


def step4_chronic_silent():
    _section(4, f"report_get_chronic_silent_projects({SID}, {AREA}, {MONTH}, lb={LOOKBACK})")
    from ptengine_analytics_mcp.server import report_get_chronic_silent_projects
    try:
        result = report_get_chronic_silent_projects(
            SID, AREA, MONTH, lookback_months=LOOKBACK, plan_filter="paid", top_n=10
        )
    except Exception as e:
        _fail(f"tool raised: {e}")
        return False
    if "error" in result:
        _fail(result["error"])
        return False
    n = result.get("total_chronic", 0)
    by_plan = result.get("by_plan", {})
    _info(f"total_chronic = {n} (基准 ≈ 209)")
    _info(f"by_plan = {by_plan}")
    _info(f"caveats = {result.get('_caveats', [])}")
    _info(f"detail csv: {result.get('_detail_csv_path')}")
    top = result.get("top_n_preview", [])
    if top:
        _info("top 3 preview:")
        for rec in top[:3]:
            _info(f"  {rec.get('project_id')} | {rec.get('master_company_name', '?')} | "
                  f"{rec.get('plan')} | seq={rec.get('portrait_sequence')}")

    if n >= 100:
        _ok("持续沉默项目数在合理范围内")
        return True
    _fail(f"数字偏离基准较大 (n={n})")
    return False


def main():
    print("ptengine-analytics-mcp · smoke test")
    print(f"SID={SID}, AREA={AREA}, MONTH={MONTH}, LOOKBACK={LOOKBACK}")
    print(f"PTE_AUTH_TOKEN set: {bool(os.getenv('PTE_AUTH_TOKEN'))}")
    print(f"METABASE_API_KEY set: {bool(os.getenv('METABASE_API_KEY'))}")
    print(f"METABASE_BASE_URL: {os.getenv('METABASE_BASE_URL', '(unset)')}")

    results = {
        1: step1_pte_list_events(),
        2: step2_bi_connect(),
        3: step3_portrait_distribution(),
        4: step4_chronic_silent(),
    }
    print(f"\n{'=' * 70}\nSummary\n{'=' * 70}")
    for k, ok in results.items():
        print(f"  Step {k}: {'PASS' if ok else 'FAIL'}")
    fails = [k for k, ok in results.items() if not ok]
    if fails:
        print(f"\n⚠ {len(fails)} step(s) failed: {fails}")
        print("  对照 april_report/summary_v2.json 和 summary_project_risk.json 排查。")
        sys.exit(1)
    print("\n✅ 全部通过 — Phase 1 就绪")


if __name__ == "__main__":
    main()
