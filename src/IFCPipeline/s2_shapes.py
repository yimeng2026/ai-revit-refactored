# -*- coding: utf-8 -*-
"""s2_shapes.py — 阶段二 §3.2：model.json -> shapes.json（碰撞/算量可用的几何）。

几何全部来自 geomspec.py（与 to_ifc.py 同一真相），本文件只做：
  1) 输出 shapes.json：solids（墙/板/房间/管段）+ clash 载荷（兼容 src/ClashLab/s3_clash.py）；
  2) 可选 --ifc 交叉核对：用 IfcOpenShell 内核重开导出的 IFC，
     把每个构件的三角化体积/包围盒与解析值对比，不一致即报警。
     这是"两条独立几何路径互相对账"，比单看一条路径可信得多。

单位：shapes.json 全程 mm（与语义模型一致）；--ifc 核对时在内部换算 m->mm。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.IFCPipeline.geomspec import build_spec  # noqa: E402

SCHEMA = "ai-revit.shapes/1"


def shapes_document(model: Dict[str, Any], spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    spec = spec or build_spec(model)
    tubes = spec["tubes"]
    clash_pipes = [
        {"id": t["mark"], "system": t["system"], "kind": t["kind"], "a": t["a"], "b": t["b"],
         "dia": 2 * t["radius_mm"], "length_mm": t["length_mm"], "volume_mm3": t["volume_mm3"]}
        for t in tubes
    ]
    solids: List[Dict[str, Any]] = []
    for w in spec["walls"]:
        solids.append({"kind": "wall", "mark": w["mark"], "solid": "box",
                       "center": w["center"],
                       "size_mm": [w["length_mm"], w["thickness_mm"], w["height_mm"]],
                       "angle_rad": w["angle_rad"], "axis": w["axis"],
                       "volume_mm3": w["volume_mm3"], "gross_volume_mm3": w["gross_volume_mm3"],
                       "void_volume_mm3": w["void_volume_mm3"], "material": w["material"],
                       "level": w["level"], "cuts": w["cuts"]})
    for t in tubes:
        solids.append({"kind": t["kind"], "mark": t["mark"],
                       "solid": "cylinder" if t["section"]["shape"] == "circle" else "prism",
                       "a": t["a"], "b": t["b"], "radius_mm": t["radius_mm"],
                       "section": t["section"], "volume_mm3": t["volume_mm3"],
                       "system": t["system"], "level": t["level"]})
    for r in spec["rooms"]:
        solids.append({"kind": "room", "mark": r["mark"], "solid": "prism", "aabb": r["aabb"],
                       "ring": r["ring"], "closed": r["closed"], "volume_mm3": r["volume_mm3"],
                       "footprint_area_mm2": r["footprint_area_mm2"]})
    for s in spec["slabs"]:
        solids.append({"kind": "slab", "mark": s["mark"], "solid": "box", "aabb": s["aabb"],
                       "volume_mm3": s["volume_mm3"], "material": s["material"],
                       "level": s["level"]})
    for w in spec["walls"]:
        for cut in w["cuts"]:
            solids.append({"kind": cut["type"], "mark": cut["mark"], "solid": "box",
                           "center": cut["center"], "angle_rad": w["angle_rad"],
                           "size_mm": [cut["width_mm"], w["thickness_mm"], cut["height_mm"]],
                           "volume_mm3": cut["volume_mm3"], "host_wall": w["mark"],
                           "distFromStart_mm": cut["dist_mm"], "sill_mm": cut["sill_mm"],
                           "family": cut.get("family"), "level": w["level"],
                           "note": "洞口体积=从宿主墙扣除的材料体积"})

    try:
        from src.SemanticLayer import SYSTEMS

        priority = {k: int(v["priority"]) for k, v in SYSTEMS.items()}
    except Exception:
        priority = {}

    out: Dict[str, Any] = {
        "schema": SCHEMA,
        "units": "mm", "up_axis": "Z",
        "generator": "src/IFCPipeline/s2_shapes.py",
        "source_project": model.get("meta", {}).get("name"),
        "semantic_hash": model.get("meta", {}).get("semantic_hash"),
        "project_units": {"semantic_model": "mm", "shapes": "mm", "ifc": "m",
                          "bridge_read": "m", "bridge_write": "mm", "revit_internal": "ft"},
        "counts": dict(spec["counts"]),
        "bbox": spec["bbox"],
        "volume_mm3": dict(spec["volume_mm3"]),
        "mep_systems": sorted({t["system"] for t in tubes if t.get("system")}),
        "solids": solids,
        "walls": spec["walls"], "tubes": tubes, "rooms": spec["rooms"], "slabs": spec["slabs"],
        "clash": {"min_clearance": 150.0, "min_clearance_mm": 150.0,
                  "priority": priority, "pipes": clash_pipes,
                  "note": "字段名与 src/ClashLab/s3_clash.py 的 classify() 输入一致"},
    }
    return out


def check_against_ifc(shapes: Dict[str, Any], ifc_path: str, tol_volume_rel: float = 0.02,
                      tol_size_mm: float = 40.0) -> Dict[str, Any]:
    """Re-open the exported IFC kernel geometry and compare against shapes.json."""
    try:
        import ifcopenshell
        import ifcopenshell.geom
        import numpy
    except Exception as exc:  # pragma: no cover
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}

    f = ifcopenshell.open(str(ifc_path))
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    st.set("reorient-shells", True)

    expected: Dict[str, Dict[str, Any]] = {}
    for s in shapes["solids"]:
        if s["kind"] in ("room", "slab") and "aabb" in s:
            bb = s["aabb"]
            size = [(bb["max"][i] - bb["min"][i]) for i in range(3)]
            axis_aligned = True
        elif s["kind"] == "wall":
            size = list(s["size_mm"])
            axis_aligned = True
        elif s["kind"] in ("door", "window"):
            size = list(s["size_mm"])
            axis_aligned = True
        else:
            import math

            ln = math.dist(s["a"], s["b"])
            sec = s["section"]
            if sec["shape"] == "circle":
                size = [ln, sec["diameter_mm"], sec["diameter_mm"]]
            else:
                size = [ln, sec["width_mm"], sec["height_mm"]]
            d = [abs(s["b"][i] - s["a"][i]) / ln for i in range(3)]
            # 只有严格平行坐标轴的段（两个方向余弦为 0）才能直接比包围盒三边；
            # 重力坡度管（如 P-202）的对角段包围盒天然大于截面尺寸，只核对体积。
            axis_aligned = sum(1 for c in d if c < 1e-9) >= 2
        expected[s["mark"]] = {"volume_mm3": s["volume_mm3"], "size_mm": size,
                               "kind": s["kind"], "axis_aligned": axis_aligned}

    rows, problems, seen = [], [], set()
    classes = ("IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcBeam", "IfcSpace",
               "IfcDuctSegment", "IfcPipeSegment", "IfcCableCarrierSegment")
    for cls in classes:
        for e in f.by_type(cls):
            name = e.Name
            if name not in expected:
                problems.append(f"IFC {cls} {name} 在 shapes.json 中不存在")
                continue
            seen.add(name)
            try:
                g = ifcopenshell.geom.create_shape(st, e).geometry
                verts = numpy.array(g.verts).reshape(-1, 3)
                faces = numpy.array(g.faces).reshape(-1, 3)
                if len(verts) < 4 or len(faces) < 4:
                    raise ValueError(f"内核只给出 {len(verts)} 顶点/{len(faces)} 面")
                signed = float(numpy.sum(numpy.einsum(
                    "ij,ij->i", verts[faces[:, 0]],
                    numpy.cross(verts[faces[:, 1]], verts[faces[:, 2]]))) / 6.0)
                vol = abs(signed) * 1e9
                size = (verts.max(0) - verts.min(0)) * 1000.0
            except Exception as exc:
                problems.append(f"{name}: 几何读取失败 {type(exc).__name__}: {exc}")
                continue
            exp = expected[name]
            rel = abs(vol - exp["volume_mm3"]) / max(abs(exp["volume_mm3"]), 1.0)
            # 包围盒三边是无序的（段可能沿 Y 而不是 X），排序后逐边比
            si = sorted(float(x) for x in size)
            ss = sorted(float(x) for x in exp["size_mm"])
            dize = max(abs(si[i] - ss[i]) for i in range(3))
            row = {"mark": name, "class": cls, "volume_ifc_mm3": round(float(vol), 1),
                   "volume_shapes_mm3": round(float(exp["volume_mm3"]), 1),
                   "rel_volume_error": round(rel, 6),
                   "size_ifc_mm": [round(x, 1) for x in si],
                   "size_shapes_mm": [round(x, 1) for x in ss],
                   "max_size_error_mm": round(dize, 2),
                   "size_checked": exp["axis_aligned"]}
            ok = rel <= tol_volume_rel
            if exp["axis_aligned"]:
                ok = ok and dize <= tol_size_mm
            row["ok"] = bool(ok)
            rows.append(row)
            if not ok:
                problems.append(f"{name} ({cls}) IFC 与解析几何不符: rel_vol={rel:.4f} "
                                f"size_ifc={row['size_ifc_mm']} size_shapes={row['size_shapes_mm']}")
    missing = sorted(set(expected) - seen)
    for m in missing:
        problems.append(f"shapes.json 的 {m} 没有出现在 IFC 里")
    return {"available": True, "checked": len(rows), "tolerances": {"volume_rel": tol_volume_rel,
            "size_mm": tol_size_mm}, "rows": rows, "mismatch": problems}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model", help="model.json（s1_compile.py 输出）")
    ap.add_argument("-o", "--out", default="shapes.json")
    ap.add_argument("--ifc", default=None, help="可选：与已导出的 IFC 做几何交叉核对")
    ap.add_argument("--strict", action="store_true", help="交叉核对不通过则退出码 1")
    ap.add_argument("--tol-volume-rel", type=float, default=0.02)
    ap.add_argument("--tol-size-mm", type=float, default=40.0)
    args = ap.parse_args(argv)

    raw = json.loads(Path(args.model).read_text(encoding="utf-8"))
    model = raw.get("model", raw)
    if "meta" in model:
        model["meta"]["semantic_hash"] = raw.get("semantic_hash")
    shapes = shapes_document(model)
    rc = 0
    if args.ifc:
        chk = check_against_ifc(shapes, args.ifc, args.tol_volume_rel, args.tol_size_mm)
        shapes["ifc_check"] = chk
        if not chk["available"]:
            print(f"[s2] IFC 交叉核对不可用: {chk['reason']}", file=sys.stderr)
            rc = 1 if args.strict else rc
        elif chk["mismatch"]:
            print(f"[s2] IFC 交叉核对：{len(chk['mismatch'])} 处不一致（核对 {chk['checked']} 件）",
                  file=sys.stderr)
            for p in chk["mismatch"][:20]:
                print("   - " + p, file=sys.stderr)
            rc = 1
        else:
            print(f"[s2] IFC 交叉核对通过：{chk['checked']} 个构件体积/尺寸与解析几何一致")
    Path(args.out).write_text(json.dumps(shapes, ensure_ascii=False, indent=1), encoding="utf-8")
    c = shapes["counts"]
    print(f"[s2] shapes -> {args.out}  walls={c['walls']} tubes={c['tubes']} rooms={c['rooms']} "
          f"slabs={c['slabs']} openings={c['openings']}")
    print(f"[s2] bbox_size_mm={[round(v, 1) for v in shapes['bbox'].get('size', [])]} "
          f"碰撞对数={len(shapes['clash']['pipes']) * (len(shapes['clash']['pipes']) - 1) // 2}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
