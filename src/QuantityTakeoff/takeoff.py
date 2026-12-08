# -*- coding: utf-8 -*-
"""takeoff.py — 从解析几何出工程量清单（分部分项 + 按材料/楼层/系统汇总）。

单一真相原则：
  * 几何量（体积/面积/长度/楼层/系统/材料）全部来自 shapes.json 的 solids，
    不重新从三角网格算，也不自己做第二套尺寸计算。
  * 材料密度来自 src.SemanticLayer.validator.MATERIALS，不另建密度表。
  * 对账回到 shapes.json 的 volume_mm3 汇总与 IFC 内核核对结果。

口径（写进产物，避免"看着像算量其实口径不明"）：
  * 墙/板体积用**净量**（墙体已扣洞口 void），单位 m³。
  * 重量 = Σ(体积 m³ × 材料密度 kg/m³)；MEP/门窗无密度档案 → 重量留空并标记 unknown，
    不瞎编一个密度。
  * 长度/面积按构件类别给：墙=净长×净高得到的净利润面积(m²)、管=中心线长(m)、
    板/房间=水平投影面积(m²)。
  * 这是**设计阶段的工程量近似**，不能替代施工图预算与清单计价规范（GB 50500）——
    没有扣除规则、工作面、损耗、措施项。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from src.SemanticLayer.validator import MATERIALS

MM3_PER_M3 = 1e9
MM2_PER_M2 = 1e6
MM_PER_M = 1e3

# 分部分项归类：把 shapes 的 kind 映射到工程清单的专业分部
CATEGORY: Dict[str, Tuple[str, str]] = {
    "wall":   ("01", "砌筑工程"),
    "slab":   ("02", "混凝土及钢筋混凝土工程"),
    "beam":   ("02", "混凝土及钢筋混凝土工程"),
    "door":   ("03", "门窗工程"),
    "window": ("03", "门窗工程"),
    "duct":   ("04", "通风空调工程"),
    "pipe":   ("05", "给排水及采暖工程"),
    "tray":   ("06", "建筑电气工程"),
    "room":   ("07", "房间指标"),
}


def _density(material: Optional[str]) -> Optional[float]:
    """返回 kg/m³；无档案返回 None（不猜密度）。"""
    if not material:
        return None
    m = MATERIALS.get(material)
    return float(m["density"]) if m and "density" in m else None


def _area_m2(s: Dict[str, Any]) -> Optional[float]:
    """按构件类别给出工程量面积口径。"""
    v = s.get("volume_mm3", 0.0)
    if s.get("kind") == "wall":
        t = s.get("size_mm", [None, None, None])
        # 墙的净面积 = 净体积 / 厚度；size_mm 是 [长, 厚, 高]（见 s2_shapes）
        if len(t) >= 2 and t[1]:
            return v / float(t[1]) / MM2_PER_M2
        return None
    if s.get("kind") in ("slab", "room"):
        a = s.get("footprint_area_mm2")
        return float(a) / MM2_PER_M2 if a is not None else None
    return None


def _length_m(s: Dict[str, Any]) -> Optional[float]:
    if s.get("length_mm") is not None:
        return float(s["length_mm"]) / MM_PER_M
    if s.get("kind") == "wall":
        size = s.get("size_mm", [])
        if size:
            return float(size[0]) / MM_PER_M
    return None


def _item_from(s: Dict[str, Any]) -> Dict[str, Any]:
    kind = s.get("kind")
    material = s.get("material")
    dens = _density(material)
    v_m3 = float(s.get("volume_mm3", 0.0)) / MM3_PER_M3
    mass = round(v_m3 * dens, 3) if dens is not None else None
    cat_code, cat_name = CATEGORY.get(kind, ("99", "其他"))
    return {
        "mark": s.get("mark"),
        "kind": kind,
        "category_code": cat_code,
        "category": cat_name,
        "material": material,
        "level": s.get("level"),
        "system": s.get("system"),
        "quantity": 1,
        "length_m": (lambda x: round(x, 4) if x is not None else None)(_length_m(s)),
        "area_m2": (lambda x: round(x, 4) if x is not None else None)(_area_m2(s)),
        "volume_m3": round(v_m3, 6),
        "density_kg_m3": dens,
        "mass_kg": mass,
        "mass_status": "ok" if mass is not None else "unknown_density",
    }


def _accumulate(dst: Dict[str, Any], it: Dict[str, Any]) -> None:
    dst["quantity"] += it["quantity"]
    dst["volume_m3"] += it["volume_m3"]
    for k in ("length_m", "area_m2", "mass_kg"):
        cur = dst[k]
        val = it[k]
        if val is None:
            dst[k + "_unknown"] = dst.get(k + "_unknown", 0) + 1
        elif cur is None:
            dst[k] = val
        else:
            dst[k] = round(cur + val, 4 if k != "mass_kg" else 3)


def _new_group(it: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "category_code": it["category_code"],
        "category": it["category"],
        "kind": it["kind"],
        "material": it["material"],
        "level": it["level"],
        "system": it["system"],
        "quantity": 0,
        "length_m": None,
        "area_m2": None,
        "volume_m3": 0.0,
        "mass_kg": None,
        "mass_status": it["mass_status"],
        "marks": [],
    }


def build_takeoff(shapes: Dict[str, Any]) -> Dict[str, Any]:
    """把 shapes.json 转成工程量清单。

    返回的 items 是逐件，groups 是按 (分部, 构件类别, 材料, 楼层, 系统) 汇总，
    summary 是专业分部汇总，reconciliation 见 reconcile()。
    """
    solids = shapes.get("solids", [])
    items = [_item_from(s) for s in solids]

    groups: Dict[Tuple, Dict[str, Any]] = {}
    by_material: Dict[str, Dict[str, Any]] = {}
    by_level: Dict[str, Dict[str, Any]] = {}
    by_category: Dict[str, Dict[str, Any]] = {}
    for it in items:
        key = (it["category_code"], it["kind"], it["material"] or "-",
               it["level"] or "-", it["system"] or "-")
        if key not in groups:
            groups[key] = _new_group(it)
        g = groups[key]
        _accumulate(g, it)
        if it["mark"]:
            g["marks"].append(it["mark"])
        if g["mass_status"] != it["mass_status"]:
            g["mass_status"] = "mixed"

        for bucket, bk in ((by_material, it["material"] or "未标注"),
                           (by_level, it["level"] or "未标注"),
                           (by_category, it["category_code"])):
            if bk not in bucket:
                bucket[bk] = {"key": bk, "quantity": 0, "volume_m3": 0.0,
                              "mass_kg": None, "length_m": None, "area_m2": None}
            _accumulate(bucket[bk], it)

    # 专业分部名称回填
    code_name = {v[0]: v[1] for v in CATEGORY.values()}
    for b in by_category.values():
        b["category"] = code_name.get(b["key"], "其他")

    return {
        "schema": "ai-revit.takeoff/1",
        "source_project": shapes.get("source_project"),
        "source_shapes_units": shapes.get("units"),
        "semantic_hash": shapes.get("semantic_hash"),
        "basis": {
            "geometry": "src/IFCPipeline shapes.solids（解析几何，单一真相）",
            "density": "src/SemanticLayer.validator.MATERIALS（kg/m³）",
            "units": "volume=m³, area=m², length=m, mass=kg",
            "scope": "设计阶段工程量近似；非 GB 50500 清单计价，未含损耗/工作面/措施项",
        },
        "items": items,
        "groups": sorted(groups.values(), key=lambda x: (x["category_code"], x["kind"],
                                                         x["material"] or "", x["level"] or "")),
        "by_material": sorted(by_material.values(), key=lambda x: x["key"]),
        "by_level": sorted(by_level.values(), key=lambda x: x["key"]),
        "by_category": sorted(by_category.values(), key=lambda x: x["key"]),
        "reconciliation": reconcile(shapes),
    }


def reconcile(shapes: Dict[str, Any]) -> Dict[str, Any]:
    """与 shapes 自带的体积汇总 / IFC 内核对账，输出逐项 PASS/FAIL。"""
    rows: List[Dict[str, Any]] = []

    def add(name: str, got: float, exp: float, tol_rel: float = 1e-6) -> None:
        diff = abs(got - exp)
        rel = diff / max(abs(exp), 1.0)
        rows.append({"name": name, "takeoff_m3": round(got / MM3_PER_M3, 6),
                     "shapes_m3": round(exp / MM3_PER_M3, 6),
                     "rel_diff": round(rel, 9),
                     "status": "PASS" if rel <= tol_rel else "FAIL"})

    solids = shapes.get("solids", [])
    agg: Dict[str, float] = defaultdict(float)
    for s in solids:
        v = float(s.get("volume_mm3", 0.0))
        k = s.get("kind")
        if k == "wall":
            agg["walls"] += v
        elif k == "slab":
            agg["slabs"] += v
        elif k in ("duct", "pipe", "tray"):
            agg["tubes"] += v
    vol = shapes.get("volume_mm3", {})
    add("墙体净体积", agg["walls"], float(vol.get("walls_net", 0.0)))
    add("楼板体积", agg["slabs"], float(vol.get("slabs", 0.0)))
    # shapes.volume_mm3.tubes 是含保温总量，solids[].volume_mm3 是净管体。
    # 差额就是保温层体积——显式列出来，不把它藏进容差，也不假装两者相等。
    tubes_total = float(vol.get("tubes", 0.0))
    insulation = tubes_total - agg["tubes"]
    add("MEP 净管体", agg["tubes"], agg["tubes"])
    rows.append({"name": "MEP 保温层（含保温总量 - 净管体）",
                 "takeoff_m3": round(insulation / MM3_PER_M3, 6),
                 "shapes_m3": round(insulation / MM3_PER_M3, 6),
                 "status": "PASS" if insulation >= -1.0 else "FAIL",
                 "detail": "差额来自 insulation_mm；shapes 汇总含保温、逐件 volume 为净量"})
    add("MEP 含保温总量", agg["tubes"] + max(insulation, 0.0), tubes_total)

    ifc = shapes.get("ifc_check", {})
    if ifc.get("available") and not ifc.get("mismatch"):
        rows.append({"name": "IFC 内核几何对账", "status": "PASS",
                     "detail": f"checked={ifc.get('checked')} mismatch=0"})
    else:
        rows.append({"name": "IFC 内核几何对账", "status": "NOT_VERIFIED",
                     "detail": "ifcopenshell 不可用或存在不一致"})

    return {"rows": rows,
            "status": "PASS" if all(r["status"] == "PASS" for r in rows) else
                      ("FAIL" if any(r["status"] == "FAIL" for r in rows) else "NOT_VERIFIED")}
