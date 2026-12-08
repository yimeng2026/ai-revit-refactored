# -*- coding: utf-8 -*-
"""cutlist.py — 墙体按洞口分解为 1:1 净料块，输出可下料清单。

复用 src/Mesh3D/tessellate._wall_nodes 的切段算法——那已经是"沿洞口边界切段 +
竖向扣洞"的精确分解，并且有网格体积对账测试。这里只取它的 prim（尺寸/中心），
不重写第二套切段逻辑（否则两处迟早算出不同的块数）。

正确性判据（写进产物）：
  * 每面墙的净料块体积之和 == 墙净体积（1e-6 相对误差）
  * 所有块数 == 网格节点数（同一算法）
  * 洞口数、洞口尺寸从 shapes.walls[].cuts 原样带出，供加工方核对
"""

from __future__ import annotations

from typing import Any, Dict, List

from src.Mesh3D.tessellate import _wall_nodes

MM3_PER_M3 = 1e9


def build_cutlist(shapes: Dict[str, Any]) -> Dict[str, Any]:
    """从解析几何出 1:1 墙体净料清单。"""
    walls = shapes.get("walls", [])
    pieces: List[Dict[str, Any]] = []
    warnings: List[str] = []
    wall_recon: List[Dict[str, Any]] = []

    for w in walls:
        nodes = _wall_nodes(w, warnings)
        sum_mm3 = 0.0
        for n in nodes:
            prim = n["prim"]
            size = prim["size"]  # [长, 厚, 高] mm，局部轴对齐
            vol_mm3 = size[0] * size[1] * size[2]
            sum_mm3 += vol_mm3
            pieces.append({
                "mark": n["id"],
                "host_wall": w["mark"],
                "level": w.get("level"),
                "material": w.get("material"),
                "piece_index": n["part"],
                # 下料净尺寸：长×厚×高，全部 mm，1:1
                "cut_length_mm": round(size[0], 3),
                "cut_thickness_mm": round(size[1], 3),
                "cut_height_mm": round(size[2], 3),
                "volume_mm3": round(vol_mm3, 3),
                "center_mm": [round(x, 3) for x in prim["center"]],
                "angle_rad": prim.get("angle_rad", 0.0),
            })
        net = float(w.get("volume_mm3", 0.0))
        rel = abs(sum_mm3 - net) / max(abs(net), 1.0)
        wall_recon.append({
            "wall": w["mark"], "pieces": len(nodes),
            "pieces_volume_mm3": round(sum_mm3, 3), "wall_net_mm3": round(net, 3),
            "rel_diff": round(rel, 12), "status": "PASS" if rel <= 1e-6 else "FAIL",
            "openings": [{"mark": c["mark"], "type": c["type"], "width_mm": c["width_mm"],
                          "height_mm": c["height_mm"], "sill_mm": c["sill_mm"],
                          "dist_mm": c["dist_mm"]} for c in w.get("cuts", [])],
        })

    status = "PASS" if all(r["status"] == "PASS" for r in wall_recon) and not warnings else (
        "FAIL" if any(r["status"] == "FAIL" for r in wall_recon) else "WARN")
    return {
        "schema": "ai-revit.cutlist/1",
        "source_project": shapes.get("source_project"),
        "units": "mm",
        "scale": "1:1（真实尺寸，非缩尺模型）",
        "basis": {
            "geometry": "src/Mesh3D/tessellate._wall_nodes（与网格同源的精确分解）",
            "note": "净料尺寸未含加工余量/锯缝/损耗；现场下料需另加工艺余量",
        },
        "pieces": pieces,
        "by_wall": wall_recon,
        "warnings": warnings,
        "reconciliation": {
            "status": status,
            "total_pieces": len(pieces),
            "total_volume_m3": round(sum(p["volume_mm3"] for p in pieces) / MM3_PER_M3, 6),
        },
    }
