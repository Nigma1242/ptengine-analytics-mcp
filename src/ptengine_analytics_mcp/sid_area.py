"""sid ↔ area 强制绑定校验（demo md §「sid ↔ area 绑定规则」）。"""

SID_AREA_MAP = {
    "566d12f9": "JP",
    # TODO: 补充 EN / CN 控制台 sid
    # "<EN_SID>": "EN",
    # "<CN_SID>": "CN",
}


def validate_sid_area(sid: str, area: str) -> None:
    """检查 sid 跟 area 是否匹配；不匹配抛 ValueError。"""
    expected = SID_AREA_MAP.get(sid)
    if expected is None:
        # 未登记的 sid，先放过但 warning
        import warnings
        warnings.warn(f"sid={sid} 未登记在 SID_AREA_MAP；请补 sid_area.py")
        return
    if expected != area:
        raise ValueError(
            f"sid={sid} 对应 area={expected}，但传入的 area={area} 不匹配。"
            f"修正：要查 {expected} 用 area={expected}；要查 {area} 用对应控制台的 sid。"
        )


def get_default_area(sid: str) -> str:
    """从 sid 反查 area。"""
    return SID_AREA_MAP.get(sid, "UNKNOWN")
