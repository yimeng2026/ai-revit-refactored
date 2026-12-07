# -*- coding: utf-8 -*-
"""orient.py — 摆放方向选型 + 耗材估算 + 床面分批（打印方案的计算核心）。

朝向候选（只接受**绕 Z 旋转**与**躺倒**这类可预测姿态，不做任意欧拉角，
因为建筑构件几何都是轴对齐/沿轴扫掠，任意斜放只会增加支撑而且没有收益）：
  as_modelled : 保持模型姿态（墙站着、管按路由）
  lay_flat    : 绕 X 轴 90° 放平（墙/板躺下）—— 更快更稳，但需要后期按号粘贴
  stand_up    : 把躺着的管段立起来（沿 Z）—— 悬垂最少，但高度占用增大

每个候选都算：包围盒、贴合床面所需层数、需支撑投影面积、耗材量与建议。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple


def rot_z(verts: Sequence[Sequence[float]], deg: float) -> List[List[float]]:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [[v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2]] for v in verts]


def lay_flat(verts: Sequence[Sequence[float]]) -> List[List[float]]:
    """绕 X 轴 90°，并把最低点抬到 z=0（切片软件要求模型坐在床面上）。"""
    out = [[v[0], -v[2], v[1]] for v in verts]
    dz = min(p[2] for p in out)
    dy = min(p[1] for p in out)
    return [[p[0], p[1] - dy, p[2] - dz] for p in out]


def stand_up(verts: Sequence[Sequence[float]]) -> List[List[float]]:
    """把最长水平轴转到竖直方向（管道/梁立着打，悬垂最少）。"""
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    span = [max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)]
    ax = max(range(3), key=lambda i: span[i])
    if ax == 2:
        return [[v[0], v[1], v[2] - min(zs)] for v in verts]
    if ax == 0:
        out = [[-v[2], v[1], v[0]] for v in verts]
    else:
        out = [[v[0], -v[2], v[1]] for v in verts]
    dz = min(p[2] for p in out)
    dy = min(p[1] for p in out)
    return [[p[0], p[1] - dy, p[2] - dz] for p in out]


def bbox(verts: Sequence[Sequence[float]]) -> List[float]:
    if not verts:
        return [0.0, 0.0, 0.0]
    return [max(v[i] for v in verts) - min(v[i] for v in verts) for i in range(3)]


def bottom_area(verts: Sequence[Sequence[float]], indices: Sequence[int],
                layer_mm: float) -> float:
    """贴着床面的三角形面积之和 = 附着力来源（太小会脱板）。"""
    if not verts:
        return 0.0
    zmin = min(v[2] for v in verts)
    total = 0.0
    for t in range(0, len(indices), 3):
        a, b, c = (verts[indices[t + j]] for j in range(3))
        if max(a[2], b[2], c[2]) - zmin > layer_mm * 1.5:
            continue
        e1 = [b[i] - a[i] for i in range(3)]
        e2 = [c[i] - a[i] for i in range(3)]
        crv = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
               e1[0] * e2[1] - e1[1] * e2[0]]
        total += math.sqrt(sum(x * x for x in crv)) / 2.0
    return total


def down_area(verts: Sequence[Sequence[float]], indices: Sequence[int],
              support_angle_deg: float = 50.0, layer_mm: float = 0.2) -> float:
    """需要支撑的朝下面积（法向朝下且不在床面第一层）。"""
    if not verts:
        return 0.0
    zmin = min(v[2] for v in verts)
    lim = math.cos(math.radians(max(0.0, min(89.0, support_angle_deg))))
    total = 0.0
    for t in range(0, len(indices), 3):
        a, b, c = (verts[indices[t + j]] for j in range(3))
        e1 = [b[i] - a[i] for i in range(3)]
        e2 = [c[i] - a[i] for i in range(3)]
        crv = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
               e1[0] * e2[1] - e1[1] * e2[0]]
        ar = math.sqrt(sum(x * x for x in crv)) / 2.0
        if ar <= 0:
            continue
        nz = crv[2] / (2.0 * ar)
        zc = (a[2] + b[2] + c[2]) / 3.0
        if nz <= -lim and zc > zmin + layer_mm * 1.5:
            total += ar * (-nz)
    return total


def candidates(piece: Dict[str, Any], prof: Dict[str, Any]) -> List[Dict[str, Any]]:
    """给出该件所有可选姿态及其指标（不猜，全算）。"""
    v0, ii = piece["vertices"], piece["indices"]
    kinds = {"as_modelled": list(v0)}
    if piece["kind"] in ("wall", "slab", "door", "window"):
        kinds["lay_flat"] = lay_flat(v0)
    if piece["kind"] in ("duct", "pipe", "tray", "beam"):
        kinds["stand_up"] = stand_up(v0)
        kinds["lay_flat"] = lay_flat(v0)
    out = []
    layer = prof["layer_mm"]
    build = prof["build_mm"]
    for name, verts in kinds.items():
        for spin, deg in ((0, 0.0), (1, 90.0)):
            vv = rot_z(verts, deg) if spin else verts
            bb = bbox(vv)
            fits = bb[0] <= build[0] and bb[1] <= build[1] and bb[2] <= build[2]
            base = bottom_area(vv, ii, layer)
            sup = down_area(vv, ii, prof["support_angle_deg"], layer)
            area = piece["area_mm2"]
            out.append({"orientation": name, "rot_z_deg": deg if spin else 0.0,
                        "bbox_mm": [round(x, 3) for x in bb], "fits": fits,
                        "footprint_mm2": round(bb[0] * bb[1], 2),
                        "bed_contact_mm2": round(base, 2),
                        "support_area_mm2": round(sup, 2),
                        "support_ratio": round(sup / area, 4) if area else 0.0,
                        "layers": math.ceil(bb[2] / layer) if bb[2] else 0,
                        "vertices": vv})
    return out


def apply_orientation(piece: Dict[str, Any], choice: Dict[str, Any]) -> Dict[str, Any]:
    """把选中的姿态**真正作用到网格**上（否则图纸/3MF 与 chosen 字段会不一致）。

    这是曾经踩过的坑：只记录 orientation 而不改几何，
    结果 3MF 里 transform 全是单位阵、STL 里构件还站着 —— 打印出来与图纸不符。
    """
    verts = choice["vertices"]
    zmin = min(v[2] for v in verts) if verts else 0.0
    vmin = [min(v[i] for v in verts) for i in range(3)] if verts else [0.0] * 3
    moved = [[v[0] - vmin[0], v[1] - vmin[1], v[2] - zmin] for v in verts]
    bb = bbox(moved)
    return {**piece, "vertices": moved, "bbox": {"min": [0.0, 0.0, 0.0],
                                                 "max": bb, "size": bb},
            "rot_z_deg": choice["rot_z_deg"]}


def pick_orientation(piece: Dict[str, Any], prof: Dict[str, Any],
                     prefer: str = "fast") -> Dict[str, Any]:
    """选姿态：先要放得下，再按 prefer 排序。

    fast       层数最少（打印最快）
    sturdy     床面接触 / 高度 最大（最不容易被刮倒）
    no_supports 需支撑面积最小
    """
    opts = candidates(piece, prof)
    fitting = [o for o in opts if o["fits"]] or opts
    if prefer == "fast":
        key = lambda o: (o["layers"], o["support_area_mm2"])
    elif prefer == "sturdy":
        key = lambda o: (-o["bed_contact_mm2"] / max(o["bbox_mm"][2], 1e-6),
                         o["support_area_mm2"])
    else:
        key = lambda o: (o["support_area_mm2"], o["layers"])
    best = min(fitting, key=key)
    return {"chosen": {k: v for k, v in best.items() if k != "vertices"},
            "_vertices": best["vertices"], "_choice": best,
            "alternatives": [{k: v for k, v in o.items() if k != "vertices"} for o in opts
                             if o is not best][:4]}


def consumption(piece: Dict[str, Any], prof: Dict[str, Any],
                support_mm3: float = 0.0) -> Dict[str, Any]:
    """耗材与耗时估算（公式透明，不是切片软件的结果）。"""
    v = piece["volume_mm3"]
    sa = piece["area_mm2"]
    if v <= 0:
        return {"plastic_mm3": 0.0, "mass_g": 0.0, "est_minutes": 0.0}
    shell_t = prof["perimeters"] * prof["nozzle_mm"]
    shell = min(v, sa * shell_t * 0.5)
    printed = shell + max(v - shell, 0.0) * prof["infill"]
    mass = (printed + support_mm3) * prof["density_g_cm3"] / 1000.0
    rate = prof["extrude_mm3_per_s"] or 10.0
    return {"plastic_mm3": round(printed, 2), "mass_g": round(mass, 2),
            "est_minutes": round(printed / rate / 60.0 * 1.15, 1),
            "model": f"shell={shell_t:.2f}mm×{prof['perimeters']}perim, infill={prof['infill']:.0%}, "
                     f"density={prof['density_g_cm3']}g/cm³, rate={rate}mm³/s"}


def pack_pieces(pieces: List[Dict[str, Any]], prof: Dict[str, Any],
                gap_mm: float = 4.0) -> Dict[str, Any]:
    """把打印件分配到多张床（simple shelf packing，确定性）。"""
    bw, bd = prof["build_mm"][0], prof["build_mm"][1]
    plates: List[Dict[str, Any]] = []
    order = sorted(range(len(pieces)),
                   key=lambda i: (-max(pieces[i]["bbox"]["size"][:2]), pieces[i]["label"]))
    unplaced: List[Dict[str, Any]] = []
    for i in order:
        pc = pieces[i]
        w, d = pc["bbox"]["size"][0], pc["bbox"]["size"][1]
        if w > bw or d > bd:
            unplaced.append({"label": pc["label"], "reason": "超出幅面（需再拆分）",
                            "w_mm": round(w, 2), "d_mm": round(d, 2)})
            continue
        placed = False
        for pl in plates:
            if pl["x"] + w + (0 if pl["x"] == 0 else gap_mm) <= bw and pl["row_h"] > 0:
                if pl["y"] + max(pl["row_h"], d) > bd:
                    continue
                if pl["x"] > 0:
                    pl["x"] += gap_mm
                pl["placements"].append({"label": pc["label"], "x_mm": round(pl["x"], 2),
                                         "y_mm": round(pl["y"], 2), "w_mm": round(w, 2),
                                         "d_mm": round(d, 2), "part": pc["mark"]})
                pl["x"] += w
                pl["row_h"] = max(pl["row_h"], d) if pl["row_h"] else d
                pl["mass_g"] += pc["consumption"]["mass_g"]
                pl["est_minutes"] += pc["consumption"]["est_minutes"]
                pc["plate"] = len(plates)
                placed = True
                break
            if not pl["placements"]:
                continue
        if not placed:
            ny = max((p2["y"] + p2["row_h"] + gap_mm for p2 in plates if p2["placements"]),
                     default=0.0)
            if ny + d > bd:
                plates.append({"x": 0.0, "y": 0.0, "row_h": 0.0, "placements": [],
                              "mass_g": 0.0, "est_minutes": 0.0, "index": len(plates)})
                ny = 0.0
            plates.append({"x": 0.0, "y": ny, "row_h": d,
                          "placements": [{"label": pc["label"], "x_mm": 0.0, "y_mm": round(ny, 2),
                                          "w_mm": round(w, 2), "d_mm": round(d, 2),
                                          "part": pc["mark"]}],
                          "mass_g": pc["consumption"]["mass_g"],
                          "est_minutes": pc["consumption"]["est_minutes"],
                          "index": len(plates)})
            plates[-1]["x"] = w
            pc["plate"] = plates[-1]["index"]
    for pl in plates:
        used = sum(p["w_mm"] * p["d_mm"] for p in pl["placements"])
        pl["placements"] = pl["placements"]
        pl["utilization"] = round(used / (bw * bd), 4)
        pl["count"] = len(pl["placements"])
    return {"plates": [p for p in plates if p["placements"]], "unplaced": unplaced,
            "plate_count": len([p for p in plates if p["placements"]]), "gap_mm": gap_mm}
