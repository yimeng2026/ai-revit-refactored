# -*- coding: utf-8 -*-
"""cost.py — 从 print_plan 生成成本报告（材料 / 能耗 / 机器折旧 / 失败缓冲 / 人工 / 加价）。

设计原则：所有单价集中在 DEFAULT_PRICING 一张表，车间按实际改表即可，绝不在函数里硬编码。
成本口径为**估算**（切片器才是真值来源），用于报价/对比，不作精确记账。币种 CNY（可换）。
compute_cost 纯函数、可单测；给定同一 plan+pricing 结果确定。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# 单价表（可自行修改）。price 为材料每 kg 成本；power_w 按机型技术给默认；其余见名知意。
DEFAULT_PRICING: Dict[str, Any] = {
    "currency": "CNY",
    "material_price_cny_per_kg": {"PLA": 120.0, "PETG": 130.0, "ABS": 90.0,
                                   "TPU": 200.0, "Resin": 180.0},
    "electricity_cny_per_kwh": 0.6,
    "power_w_by_tech": {"fdm": 200.0, "resin": 100.0},
    "machine_amort_cny_per_h": {"fdm": 2.0, "resin": 1.5},   # 机器折旧/占用，按小时
    "labor_cny_per_h": 40.0,
    "failure_rate_pct": 8.0,       # 试错/失败率缓冲，作用于直接成本
    "markup_pct": 30.0,            # 利润/管理费加成
}


def compute_cost(plan: Dict[str, Any], pricing: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pr = {**DEFAULT_PRICING, **(pricing or {})}
    stats = plan.get("stats", {})
    prof = plan.get("profile", {})
    mass_g = float(stats.get("mass_g", 0.0))
    minutes = float(stats.get("est_minutes", 0.0))
    hours = minutes / 60.0
    tech = prof.get("tech", "fdm")
    material = prof.get("material", "PLA")

    mat_kg = mass_g / 1000.0
    material_cost = mat_kg * pr["material_price_cny_per_kg"].get(material,
                    pr["material_price_cny_per_kg"].get("PLA", 0.0))
    power_w = pr["power_w_by_tech"].get(tech, 200.0)
    energy_cost = hours * (power_w / 1000.0) * pr["electricity_cny_per_kwh"]
    machine_cost = hours * pr["machine_amort_cny_per_h"].get(tech, 0.0)
    labor_cost = hours * pr["labor_cny_per_h"]

    direct = material_cost + energy_cost + machine_cost + labor_cost
    failure_cost = direct * (pr["failure_rate_pct"] / 100.0)
    subtotal = direct + failure_cost
    markup = subtotal * (pr["markup_pct"] / 100.0)
    total = subtotal + markup

    r2 = lambda x: round(x, 2)
    per_piece = None
    n = stats.get("pieces", 0)
    if n:
        per_piece = r2(total / n)
    return {
        "schema": "ai-revit.cost/1", "currency": pr["currency"],
        "inputs": {"mass_g": mass_g, "est_hours": round(hours, 2), "tech": tech,
                   "material": material, "pieces": n},
        "breakdown_cny": {"material": r2(material_cost), "energy": r2(energy_cost),
                          "machine": r2(machine_cost), "labor": r2(labor_cost),
                          "failure_buffer": r2(failure_cost), "subtotal": r2(subtotal),
                          "markup": r2(markup), "total": r2(total)},
        "per_piece_cny": per_piece,
        "pricing_used": {"material_price_cny_per_kg": pr["material_price_cny_per_kg"].get(material),
                         "electricity_cny_per_kwh": pr["electricity_cny_per_kwh"],
                         "power_w": power_w, "machine_amort_cny_per_h": pr["machine_amort_cny_per_h"].get(tech),
                         "labor_cny_per_h": pr["labor_cny_per_h"], "failure_rate_pct": pr["failure_rate_pct"],
                         "markup_pct": pr["markup_pct"]},
        "disclaimer": "成本为基于打印时长/耗材的估算，切片器实测为准；单价见 pricing 表可改。",
    }
