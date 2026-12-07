# -*- coding: utf-8 -*-
"""跨语言契约（PBH2 plan_hash）的 Python 参考实现与黄金向量入口。

规范正文：docs/PLAN-HASH-CONTRACT.md
向量文件：contracts/plan_hash_golden.json（由 contracts/gen_golden.py 生成）
对端实现：src/BridgeServer/Core/PlanHash.cs + tests/unit/TestPlanHash.cs
"""

from .planhash import (is_plan_hash, 
    DEFAULTS,
    SPEC_VERSION,
    canonical_blob,
    load_golden,
    normalize_item,
    plan_hash,
    verify_golden,
)

__all__ = [
    "DEFAULTS",
    "SPEC_VERSION",
    "canonical_blob",
    "load_golden",
    "normalize_item",
    "plan_hash",
    "verify_golden",
]
