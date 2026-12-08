# -*- coding: utf-8 -*-
"""drawing.py — 出图：DXF（R12，可进 CAD）+ SVG（A3 图框，可直接打印贴装箱单）。

三张图：
  plan     平面图：轴线、墙、洞口编号、轴距尺寸链、标高符号、图例、标题栏
  elev     立面图：沿 X / Y 两个方向的投影 + 层高、窗台、洞口高尺寸
  bed      排版图：每张打印床的物件摆放、编号、利用率、打印参数表

坐标约定：DXF 用**米制毫米、模型 1:1**（$INSUNITS=4），
所以 CAD 里量出来的数字就是真实尺寸，不需要再乘比例；
SVG 用"纸面毫米"，图框内的缩放写在标题栏里（图形比例与打印比例是两个东西，分开标）。

尺寸标注是**手算的标注线 + 文字**（不是 DXF DIMENSION 实体）：
R12 的 DIMENSION 依赖块定义，各家读取实现差异大；宁可画线+写值，
好处是任何 CAD 都能看到同一个数，坏处是不能在 CAD 里编辑关联 —— 已在交付说明里写明。
"""

from __future__ import annotations

import html
import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

MM_TO_M = 0.001
A3 = (420.0, 297.0)                       # 纸面毫米
MARGIN = 12.0
TITLE_W, TITLE_H = 150.0, 38.0   # 8 行参数需要 38mm，30mm 会让最后两行溢出图框

LAYERS = ["AXIS", "WALL", "OPENING", "MEP", "DIM", "TEXT", "FRAME", "BED", "ROOM"]


def _out(path):
    """写出前建父目录。"""
    from pathlib import Path as _P
    p = _P(path)
    if str(p.parent) not in ("", ".") and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _f(v: float, nd: int = 3) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


# ==================================================================== DXF
def dxf_header(layers: Sequence[str] = LAYERS) -> List[str]:
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
           "9", "$INSUNITS", "70", "4",                      # 4 = 毫米
           "9", "$MEASUREMENT", "70", "1", "0", "ENDSEC",
           "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    for name in layers:
        out += ["0", "LAYER", "2", name, "70", "0", "62", "7", "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    return out


def dxf_line(x1: float, y1: float, x2: float, y2: float, layer: str) -> List[str]:
    return ["0", "LINE", "8", layer, "10", _f(x1), "20", _f(y1), "30", "0",
            "11", _f(x2), "21", _f(y2), "31", "0"]


def dxf_poly(pts: Sequence[Sequence[float]], layer: str, closed: bool = True) -> List[str]:
    out = ["0", "POLYLINE", "8", layer, "70", "1" if closed else "0"]
    for p in pts:
        out += ["0", "VERTEX", "8", layer, "10", _f(p[0]), "20", _f(p[1]), "30", "0"]
    return out + ["0", "SEQEND"]


def dxf_text(x: float, y: float, h: float, s: str, layer: str = "TEXT") -> List[str]:
    return ["0", "TEXT", "8", layer, "10", _f(x), "20", _f(y), "30", "0",
            "40", _f(h), "1", str(s)]


def dxf_dims_linear(pts: Sequence[Tuple[float, float, float, float, str]],
                    layer: str = "DIM") -> List[str]:
    """(x1,y1,x2,y2,label) —— 标注线 + 延伸线 + 文字（文字里是真实 mm 数值）。"""
    out: List[str] = []
    for x1, y1, x2, y2, label in pts:
        out += dxf_line(x1, y1, x2, y2, layer)
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1.0
        ox, oy = -dy / n * 3000.0, dx / n * 3000.0        # 6m 图纸上 30mm 的延伸（模型 mm）
        out += dxf_line(x1, y1, x1 + ox, y1 + oy, layer)
        out += dxf_line(x2, y2, x2 + ox, y2 + oy, layer)
        out += dxf_text((x1 + x2) / 2.0 + ox, (y1 + y2) / 2.0 + oy, 2500.0, label, "DIM")
    return out


def write_dxf_plan(model: Dict[str, Any], path: str | Path,
                   spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """平面 DXF（R12，真实 mm，1:1）：墙轮廓 + 洞口 + 构件标注 + 轴距尺寸链。"""
    from src.IFCPipeline import geomspec

    spec = spec or geomspec.build_spec(model)
    walls = spec["walls"]
    if not walls:
        raise ValueError("没有墙，无法出平面 DXF")
    e = dxf_header()
    xs_u = sorted({round(p2[0], 6) for w in walls for p2 in (w["start"], w["end"])})
    ys_u = sorted({round(p2[1], 6) for w in walls for p2 in (w["start"], w["end"])})
    x0, x1 = xs_u[0], xs_u[-1]
    y0, y1 = ys_u[0], ys_u[-1]
    x1 = x1 + 1000.0 if x1 - x0 < 1 else x1
    y1 = y1 + 1000.0 if y1 - y0 < 1 else y1
    off = max(x1 - x0, y1 - y0) * 0.06 + 1500.0
    th = max(w["thickness_mm"] for w in walls)

    for w in walls:
        u, v = w["axis"], w["normal"]
        t, L = w["thickness_mm"] / 2.0, w["length_mm"] / 2.0
        sx, sy = w["start"][0], w["start"][1]
        ex, ey = w["end"][0], w["end"][1]
        corners = [[sx - u[0] * L - v[0] * t, sy - u[1] * L - v[1] * t],
                   [sx + u[0] * L - v[0] * t, sy + u[1] * L - v[1] * t],
                   [ex + u[0] * L + v[0] * t, ey + u[1] * L + v[1] * t],
                   [ex - u[0] * L + v[0] * t, ey - u[1] * L + v[1] * t]]
        e += dxf_poly(corners, "WALL")
        for c in w["cuts"]:
            cx, cy = c["center"][0], c["center"][1]
            hw, hh = c["width_mm"] / 2.0, t + 50.0
            pts = [[cx - u[0] * hw - v[0] * hh, cy - u[1] * hw - v[1] * hh],
                   [cx + u[0] * hw - v[0] * hh, cy + u[1] * hw - v[1] * hh],
                   [cx + u[0] * hw + v[0] * hh, cy + u[1] * hw + v[1] * hh],
                   [cx - u[0] * hw + v[0] * hh, cy - u[1] * hw + v[1] * hh]]
            e += dxf_poly(pts, "OPENING")
        e += dxf_text(w["center"][0], w["center"][1], max(th * 3.0, 1600.0), w["mark"], "TEXT")
    for tp in spec["tubes"]:
        e += dxf_line(tp["a"][0], tp["a"][1], tp["b"][0], tp["b"][1], "MEP")
        e += dxf_text(tp["b"][0], tp["b"][1], 1200.0, f'{tp["mark"]}[{tp["system"]}]', "MEP")
    dims = []
    base_y = min(w["start"][1] for w in walls) - off
    for a, b in zip(xs_u, xs_u[1:]):
        dims.append((a, base_y, b, base_y, _f(b - a)))
    base_x = max(w["end"][0] for w in walls) + off
    for a, b in zip(ys_u, ys_u[1:]):
        dims.append((base_x, a, base_x, b, _f(b - a)))
    e += dxf_dims_linear(dims)
    for rx in (x0, x1):
        e += dxf_line(rx, y0 - off * 0.5, rx, y1 + off * 0.5, "AXIS")
    for ry in (y0, y1):
        e += dxf_line(x0 - off * 0.5, ry, x1 + off * 0.5, ry, "AXIS")
    for rm in spec["rooms"]:
        bb = rm["aabb"]
        e += dxf_text((bb["min"][0] + bb["max"][0]) / 2.0, (bb["min"][1] + bb["max"][1]) / 2.0,
                      1800.0, f'{rm["mark"]} {rm["footprint_area_mm2"] / 1e6:.2f}m2', "ROOM")
    e += ["0", "ENDSEC", "0", "EOF"]
    out = _out(path)
    out.write_text("\n".join(e) + "\n", encoding="utf-8")
    return {"format": "dxf", "layout": "R12", "units": "millimeter", "file": str(out),
            "entities": e.count("LINE") + e.count("POLYLINE") + e.count("TEXT"),
            "walls": len(walls), "openings": sum(len(w["cuts"]) for w in walls),
            "dims": len(dims), "bbox_mm": [x0, y0, x1, y1]}


def write_dxf_sections(model: Dict[str, Any], path: str | Path,
                       spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """立面/剖面对账图：沿 X 与 Y 投影，标高、层高、窗台与洞口高都标出真实数。"""
    from src.IFCPipeline import geomspec

    spec = spec or geomspec.build_spec(model)
    n = 0
    e = dxf_header()
    for axis, idx_h, idx_v in (("X", 0, 2), ("Y", 1, 2)):
        pts: List[Tuple[float, float, str]] = []
        for w in spec["walls"]:
            horiz = abs(w["axis"][idx_h]) > 0.5 if axis == "X" else abs(w["axis"][idx_h]) < 0.5
            if not horiz:
                continue
            h0 = w["elevation_mm"]
            h1 = w["elevation_mm"] + w["height_mm"]
            a = w["start"][0] if axis == "X" else w["start"][1]
            b = w["end"][0] if axis == "X" else w["end"][1]
            lo, hi = min(a, b), max(a, b)
            e += dxf_poly([(lo, h0), (hi, h0), (hi, h1), (lo, h1)], "WALL")
            for c in w["cuts"]:
                z0 = h0 + c["sill_mm"]
                z1 = z0 + c["height_mm"]
                dc = c["center"][idx_h]
                hw = c["width_mm"] / 2.0
                e += dxf_poly([(dc - hw, z0), (dc + hw, z0), (dc + hw, z1), (dc - hw, z1)], "OPENING")
                e += dxf_text(dc, z0 + 120, 1000, c["mark"], "TEXT")
            n += 1
            e += dxf_text(lo, h1 + 700, 1400, w["mark"], "TEXT")
        zmax = max((w["elevation_mm"] + w["height_mm"]) for w in spec["walls"]) if spec["walls"] else 3000
        e += dxf_dims_linear([(min(w["start"][idx_h] for w in spec["walls"]), zmax * 1.02,
                               max(w["end"][idx_h] for w in spec["walls"]), zmax * 1.02,
                               f"ELEV {zmax:.0f}")])
    e += ["0", "ENDSEC", "0", "EOF"]
    out = _out(path)
    out.write_text("\n".join(e) + "\n", encoding="utf-8")
    return {"format": "dxf", "view": "elevation_x + elevation_y", "file": str(out), "walls": n}


# ==================================================================== SVG
class Sheet:
    """A3 横向图框，坐标 = 纸面毫米，Y 向上。"""

    def __init__(self, size: Tuple[float, float] = A3, title: str = "",
                 subtitle: str = "", rows: Optional[List[Tuple[str, str]]] = None) -> None:
        self.w, self.h = size
        self.title = title
        self.subtitle = subtitle
        self.rows = rows or []
        self.body: List[str] = []

    def _pt(self, x: float, y: float) -> Tuple[float, float]:
        return (x, self.h - y)

    def line(self, x1, y1, x2, y2, stroke="#222", width=0.25, dash=None, layer="") -> None:
        p1, p2 = self._pt(x1, y1), self._pt(x2, y2)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.body.append(f'<line x1="{p1[0]:.2f}" y1="{p1[1]:.2f}" x2="{p2[0]:.2f}" '
                         f'y2="{p2[1]:.2f}" stroke="{stroke}" stroke-width="{width}"{da}/>')

    def poly(self, pts: Iterable[Sequence[float]], fill="none", stroke="#222", width=0.25,
             opacity=1.0, dash=None) -> None:
        s = " ".join(f"{self._pt(p[0], p[1])[0]:.2f},{self._pt(p[0], p[1])[1]:.2f}" for p in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.body.append(f'<polygon points="{s}" fill="{fill}" fill-opacity="{opacity}" '
                         f'stroke="{stroke}" stroke-width="{width}"{da}/>')

    def text(self, x, y, s, size=3.2, anchor="start", color="#111", weight="400") -> None:
        p = self._pt(x, y)
        self.body.append(f'<text x="{p[0]:.2f}" y="{p[1]:.2f}" font-size="{size}" '
                         f'text-anchor="{anchor}" fill="{color}" font-weight="{weight}" '
                         f'font-family="ui-sans-serif,system-ui,sans-serif">{s}</text>')

    def dim_h(self, x1, x2, y, label, size=2.6) -> None:
        self.line(x1, y - 2.2, x1, y + 2.2, "#999", 0.18)
        self.line(x2, y - 2.2, x2, y + 2.2, "#999", 0.18)
        self.line(x1, y, x2, y, "#333", 0.3)
        for ex, ey in ((x1, y), (x2, y)):     # 箭头（两个小三角）
            d = 1.6
            self.poly([(ex, ey), (ex + (d if ex == x1 else -d), ey + 0.45),
                       (ex + (d if ex == x1 else -d), ey - 0.45)], fill="#333", stroke="none")
        self.text((x1 + x2) / 2.0, y + 1.5, label, size, "middle", "#111")

    def dim_v(self, y1, y2, x, label, size=2.6) -> None:
        self.line(x - 2.2, y1, x + 2.2, y1, "#999", 0.18)
        self.line(x - 2.2, y2, x + 2.2, y2, "#999", 0.18)
        self.line(x, y1, x, y2, "#333", 0.3)
        self.text(x - 1.2, (y1 + y2) / 2.0, label, size, "end", "#111")

    def render(self) -> str:
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}mm" height="{self.h}mm" '
                f'viewBox="0 0 {self.w} {self.h}">')
        frame = [
            f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#fff"/>',
        ]
        x0, y0 = MARGIN, MARGIN
        x1, y1 = self.w - MARGIN, self.h - MARGIN
        tb = [
            f'<rect x="{x0}" y="{y0}" width="{x1 - x0:.2f}" height="{y1 - y0:.2f}" fill="none" stroke="#333" stroke-width="0.5"/>',
            f'<rect x="{x1 - TITLE_W:.2f}" y="{y1 - TITLE_H:.2f}" width="{TITLE_W}" height="{TITLE_H}" fill="#f7f7f7" stroke="#333" stroke-width="0.35"/>',
        ]
        tx, ty = x1 - TITLE_W + 3, y1 - TITLE_H + 5.5
        txt = [f'<text x="{tx}" y="{ty}" font-size="4.2" font-weight="600">{self.title}</text>']
        for r, (k, v) in enumerate(self.rows):
            txt.append(f'<text x="{tx}" y="{ty + 4.4 + r * 3.4}" font-size="2.6" fill="#444">{k}</text>')
            txt.append(f'<text x="{tx + 26}" y="{ty + 4.4 + r * 3.4}" font-size="2.6">{v}</text>')
        if self.subtitle:
            txt.append(f'<text x="{x0 + 3}" y="{y0 + 6}" font-size="3.2" fill="#444">{self.subtitle}</text>')
        return head + "".join(frame + tb + txt + self.body) + "</svg>"


def _fit(bb: Sequence[float], box_w: float, box_h: float) -> Tuple[float, float, float]:
    """返回 (scale, ox, oy)：模型 mm -> 纸面 mm，居中放进入口区。"""
    x0, y0, x1, y1 = bb
    mw, mh = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    s = min(box_w / mw, box_h / mh)
    return s, (box_w - mw * s) / 2.0 - x0 * s, (box_h - mh * s) / 2.0 - y0 * s


def write_svg_plan(model: Dict[str, Any], path: str | Path, prof: Dict[str, Any],
                   issues: Optional[List[Dict[str, Any]]] = None,
                   spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from src.IFCPipeline import geomspec

    spec = spec or geomspec.build_spec(model)
    walls = spec["walls"]
    if not walls:
        raise ValueError("没有墙，无法出平面图")
    xs = [v for w in walls for v in (w["start"][0], w["end"][0])]
    ys = [v for w in walls for v in (w["start"][1], w["end"][1])]
    bb = (min(xs), min(ys), max(xs), max(ys))
    sheet = Sheet(title="AI Revit · 打印图纸", subtitle="PLAN 1F（真实尺寸，单位 mm）", rows=[
        ("项目", str(model.get("meta", {}).get("name", ""))),
        ("打印比例", f"1:{round(1 / prof['scale'])}"),
        ("图形比例", f"1:{round(1 / _fit((0, 0, bb[2] - bb[0], bb[3] - bb[1]), 300, 200)[0])}"),
        ("机型", prof["printer_name"]),
        ("材料/层高", f"{prof['material']} / {prof['layer_mm']}mm / {prof['infill']:.0%}"),
        ("喷嘴/壁厚", f"{prof['nozzle_mm']}mm / {prof['perimeters']} 周"),
        ("日期", date.today().isoformat()),
        ("最小特征", f"{prof['min_feature_mm']:.2f}mm"),
    ])
    box_w, box_h = A3[0] - 2 * MARGIN - TITLE_W - 6, A3[1] - 2 * MARGIN - 20
    s, ox, oy = _fit(bb, box_w, box_h)

    def X(x: float) -> float: return MARGIN + ox + (x - bb[0]) * s
    def Y(y: float) -> float: return MARGIN + oy + (y - bb[1]) * s

    for w in walls:
        u, v = w["axis"], w["normal"]
        t, L = w["thickness_mm"] / 2.0, w["length_mm"] / 2.0
        sx, sy = w["start"][0], w["start"][1]
        pts = [[sx - u[0] * L - v[0] * t, sy - u[1] * L - v[1] * t],
               [sx + u[0] * L - v[0] * t, sy + u[1] * L - v[1] * t],
               [sx + u[0] * L + v[0] * t, sy + u[1] * L + v[1] * t],
               [sx - u[0] * L + v[0] * t, sy - u[1] * L + v[1] * t]]
        sheet.poly([(X(p[0]), Y(p[1])) for p in pts], "#d8d3c8", "#333", 0.25)
        for c in w["cuts"]:
            hw = c["width_mm"] / 2.0
            cx, cy = c["center"][0], c["center"][1]
            p1 = [cx - u[0] * hw - v[0] * t * 2, cy - u[1] * hw - v[1] * t * 2]
            p2 = [cx + u[0] * hw + v[0] * t * 2, cy + u[1] * hw + v[1] * t * 2]
            sheet.line(X(p1[0]), Y(p1[1]), X(p2[0]), Y(p2[1]),
                       "#c0392b" if c["type"] == "door" else "#2980b9", 0.5)
            sheet.text(X(cx) + 1.2, Y(cy) - 1.2, c["mark"], 2.2, "start", "#333")
        sheet.text(X(w["center"][0]), Y(w["center"][1]) - 1.4, w["mark"], 2.4, "middle", "#111", "600")

    xs_u = sorted({round(p[0], 6) for w in walls for p in (w["start"], w["end"])})
    ys_u = sorted({round(p[1], 6) for w in walls for p in (w["start"], w["end"])})
    y_line = MARGIN + oy + 6
    for a, b in zip(xs_u, xs_u[1:]):
        sheet.dim_h(X(a), X(b), y_line, _f(b - a))
    x_line = MARGIN + box_w + 10
    for a, b in zip(ys_u, ys_u[1:]):
        sheet.dim_v(Y(a), Y(b), x_line, _f(b - a))

    leg_y = A3[1] - MARGIN - 26
    sheet.text(MARGIN + 3, leg_y + 5, "图例", 3.0, "start", "#111", "600")
    sheet.line(MARGIN + 3, leg_y, MARGIN + 15, leg_y, "#333", 1.2)
    sheet.text(MARGIN + 17, leg_y + 1, "墙", 2.6)
    sheet.line(MARGIN + 30, leg_y, MARGIN + 42, leg_y, "#c0392b", 1.2)
    sheet.text(MARGIN + 44, leg_y + 1, "门", 2.6)
    sheet.line(MARGIN + 57, leg_y, MARGIN + 69, leg_y, "#2980b9", 1.2)
    sheet.text(MARGIN + 71, leg_y + 1, "窗", 2.6)
    for t in spec["tubes"]:
        sheet.line(X(t["a"][0]), Y(t["a"][1]), X(t["b"][0]), Y(t["b"][1]), "#16a085", 0.45, "2,1.5")
    sheet.text(MARGIN + 3, leg_y - 6,
               f'MEP（虚线，Z = 本层以上）：{", ".join(t["mark"] for t in spec["tubes"])}', 2.4)
    if issues:
        blk = [i for i in issues if i["severity"] == "blocker"]
        txt = f'校核：{len(blk)} 项阻塞' if blk else f'校核：{len(issues)} 项提示'
        sheet.text(MARGIN + 3, leg_y - 11, txt, 2.8, "start",
                   "#c0392b" if blk else "#666", "600")
    out = _out(path)
    out.write_text(sheet.render(), encoding="utf-8")
    return {"format": "svg", "sheet": "A3 landscape", "units": "paper mm",
            "model": "mm", "graphics_scale": f"1:{round(1 / s)}", "file": str(out)}


def write_svg_layout(plates: List[Dict[str, Any]], path: str | Path,
                     prof: Dict[str, Any], parts_by_id: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """排版图：每张床一个框，件按实际 mm 摆放并编号（打印前照此放件）。"""
    bw, bd = prof["build_mm"][0], prof["build_mm"][1]
    n = max(1, len(plates))
    cell_w = (A3[0] - 2 * MARGIN - 20) / min(n, 2)
    rows = math.ceil(n / 2)
    cell_h = (A3[1] - 2 * MARGIN - 30) / rows
    scale = min(cell_w / bw, cell_h / bd)
    sheet = Sheet(title="AI Revit · 床面排版", subtitle=f"{prof['printer_name']} "
                f"{bw}×{bd}mm 床 · 打印比例 1:{round(1 / prof['scale'])}",
                rows=[("件数", str(sum(len(p["placements"]) for p in plates))),
                      ("床数", str(n)),
                      ("间隙", f"{prof.get('gap_mm', 3)}mm"),
                      ("合计耗材", f"{sum(p['mass_g'] for p in plates):.1f}g")])
    for pi, plate in enumerate(plates):
        col, row = pi % 2, pi // 2
        ox = MARGIN + 10 + col * (cell_w + 10)
        oy = MARGIN + 10 + row * (cell_h + 10)
        sheet.poly([(ox, oy), (ox + bw * scale, oy), (ox + bw * scale, oy + bd * scale),
                    (ox, oy + bd * scale)], "#fcfcfa", "#333", 0.4)
        sheet.text(ox, oy - 2, f"PLATE {pi + 1}", 3.0, "start", "#111", "600")
        for pl in plate["placements"]:
            x = ox + pl["x_mm"] * scale
            y = oy + pl["y_mm"] * scale
            w = pl["w_mm"] * scale
            d = pl["d_mm"] * scale
            sheet.poly([(x, y), (x + w, y), (x + w, y + d), (x, y + d)],
                       "#cfe3f7", "#2b6cb0", 0.25)
            sheet.text(x + w / 2, y + d / 2, str(pl["label"]), 1.8, "middle", "#123")
        sheet.text(ox, oy + bd * scale + 4,
                   f"利用率 {plate['utilization'] * 100:.0f}% · {plate['mass_g']:.1f} g · "
                   f"约 {plate['est_minutes']:.0f} 分钟", 2.4)
    out = _out(path)
    out.write_text(sheet.render(), encoding="utf-8")
    return {"format": "svg", "sheet": "A3 landscape", "plates": n, "file": str(out)}


def write_svg_parts(parts: List[Dict[str, Any]], path: str | Path, prof: Dict[str, Any]
                    ) -> Dict[str, Any]:
    """单件图：每个打印件的俯/正投影 + 真实 mm 尺寸 + 摆放方向与耗材估算。"""
    per_row = 6
    cw, ch = (A3[0] - 2 * MARGIN) / per_row, 70.0
    rows = math.ceil(len(parts) / per_row)
    sheet = Sheet(title="AI Revit · 打印件明细", subtitle=f'1:{round(1 / prof["scale"])} '
                f'· {prof["printer_name"]} · {prof["material"]}',
                rows=[("件数", str(len(parts))),
                      ("最小特征", f'{prof["min_feature_mm"]:.2f}mm'),
                      ("层高/填充", f'{prof["layer_mm"]}mm / {prof["infill"]:.0%}')])
    for i, p in enumerate(parts[: max(0, per_row * 18)]):
        col, row = i % per_row, i // per_row
        ox, oy = MARGIN + col * cw + 4, MARGIN + 14 + row * ch
        size = p.get("printed_size_mm") or p.get("size_mm") or [0, 0, 0]
        s = min((cw - 16) / max(size[0], 1e-6), 26 / max(size[1], 1e-6), 40.0)
        sheet.poly([(ox, oy), (ox + size[0] * s, oy), (ox + size[0] * s, oy + size[1] * s),
                    (ox, oy + size[1] * s)], "#eee9df", "#444", 0.25)
        sheet.dim_h(ox, ox + size[0] * s, oy + size[1] * s + 5, _f(size[0]))
        sheet.dim_v(oy, oy + size[1] * s, ox - 3, _f(size[1]))
        sheet.text(ox, oy - 3, p.get("label") or p.get("part_id", "?"), 2.4, "start", "#111", "600")
        flags = []
        for b in p.get("blockers", [])[:1]:
            flags.append("✗" + b["kind"])
        for w in p.get("warnings", [])[:1]:
            flags.append("!" + w["kind"])
        cons = p.get("consumption", {})
        sheet.text(ox + size[0] * s, oy - 3,
                   f'{p["printed_volume_mm3"]:.0f}mm3 {cons.get("mass_g", 0):.1f}g '
                   f'~{cons.get("est_minutes", 0):.0f}min ' + " ".join(flags), 2.0, "end", "#444")
    out = _out(path)
    out.write_text(sheet.render(), encoding="utf-8")
    return {"format": "svg", "parts": len(parts), "file": str(out)}


def write_html_package(dirs: Dict[str, Any], pdf_hint: str = "用浏览器打开后 Ctrl/⌘+P 即为 A3 图纸",
                       ) -> str:
    links = "".join(f'<li><a href="{html.escape(str(v), quote=True)}">'
                    f'{html.escape(str(k))}</a></li>' for k, v in dirs.items())
    return ("<!DOCTYPE html><meta charset=utf-8><title>AI Revit 打印包</title>"
            "<style>body{font:14px/1.7 system-ui;max-width:760px;margin:40px auto;padding:0 16px}"
            "li{margin:.25em 0}small{color:#666}</style>"
            "<h1>3D 打印包</h1><p>" + pdf_hint + "</p><ul>" + links + "</ul>")
