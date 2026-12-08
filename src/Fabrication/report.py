# -*- coding: utf-8 -*-
"""加工清单落盘：JSON + CSV（Excel）+ A4 SVG（车间下料单）。零新增依赖。"""

from __future__ import annotations

import csv
import html
import json
from datetime import date
from pathlib import Path
from typing import Any, List

A4 = (210.0, 297.0)
MARGIN = 12.0


def write_json(cl: dict, path: str | Path) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cl, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"file": str(p), "bytes": p.stat().st_size}


def write_csv(cl: dict, path: str | Path) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    cols = ["净料编号", "宿主墙", "楼层", "材料", "块序号",
            "长_mm", "厚_mm", "高_mm", "体积_m3", "中心X_mm", "中心Y_mm", "中心Z_mm"]
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for x in cl["pieces"]:
            c = x["center_mm"]
            w.writerow([x["mark"], x["host_wall"], x["level"] or "", x["material"] or "",
                        x["piece_index"], x["cut_length_mm"], x["cut_thickness_mm"],
                        x["cut_height_mm"], round(x["volume_mm3"] / 1e9, 6),
                        c[0], c[1], c[2]])
    return {"file": str(p), "bytes": p.stat().st_size, "rows": len(cl["pieces"])}


def write_svg(cl: dict, path: str | Path) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    w, h = A4
    body: List[str] = []
    y = h - MARGIN - 6.0

    def txt(x: float, yy: float, s: str, size: float = 3.0, weight: str = "400",
            color: str = "#111", anchor: str = "start") -> None:
        body.append(f'<text x="{x:.2f}" y="{yy:.2f}" font-size="{size}" font-weight="{weight}" '
                    f'fill="{color}" text-anchor="{anchor}" '
                    f'font-family="ui-sans-serif,system-ui,sans-serif">{html.escape(str(s))}</text>')

    def line(x1: float, y1: float, x2: float, y2: float, c: str = "#333", wd: float = 0.3) -> None:
        body.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                    f'stroke="{c}" stroke-width="{wd}"/>')

    r = cl["reconciliation"]
    txt(MARGIN, y, "AI Revit · 构件加工清单（1:1 净料）", 6.0, "600")
    y -= 6.0
    txt(MARGIN, y, f"项目：{cl.get('source_project') or '—'}    日期：{date.today().isoformat()}    "
                   f"净料 {r['total_pieces']} 块 / {r['total_volume_m3']} m³", 3.0, color="#555")
    y -= 3.0
    txt(MARGIN, y, cl["basis"]["note"], 2.6, color="#999")
    y -= 7.0

    txt(MARGIN, y, f"下料明细（{r['status']}）", 4.0, "600",
        "#2e7d32" if r["status"] == "PASS" else "#c0392b")
    y -= 2.0
    line(MARGIN, y, w - MARGIN, y)
    y -= 4.5
    heads = [(MARGIN, "编号"), (MARGIN + 30, "材料"), (MARGIN + 64, "长×厚×高 mm"),
             (w - MARGIN - 22, "m³")]
    for x, s in heads:
        txt(x, y, s, 2.9, "600")
    y -= 4.0
    line(MARGIN, y + 1.2, w - MARGIN, y + 1.2, "#999", 0.2)
    y -= 2.0
    for piece in cl["pieces"]:
        txt(MARGIN, y, piece["mark"], 2.7)
        txt(MARGIN + 30, y, piece["material"] or "—", 2.7)
        txt(MARGIN + 64, y, f'{piece["cut_length_mm"]:.0f}×{piece["cut_thickness_mm"]:.0f}×{piece["cut_height_mm"]:.0f}', 2.7)
        txt(w - MARGIN, y, f'{piece["volume_mm3"] / 1e9:.3f}', 2.7, anchor="end")
        y -= 3.9
        if y < 24:
            txt(MARGIN, y, "… 余略，完整清单见 CSV", 2.7, color="#999")
            break

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
           f'viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="#fff"/>'
           f'<rect x="{MARGIN-6}" y="{MARGIN-6}" width="{w-2*(MARGIN-6)}" '
           f'height="{h-2*(MARGIN-6)}" fill="none" stroke="#333" stroke-width="0.5"/>'
           + "".join(body) + "</svg>")
    p.write_text(svg, encoding="utf-8")
    return {"file": str(p), "bytes": p.stat().st_size}
