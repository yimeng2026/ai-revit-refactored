# -*- coding: utf-8 -*-
"""pipeline.py — AI 产物 -> 3D 打印方案（分件、校核、排版、出图、写文件）。

流程（每步都可复核，没有"看起来能打印"）：
    model.json ─▶ Mesh3D.tessellate（mm 图元级几何）
               ─▶ pieces.pieces_for_node（按 1:N 缩放 + 超幅面沿轴**精确**再分）
               ─▶ orient.pick_orientation（候选姿态全部算一遍再选）
               ─▶ analysis.analyze_piece（最小特征 / 水密 / 朝外 / 幅面 / 失稳 / 支撑）
               ─▶ layout.plan_plates（床面排版 + 逐板耗材与工时）
               ─▶ 3MF(逐板) + STL(逐件) + DXF/SVG 图纸 + print_plan.json + HTML 交付页

退出码语义（run_print3d.py）：0 可打印；3 存在 blocker；4 前置条件不满足。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]

from src.IFCPipeline import geomspec  # noqa: E402
from src.Mesh3D import printing as MP, tessellate, writers  # noqa: E402
from src.Print3D import analysis, drawing, layout, orient, pieces, printers  # noqa: E402

PRINTABLE = ("wall", "slab", "door", "window", "duct", "pipe", "tray", "beam")


def build_plan(model: Dict[str, Any], prof: Dict[str, Any],
               include: Sequence[str] = PRINTABLE, prefer: str = "fast",
               segments: int = tessellate.SEGMENTS_CIRCLE) -> Dict[str, Any]:
    scene = tessellate.build_scene(model, segments=segments, unit="mm")
    spec = geomspec.build_spec(model)
    plan_pieces: List[Dict[str, Any]] = []
    for node in scene["nodes"]:
        if node["kind"] not in include:
            continue
        for p in pieces.pieces_for_node(node, prof):
            chosen = orient.pick_orientation(p, prof, prefer=prefer)
            p = orient.apply_orientation(p, chosen["_choice"])      # 姿态落到网格上
            chosen = {k: v for k, v in chosen.items() if k != "_vertices"}
            cons = analysis_estimate(p, prof, chosen)
            rep = analysis.analyze_piece(p, prof, chosen["chosen"])
            item = {
                "label": p["label"], "from": p["from"], "kind": p["kind"], "mark": p["mark"],
                "level": p.get("level"), "material_group": p.get("material_group"),
                "color": p.get("color"), "units": "mm", "scaled": True,
                "print_scale": prof["scale"],
                "bbox": {"min": [round(x, 3) for x in p["bbox"]["min"]],
                         "max": [round(x, 3) for x in p["bbox"]["max"]],
                         "size": [round(x, 3) for x in p["bbox"]["size"]]},
                "bed_footprint_mm": [round(p["bbox"]["size"][0], 3),
                                     round(p["bbox"]["size"][1], 3)],
                "printed_size_mm": [round(x, 3) for x in p["bbox"]["size"]],
                "model_size_mm": [round(x / max(prof["scale"], 1e-9), 3) for x in p["bbox"]["size"]],
                "volume_mm3": round(p["volume_mm3"] / (prof["scale"] ** 3), 3),
                "printed_volume_mm3": round(p["volume_mm3"], 3),
                "surface_mm2": round(p["area_mm2"], 3),
                "triangles": p["triangles"], "watertight": p["manifold"],
                "outward": p["outward"], "degenerate_triangles": p["degenerate"],
                "prim": p["prim"], "vertices": p["vertices"], "indices": p["indices"],
                "orientation_applied": True,
                "orientation": chosen, "consumption": cons, "issues": rep["issues"],
                "blockers": rep["blockers"], "warnings": rep["warnings"],
                "min_feature_mm": rep["min_feature_mm"], "semantic": p.get("semantic", {}),
            }
            plan_pieces.append(item)
    lay = layout.plan_plates(plan_pieces, prof)
    blockers = [b for p in plan_pieces for b in p["blockers"]] + \
               [{"severity": "blocker", "kind": "unplaced",
                 "detail": f"{len(lay['unplaced'])} 件未能排入床面", "fix": "换机型/提高拆分"}] \
               if lay["unplaced"] else [b for p in plan_pieces for b in p["blockers"]]
    for u in lay.get("oversize_z", []):
        blockers.append({"severity": "blocker", "kind": "too_tall",
                         "detail": f"{u['label']}: {u['reason']}", "fix": "沿 Z 再分或换机型"})
    totals = {
        "pieces": len(plan_pieces),
        "printed_volume_mm3": round(sum(p["printed_volume_mm3"] for p in plan_pieces), 1),
        "mass_g": round(sum(p["consumption"]["mass_g"] for p in plan_pieces), 2),
        "est_minutes": round(sum(p["consumption"]["est_minutes"] for p in plan_pieces), 1),
        "watertight_all": all(p["watertight"] for p in plan_pieces),
        "unit": "mm",
        "outward_all": all(p["outward"] for p in plan_pieces),
        "plates": lay["plate_count"],
        "blockers": len(blockers),
        "warnings": sum(len(p["warnings"]) for p in plan_pieces),
    }
    return {"schema": "ai-revit.printplan/1", "profile": prof, "model": model,
            "source": {"project": model.get("meta", {}).get("name"),
                       "semantic_units": "mm", "converter": "src/Print3D/pipeline.py"},
            "model_bbox_mm": spec["bbox"], "stats": totals, "pieces": plan_pieces,
            "layout": lay, "blockers": blockers, "issues": blockers,
            "spec": spec, "scene": scene, "include": list(include), "prefer": prefer}


def analysis_estimate(piece: Dict[str, Any], prof: Dict[str, Any],
                     chosen: Dict[str, Any]) -> Dict[str, Any]:
    sup_mm3 = chosen["chosen"]["support_area_mm2"] * prof["layer_mm"] * 1.6  # 支撑按体积近似
    return orient.consumption({"volume_mm3": piece["volume_mm3"], "area_mm2": piece["area_mm2"]},
                              prof, support_mm3=sup_mm3)


def write_outputs(plan: Dict[str, Any], outdir: str | Path, stem: str = "model",
                  design_scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """落盘：逐板 3MF、逐件 STL、DXF/SVG 图纸、print_plan.json、index.html。

    注意 3MF 的 items 是**该板内局部索引**，并且 transform 已含排版位移与旋转 ——
    切片软件打开就该是一床摆好的件，不需要人工再摆。
    """
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    prof = plan["profile"]
    model = plan["model"]
    nodes = [{"id": p["label"], "label": p["label"], "kind": p["kind"], "mark": p["mark"], "level": p["level"],
              "material": p["material_group"], "color": p["color"] or [0.7, 0.7, 0.7],
              "vertices": p["vertices"], "indices": p["indices"],
              "volume_mm3": p["printed_volume_mm3"], "semantic": p["semantic"]}
             for p in plan["pieces"]]
    scene_print = {"units": "mm", "nodes": nodes, "bbox": {}, "source": plan["source"]}
    files: Dict[str, Any] = {}

    files["stl_parts"] = MP.write_stl_parts(scene_print, out / "stl", prefix=stem)
    idx_of = {p["label"]: i for i, p in enumerate(nodes)}
    plates_out = []
    for plate in plan["layout"]["plates"]:
        sub_nodes, items = [], []
        for pl in plate["placements"]:
            src_node = nodes[idx_of[pl["label"]]]
            sub_nodes.append(src_node)
            items.append({"node_index": len(sub_nodes) - 1,
                          "translate_mm": [pl["x_mm"], pl["y_mm"], 0.0],
                          "rot_z_deg": 0.0})   # 旋转已烘进几何，这里只留纯平移
        sub = {"units": "mm", "nodes": sub_nodes, "source": plan["source"]}
        r = MP.write_3mf(sub, out / f"{stem}_plate{plate['index'] + 1:02d}.3mf", items=items,
                         title=f"{plan['source']['project']} plate {plate['index'] + 1}",
                         metadata={"PrintScale": f"1:{round(1 / prof['scale'])}",
                                   "Printer": prof["printer_name"], "Material": prof["material"],
                                   "LayerHeight": f"{prof['layer_mm']}mm",
                                   "Perimeters": str(prof["perimeters"]),
                                   "Infill": f"{prof['infill']:.0%}",
                                   "Pieces": str(len(items))})
        plates_out.append({"plate": plate["index"], "file": r["files"][0],
                           "objects": r["objects"], "mass_g": plate["mass_g"],
                           "est_minutes": plate["est_minutes"],
                           "utilization": plate["utilization"], "units": r["units"],
                           "stl": [p["label"] for p in plate["placements"]]})
    files["3mf_plates"] = plates_out
    files["3mf_all"] = MP.write_3mf(scene_print, out / f"{stem}_all_pieces.3mf",
                                   title=f"{plan['source']['project']} all pieces (未排版)")

    if plan["spec"]["walls"]:
        files["dxf_plan"] = drawing.write_dxf_plan(model, out / f"{stem}_plan.dxf",
                                                  spec=plan["spec"])
        files["dxf_sections"] = drawing.write_dxf_sections(model, out / f"{stem}_sections.dxf",
                                                          spec=plan["spec"])
        files["svg_plan"] = drawing.write_svg_plan(model, out / f"{stem}_plan.svg", prof,
                                                  plan["blockers"] or plan["issues"],
                                                  spec=plan["spec"])
    files["svg_layout"] = drawing.write_svg_layout(
        plan["layout"]["plates"], out / f"{stem}_layout.svg", prof,
        {p["label"]: p for p in plan["pieces"]})
    files["svg_parts"] = drawing.write_svg_parts(plan["pieces"], out / f"{stem}_parts.svg", prof)

    report = _serializable(plan)
    report["files"] = files
    pj = out / f"{stem}_print_plan.json"
    pj.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    files["print_plan"] = str(pj)

    links = {"打印方案": Path(files["print_plan"]).name}
    for x in files["3mf_plates"]:
        name = Path(x["file"]).name
        links[f"逐板 3MF · {name}"] = name
    links["全部件 3MF"] = Path(files["3mf_all"]["files"][0]).name
    links[f"逐件 STL（{len(files['stl_parts'])} 个）"] = "stl/"
    links["SVG  parts 明细"] = Path(files["svg_parts"]["file"]).name
    links["SVG  床面排版"] = Path(files["svg_layout"]["file"]).name
    for k in ("svg_plan", "dxf_plan", "dxf_sections"):
        if k in files:
            links[{"svg_plan": "SVG 平面图（尺寸标注）", "dxf_plan": "DXF 平面图（1:1 mm）",
                   "dxf_sections": "DXF 立面/剖面"}[k]] = Path(files[k]["file"]).name
    (out / "index.html").write_text(drawing.write_html_package(links), encoding="utf-8")
    files["index_html"] = str(out / "index.html")
    return files


def _serializable(plan: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in plan.items()
           if k not in ("spec", "scene", "model", "issues")}
    out["stats"]["issues_total"] = len(plan.get("blockers", []))
    out["pieces"] = [{k: (v if k not in ("vertices", "indices") else f"<{len(v)} 数值>")
                      for k, v in p.items()} for p in plan["pieces"]]
    return out


def run(src: Path, outdir: Path, printer: str = "bambu_a1", material: str = "PLA",
        scale: str = "1:50", layer_mm: float = 0.2, perimeters: int = 3,
        infill: float = 0.15, nozzle: Optional[float] = None,
        include: Sequence[str] = PRINTABLE, prefer: str = "fast",
        stem: str = "model") -> int:
    from src.IFCPipeline.s1_compile import build_model

    if src.suffix == ".dsl":
        doc = build_model(src.read_text(encoding="utf-8"), source=str(src))
        if doc["counts"]["blockers"]:
            print(f"[print] 语义模型有 {doc['counts']['blockers']} 个 blocker，不出打印件",
                  file=sys.stderr)
            return 4
        model = doc["model"]
    else:
        raw = json.loads(src.read_text(encoding="utf-8"))
        model = raw.get("model", raw)
    prof = printers.profile(printer=printer, material=material, scale=scale,
                           layer_mm=layer_mm, perimeters=perimeters, infill=infill,
                           nozzle=nozzle)
    plan = build_plan(model, prof, include=include, prefer=prefer)
    files = write_outputs(plan, outdir, stem=stem)
    from src.Print3D import cost as _cost
    cost_report = _cost.compute_cost(plan)
    (Path(outdir) / f"{stem}_cost_report.json").write_text(
        json.dumps(cost_report, ensure_ascii=False, indent=1), encoding="utf-8")
    files["cost_report"] = str(Path(outdir) / f"{stem}_cost_report.json")
    st = plan["stats"]
    print(f"[print] 比例 1:{round(1 / prof['scale'])} 机型 {prof['printer_name']} "
          f"材料 {prof['material']}")
    print(f"[print] 打印件 {st['pieces']} 个 / 床 {st['plates']} 张 / "
          f"耗材 {st['mass_g']} g / 预估 {st['est_minutes'] / 60:.1f} h")
    print(f"[print] 水密={st['watertight_all']} 朝外={st['outward_all']} "
          f"blocker={st['blockers']} warn={st['warnings']}")
    bd = cost_report["breakdown_cny"]
    print(f"[print] 估算成本 {cost_report['currency']} {bd['total']} "
          f"(材料 {bd['material']} + 能耗 {bd['energy']} + 机器 {bd['machine']} "
          f"+ 人工 {bd['labor']} + 失败缓冲 {bd['failure_buffer']} + 加价 {bd['markup']}) "
          f"-> {Path(files['cost_report']).name}")
    for b in plan["blockers"][:8]:
        print(f"   ⛔ {b['kind']}: {b['detail']}", file=sys.stderr)
    print(f"[print] 输出 -> {outdir}（{len(files)} 类文件，index.html 是交付页）")
    return 3 if plan["blockers"] else 0
