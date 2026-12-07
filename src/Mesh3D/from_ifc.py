# -*- coding: utf-8 -*-
"""from_ifc.py — 已导出的 IFC -> 3D 场景（第三条独立路径）。

用途不是"再导一次"，而是**对账**：
  geomspec 解析体积  vs  Mesh3D 自身三角化体积  vs  IfcOpenShell 内核三角化体积。
三条路径同时相等，才敢说 AI 产物 -> 3D 的几何没写歪
（上一轮就是靠这种对账抓出 IfcBlock 用中心定位、旋转墙轴向写反两个真缺陷）。

依赖 ifcopenshell；缺失时 import 不报错，只在调用时抛 IfcUnavailable，
这样没装它的机器仍可跑其余全部测试。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]


class IfcUnavailable(RuntimeError):
    pass


def _load():
    try:
        import ifcopenshell
        import ifcopenshell.geom
    except Exception as exc:  # pragma: no cover
        raise IfcUnavailable(f"需要 ifcopenshell：pip install ifcopenshell（{type(exc).__name__}: {exc}）")
    return ifcopenshell


CLASS_KIND = {
    "IfcWall": "wall", "IfcWallStandardCase": "wall", "IfcSlab": "slab", "IfcBeam": "beam",
    "IfcDoor": "door", "IfcWindow": "window", "IfcSpace": "room",
    "IfcDuctSegment": "duct", "IfcPipeSegment": "pipe", "IfcCableCarrierSegment": "tray",
}


def scene_from_ifc(ifc_path: str | Path, segments_note: str = "") -> Dict[str, Any]:
    ifcopenshell = _load()
    f = ifcopenshell.open(str(ifc_path))
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    st.set("reorient-shells", True)

    nodes: List[Dict[str, Any]] = []
    skipped: List[str] = []
    classes = sorted(CLASS_KIND)
    for cls in classes:
        for e in f.by_type(cls):
            try:
                shape = ifcopenshell.geom.create_shape(st, e)
            except Exception as exc:
                skipped.append(f"{cls}/{e.Name}: {type(exc).__name__}: {exc}")
                continue
            g = shape.geometry
            verts_raw = list(g.verts)
            tri_raw = list(g.faces)
            verts = [[verts_raw[3 * i], verts_raw[3 * i + 1], verts_raw[3 * i + 2]]
                     for i in range(len(verts_raw) // 3)]
            idx = [int(t) for t in tri_raw]
            if not verts or not idx:
                skipped.append(f"{cls}/{e.Name}: 内核没有产出三角网格")
                continue
            nodes.append({
                "id": f"{e.Name or e.is_a()}#{len(nodes)}", "kind": CLASS_KIND[cls],
                "mark": e.Name or "", "part": 0, "material": e.ObjectType or "",
                "level": _level_of(e), "solid": "brep_triangles", "source_class": cls,
                "guid": e.GlobalId,
                "color": [0.72, 0.71, 0.68],
                "vertices": verts, "indices": idx,
                "volume_m3": _vol(verts, idx),
            })
    return {
        "format": "ai-revit.scene/1",
        "units": "m", "up_axis": "Z",
        "source": {"ifc": str(ifc_path), "converter": "src/Mesh3D/from_ifc.py",
                   "kernel": "ifcopenshell.geom"},
        "bbox": _bbox([v for n in nodes for v in n["vertices"]]),
        "stats": {"nodes": len(nodes),
                  "vertices": sum(len(n["vertices"]) for n in nodes),
                  "triangles": sum(len(n["indices"]) // 3 for n in nodes),
                  "volume_m3_total": round(sum(n["volume_m3"] for n in nodes
                                               if n["kind"] != "room"), 6)},
        "nodes": nodes, "skipped": skipped,
    }


def _level_of(e) -> str:
    try:
        for rel in e.ContainedInStructure or []:
            st = rel.RelatingStructure
            return str(st.Name)
    except Exception:
        pass
    return ""


def _vol(verts: List[List[float]], idx: List[int]) -> float:
    total = 0.0
    for k in range(0, len(idx), 3):
        a, b, c = verts[idx[k]], verts[idx[k + 1]], verts[idx[k + 2]]
        total += (a[0] * (b[1] * c[2] - b[2] * c[1])
                  - a[1] * (b[0] * c[2] - b[2] * c[0])
                  + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return abs(total)


def _bbox(pts: List[List[float]]) -> Dict[str, Any]:
    if not pts:
        return {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0], "size": [0.0, 0.0, 0.0]}
    mn = [min(p[i] for p in pts) for i in range(3)]
    mx = [max(p[i] for p in pts) for i in range(3)]
    return {"min": mn, "max": mx, "size": [mx[i] - mn[i] for i in range(3)]}


def compare(scene_tessellated: Dict[str, Any], scene_from_ifc_: Dict[str, Any],
            tol_volume_rel: float = 0.03, tol_bbox_mm: float = 60.0) -> Dict[str, Any]:
    """按构件（mark 或 mark#part）比对体积；返回差异报告。"""
    def by_mark(scene):
        out: Dict[str, float] = {}
        for n in scene["nodes"]:
            key = n.get("mark") or n["id"]
            out[key] = out.get(key, 0.0) + n["volume_m3"]
        return out

    a, b = by_mark(scene_tessellated), by_mark(scene_from_ifc_)
    rows, problems = [], []
    for k in sorted(set(a) | set(b)):
        va, vb = a.get(k), b.get(k)
        if va is None or vb is None:
            problems.append(f"{k}: 只在一侧出现（tessellated={va} ifc={vb}）")
            continue
        rel = abs(va - vb) / max(va, vb, 1e-9)
        rows.append({"mark": k, "volume_tessellated_m3": round(va, 6),
                     "volume_ifc_m3": round(vb, 6), "rel": round(rel, 5),
                     "ok": rel <= tol_volume_rel})
        if rel > tol_volume_rel:
            problems.append(f"{k}: 体积相对差 {rel:.2%}（tess={va:.6f} ifc={vb:.6f}）")
    sa, sb = scene_tessellated["bbox"]["size"], scene_from_ifc_["bbox"]["size"]
    dmax = max(abs(sa[i] - sb[i]) * 1000.0 for i in range(3))
    if dmax > tol_bbox_mm:
        problems.append(f"整体包围盒差 {dmax:.1f} mm（tess={sa} ifc={sb}）")
    return {"rows": rows, "mismatch": problems, "bbox_delta_mm": round(dmax, 2),
            "tolerances": {"volume_rel": tol_volume_rel, "bbox_mm": tol_bbox_mm}}
