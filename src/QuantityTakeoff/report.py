# -*- coding: utf-8 -*-
"""report.py — 算量结果落盘：机读 JSON + Excel 可开 CSV + A4 可打印清单 SVG。

零新增依赖。CSV 用 UTF-8 BOM（Excel 直接双击不乱码）；
SVG 是 A4 纵向、图框 + 汇总表 + 分部分项明细 + 对账栏，可直接打印/导 PDF。
"""

from __future__ import annotations

import csv
import html
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List

A4 = (210.0, 297.0)
MARGIN = 12.0


def write_json(takeoff: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(takeoff, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"file": str(p), "bytes": p.stat().st_size}


def write_csv(takeoff: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    """逐件工程量清单，UTF-8 BOM，Excel 可直接打开。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    cols = ["分部编码", "分部", "构件编号", "类型", "材料", "楼层", "系统",
            "数量", "长度_m", "面积_m2", "体积_m3", "密度_kg_m3", "重量_kg", "重量状态"]
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for it in takeoff["items"]:
            w.writerow([it["category_code"], it["category"], it["mark"] or "", it["kind"],
                        it["material"] or "", it["level"] or "", it["system"] or "",
                        it["quantity"], it["length_m"] or "", it["area_m2"] or "",
                        it["volume_m3"], it["density_kg_m3"] or "",
                        it["mass_kg"] if it["mass_kg"] is not None else "",
                        it["mass_status"]])
    return {"file": str(p), "bytes": p.stat().st_size, "rows": len(takeoff["items"])}


def _fmt(v: Any, nd: int = 2) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.{nd}f}"
    return str(v)


def write_svg(takeoff: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    """A4 纵向工程量清单（汇总 + 分部分项 + 对账），可直接打印。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    w, h = A4
    body: List[str] = []
    y = h - MARGIN - 6.0

    def txt(x: float, yy: float, s: str, size: float = 3.0, weight: str = "400",
            color: str = "#111", anchor: str = "start") -> None:
        esc = html.escape(str(s))
        body.append(f'<text x="{x:.2f}" y="{yy:.2f}" font-size="{size}" '
                    f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}" '
                    f'font-family="ui-sans-serif,system-ui,sans-serif">{esc}</text>')

    def line(x1: float, y1: float, x2: float, y2: float, color: str = "#333",
             width: float = 0.3) -> None:
        body.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                    f'stroke="{color}" stroke-width="{width}"/>')

    txt(MARGIN, y, "AI Revit · 工程量清单（BOQ）", 6.0, "600")
    y -= 6.0
    txt(MARGIN, y, f"项目：{takeoff.get('source_project') or '—'}    "
                   f"出图日期：{date.today().isoformat()}    "
                   f"口径：{takeoff['basis']['units']}", 3.0, color="#555")
    y -= 3.0
    txt(MARGIN, y, takeoff["basis"]["scope"], 2.6, color="#999")
    y -= 8.0

    # ---- 专业分部汇总表 ----
    txt(MARGIN, y, "一、分部分项汇总", 4.0, "600")
    y -= 2.0
    cols = [(MARGIN, "分部", 0.0), (MARGIN + 16, "项目数", 1.0),
            (MARGIN + 34, "体积 m³", 1.0), (MARGIN + 58, "重量 kg", 1.0),
            (MARGIN + 84, "长度 m", 1.0), (MARGIN + 108, "面积 m²", 1.0)]
    line(MARGIN, y, w - MARGIN, y)
    y -= 4.5
    for b in takeoff["by_category"]:
        vals = [b.get("category", ""), str(b["quantity"]), _fmt(b["volume_m3"], 3),
                _fmt(b["mass_kg"], 1), _fmt(b["length_m"], 2), _fmt(b["area_m2"], 2)]
        for (cx, _, anchor), v in zip(cols, vals):
            txt(cx, y, v, 3.0, anchor="end" if anchor else "start")
        y -= 4.2
        if y < 40:
            break
    line(MARGIN, y + 1.5, w - MARGIN, y + 1.5, "#999", 0.2)
    y -= 10.0

    # ---- 按材料汇总 ----
    txt(MARGIN, y, "二、按材料汇总", 4.0, "600")
    y -= 2.0
    line(MARGIN, y, w - MARGIN, y)
    y -= 4.5
    for b in takeoff["by_material"]:
        if b["volume_m3"] == 0:
            continue
        txt(MARGIN, y, b["key"], 3.0)
        txt(MARGIN + 70, y, f'体积 {_fmt(b["volume_m3"], 3)} m³', 3.0, anchor="end")
        txt(w - MARGIN, y, f'重量 {_fmt(b["mass_kg"], 1)} kg', 3.0, anchor="end")
        y -= 4.2
        if y < 40:
            break
    y -= 8.0

    # ---- 对账 ----
    rec = takeoff["reconciliation"]
    txt(MARGIN, y, f'三、几何对账：{rec["status"]}', 4.0, "600",
        "#2e7d32" if rec["status"] == "PASS" else "#c0392b")
    y -= 2.0
    for r in rec["rows"]:
        txt(MARGIN, y, f'[{r["status"]}] {r["name"]}', 2.8,
            color="#2e7d32" if r["status"] == "PASS" else "#555")
        if r.get("takeoff_m3") is not None:
            txt(w - MARGIN, y, f'{r["takeoff_m3"]} m³', 2.8, anchor="end")
        y -= 3.8

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
           f'viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="#fff"/>'
           f'<rect x="{MARGIN - 6}" y="{MARGIN - 6}" width="{w - 2 * (MARGIN - 6)}" '
           f'height="{h - 2 * (MARGIN - 6)}" fill="none" stroke="#333" stroke-width="0.5"/>'
           + "".join(body) + "</svg>")
    p.write_text(svg, encoding="utf-8")
    return {"file": str(p), "bytes": p.stat().st_size}
