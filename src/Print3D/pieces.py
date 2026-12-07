# -*- coding: utf-8 -*-
"""pieces.py — 从"构件"到"打印件"：按成型幅面把图元**精确**切分并缩放到毫米。

关键在于：切分不是在三角网格上动刀（那会留下破口和悬垂碎片），
而是回到 Mesh3D 记录的**图元参数**（box / swept / prism）上做：
  box     沿包围盒最长轴等分 -> 子长方体（尺寸/中心重算，完全精确）
  swept   沿中心线参数等分 -> 子段（圆管/风管同样精确，截面不变）
  prism   多边形裁剪（Sutherland-Hodgman）-> 子棱柱
所以切完的每块仍然是封闭流形体，能直接切片。

缩放：模型 mm × 打印比例 = 打印件 mm（3MF/STL 一律 mm）。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.Mesh3D import tessellate as T


def scale_prim(prim: Dict[str, Any], k: float) -> Dict[str, Any]:
    """把图元参数从模型 mm 变成打印 mm（k = 打印比例，如 1:50 -> 0.02）。"""
    t = prim["type"]
    if t == "box":
        return {"type": "box", "center": [c * k for c in prim["center"]],
                "size": [s * k for s in prim["size"]], "angle_rad": prim.get("angle_rad", 0.0)}
    if t == "swept":
        sec = dict(prim["section"])
        for key in ("diameter_mm", "width_mm", "height_mm"):
            if key in sec:
                sec[key] = sec[key] * k
        return {"type": "swept", "a": [c * k for c in prim["a"]],
                "b": [c * k for c in prim["b"]], "section": sec}
    if t == "prism":
        return {"type": "prism", "ring": [[p[0] * k, p[1] * k] for p in prim["ring"]],
                "z0": prim["z0"] * k, "z1": prim["z1"] * k}
    raise ValueError(f"未知图元类型 {t!r}")


def split_prim(prim: Dict[str, Any], axis: int, count: int) -> List[Dict[str, Any]]:
    """沿 axis(0=X,1=Y,2=Z) 等分成 count 份；返回图元列表（顺序即拼装顺序）。"""
    if count <= 1:
        return [prim]
    t = prim["type"]
    if t == "box":
        size = list(prim["size"])
        step = size[axis] / count
        out = []
        for i in range(count):
            s2 = list(size)
            s2[axis] = step
            c2 = list(prim["center"])
            c2[axis] = prim["center"][axis] - size[axis] / 2.0 + step * (i + 0.5)
            out.append({"type": "box", "center": c2, "size": s2,
                        "angle_rad": prim.get("angle_rad", 0.0)})
        return out
    if t == "swept":
        a, b = prim["a"], prim["b"]
        if axis in (0, 1):
            # 沿中心线参数等分（保证每段长度一致），再检查投影跨度
            out = []
            for i in range(count):
                t0, t1 = i / count, (i + 1) / count
                out.append({"type": "swept",
                            "a": [a[j] + (b[j] - a[j]) * t0 for j in range(3)],
                            "b": [a[j] + (b[j] - a[j]) * t1 for j in range(3)],
                            "section": dict(prim["section"])})
            return out
        z0 = min(a[2], b[2])
        z1 = max(a[2], b[2])
        if abs(z1 - z0) < 1e-9:
            return [prim]
        step = (z1 - z0) / count
        out = []
        for i in range(count):
            lo, hi = z0 + step * i, z0 + step * (i + 1)
            f0, f1 = (lo - a[2]) / (b[2] - a[2]), (hi - a[2]) / (b[2] - a[2])
            out.append({"type": "swept",
                        "a": [a[j] + (b[j] - a[j]) * f0 for j in range(3)],
                        "b": [a[j] + (b[j] - a[j]) * f1 for j in range(3)],
                        "section": dict(prim["section"])})
        return out
    if t == "prism":
        out = []
        xs = [p[0] for p in prim["ring"]]
        ys = [p[1] for p in prim["ring"]]
        lo, hi = (min(xs), max(xs)) if axis == 0 else (min(ys), max(ys))
        step = (hi - lo) / count
        for i in range(count):
            cut_a = lo + step * i
            cut_b = lo + step * (i + 1)
            poly = T.clip_polygon(prim["ring"], axis, cut_b, "below")
            poly = T.clip_polygon(poly, axis, cut_a, "above")
            if len(poly) >= 3:
                out.append({"type": "prism", "ring": poly, "z0": prim["z0"], "z1": prim["z1"]})
        return out or [prim]
    raise ValueError(f"未知图元类型 {t!r}")


def build_piece(prim: Dict[str, Any], label: str, source: Dict[str, Any],
                index: int) -> Dict[str, Any]:
    """图元参数 -> 网格（单位 mm，已是打印尺寸）。

    source 只提供语义元数据（kind/mark/level/semantic）；几何完全来自 prim。
    顶点会被平移到 min=(0,0,0)，即"坐在床面上"，原始位置记在 model_origin_mm。
    """
    t = prim["type"]
    if t == "box":
        verts, idx = T.box(prim["center"], prim["size"], prim.get("angle_rad", 0.0))
    elif t == "swept":
        sec = prim["section"]
        if sec["shape"] == "circle":
            verts, idx = T.cylinder(prim["a"], prim["b"], sec["diameter_mm"] / 2.0)
        else:
            verts, idx = T.swept_box(prim["a"], prim["b"], sec["width_mm"], sec["height_mm"])
    elif t == "prism":
        verts, idx = T.prism(prim["ring"], prim["z0"], prim["z1"])
    else:
        raise ValueError(t)
    vmin = [min(v[i] for v in verts) for i in range(3)] if verts else [0.0] * 3
    verts = [[v[0] - vmin[0], v[1] - vmin[1], v[2] - vmin[2]] for v in verts]  # 坐到床面
    bb = T.node_bbox(verts)
    m = T.mesh_volume(verts, idx)
    return {
        "model_origin_mm": [round(x, 3) for x in vmin],
        "label": label, "index": index, "kind": source.get("kind"),
        "mark": source.get("mark"), "level": source.get("level"),
        "material_group": source.get("material"), "color": source.get("color"),
        "from": source.get("id"), "vertices": verts, "indices": idx,
        "size_mm": bb["size"], "bbox": bb, "volume_mm3": m,
        "area_mm2": T.mesh_area(verts, idx), "manifold": T.edge_manifold(idx),
        "outward": T.signed_volume(verts, idx) > 0,
        "degenerate": T.degenerate_triangles(verts, idx),
        "triangles": len(idx) // 3, "prim": prim,
        "semantic": source.get("semantic", {}), "units": "mm",
    }


NON_PRINTABLE = ("room", "space")


NON_PRINTABLE = ("room", "space")


def pieces_for_node(node: Dict[str, Any], prof: Dict[str, Any],
                    allow_split: bool = True, max_pieces: int = 64) -> List[Dict[str, Any]]:
    """一个构件节点 -> 0..n 个可打印件（已按比例缩放，并按成型空间**逐轴**递归切分）。

    只切一根轴是不够的：15.0×9.0m 的楼板在 1:25 时是 600×360mm，
    沿长轴切成 300×360 之后 Y 仍然超出 350mm 的床面 —— 曾经就是这么静默变成"排不进"的。
    所以这里循环切到每件的 X/Y/Z 都在床内为止。
    """
    prim = node.get("prim")
    if prim is None or node.get("kind") in NON_PRINTABLE:
        return []
    k = float(prof["scale"])
    build = prof["build_mm"]
    q = float(prof.get("split_gap_mm", 0.0))
    base = scale_prim(prim, k)
    subs = [base]
    rounds = 0
    while rounds < 12:
        rounds += 1
        over = []
        for sp in subs:
            size = _prim_size(sp)
            for axis in range(3):
                room = build[axis] - q
                if size[axis] > room + 1e-9:
                    over.append((math.ceil(size[axis] / max(room, 1e-6)), axis))
        if not over:
            break
        if not allow_split:
            break
        need_worst: Dict[int, int] = {}
        for need, axis in over:
            need_worst[axis] = max(need_worst.get(axis, 1), need)
        axis = max(need_worst, key=lambda a: need_worst[a])
        need = need_worst[axis]
        nxt: List[Dict[str, Any]] = []
        for sp in subs:
            size = _prim_size(sp)
            if size[axis] > build[axis] - q + 1e-9 and len(nxt) + need <= max_pieces:
                nxt.extend(split_prim(sp, axis, need))
            else:
                nxt.append(sp)
        if len(nxt) == len(subs):        # 这一轮没能再切（受 max_pieces 限制）
            break
        subs = nxt
    if len(subs) > max_pieces:
        subs = subs[:max_pieces]
    pieces_out = []
    n = len(subs)
    for i, sp in enumerate(subs):
        label = node["id"] + (f"-{i + 1}of{n}" if n > 1 else "")
        pc = build_piece(sp, label, node, i)
        pc["split_total"] = n
        pc["split_axis_used"] = None if n == 1 else "auto"
        pieces_out.append(pc)
    return pieces_out


def _prim_size(prim: Dict[str, Any]) -> List[float]:
    pts = _prim_points(prim)
    if not pts:
        return [0.0, 0.0, 0.0]
    return [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]


def _prim_points(prim: Dict[str, Any]) -> List[List[float]]:
    t = prim["type"]
    if t == "box":
        verts, _ = T.box(prim["center"], prim["size"], prim.get("angle_rad", 0.0))
        return verts
    if t == "swept":
        return [prim["a"], prim["b"]]
    if t == "prism":
        return [[p[0], p[1], prim["z0"]] for p in prim["ring"]] + \
               [[p[0], p[1], prim["z1"]] for p in prim["ring"]]
    return []
