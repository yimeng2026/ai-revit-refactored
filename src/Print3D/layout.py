# -*- coding: utf-8 -*-
"""layout.py — 床面排版（shelf packing，确定性、可复现）。

为什么不用随机重启/遗传算法：交付时别人要能**复算出同一张排版图**。
这里只求两件事：装得下、装得少（床数），并且把"装不下"明确报出来而不是硬塞。

坐标约定：每张床 (0,0) 在角上，x 向右、y 向后，z 是层高方向；
放置项里 y_mm 就是 3MF transform 的平移 (x, y, 0)。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple


def _fits_plate(w: float, d: float, plate_w: float, plate_d: float) -> bool:
    return w <= plate_w + 1e-9 and d <= plate_d + 1e-9


def pack(plates: Sequence[Tuple[float, float]], items: Sequence[Tuple[float, float, int]],
         gap: float = 4.0, allow_rotate: bool = True) -> Dict[str, Any]:
    """shelf packing：items = (w, d, index)。

    行内沿 X 推进、行满则另起一行（行深 = 该行最高件），床满则换下一张床。
    先按深度降序排，能让行高一次性定下来，避免"第一行浪费一条空隙"。
    """
    PW, PD = plates[0]
    rows: List[List[Dict[str, float]]] = [[] for _ in range(len(plates))]   # {y,h,x}
    placed: List[Dict[str, Any]] = []
    unplaced: List[Dict[str, Any]] = []
    for w, d, idx in sorted(items, key=lambda it: (-max(it[0], it[1]), -min(it[0], it[1]), it[2])):
        opts = [(w, d, 0.0)]
        if allow_rotate and abs(w - d) > 1e-9:
            opts.append((d, w, 90.0))
        done = False
        for pi in range(len(plates)):
            for cw, cd, rot in opts:
                if cw > PW + 1e-9 or cd > PD + 1e-9:
                    continue
                for r in rows[pi]:
                    if cd <= r["h"] + 1e-9 and r["x"] + gap + cw <= PW + 1e-9:
                        x = r["x"] if r["n"] else r["x"]
                        if r["n"]:
                            x += gap
                        r["x"] = x + cw
                        r["n"] += 1
                        placed.append({"index": idx, "plate": pi, "rot_z_deg": rot,
                                       "x_mm": round(x, 2), "y_mm": round(r["y"], 2),
                                       "w_mm": round(cw, 2), "d_mm": round(cd, 2)})
                        done = True
                        break
                    if r["n"] == 0:            # 空行：由本件决定行深
                        r["h"] = cd
                        r["x"] = cw
                        r["n"] = 1
                        placed.append({"index": idx, "plate": pi, "rot_z_deg": rot,
                                       "x_mm": 0.0, "y_mm": round(r["y"], 2),
                                       "w_mm": round(cw, 2), "d_mm": round(cd, 2)})
                        done = True
                        break
                if done:
                    break
                y = sum(r["h"] for r in rows[pi]) + gap * len(rows[pi])
                if rows[pi] and y + cd <= PD + 1e-9:
                    rows[pi].append({"y": y, "h": cd, "x": cw, "n": 1})
                    placed.append({"index": idx, "plate": pi, "rot_z_deg": rot,
                                   "x_mm": 0.0, "y_mm": round(y, 2),
                                   "w_mm": round(cw, 2), "d_mm": round(cd, 2)})
                    done = True
                    break
                if not rows[pi]:
                    rows[pi].append({"y": 0.0, "h": cd, "x": cw, "n": 1})
                    placed.append({"index": idx, "plate": pi, "rot_z_deg": rot, "x_mm": 0.0,
                                   "y_mm": 0.0, "w_mm": round(cw, 2), "d_mm": round(cd, 2)})
                    done = True
                    break
            if done:
                break
        if not done:
            unplaced.append({"index": idx, "w_mm": round(w, 2), "d_mm": round(d, 2),
                             "reason": "单件尺寸超出床面或床数不足（换机型 / 再拆分 / 增加 max_plates）"})
    used: Dict[int, float] = {}
    for p in placed:
        used[p["plate"]] = used.get(p["plate"], 0.0) + p["w_mm"] * p["d_mm"]
    util = {i: round(used.get(i, 0.0) / (PW * PD), 4) for i in range(len(plates))}
    return {"placed": placed, "unplaced": unplaced, "utilization": util,
            "plates_used": sorted(i for i in used), "plate_count": len(plates),
            "gap_mm": gap, "plate_mm": [PW, PD]}


def plan_plates(pieces: List[Dict[str, Any]], prof: Dict[str, Any], gap: float = 4.0,
                max_plates: int = 24) -> Dict[str, Any]:
    """把打印件排到成型板上，返回逐板清单（含每板质量/耗时/件号）。"""
    bw, bd, bh = prof["build_mm"]
    items = []
    too_big = []
    for i, p in enumerate(pieces):
        bb = p["bbox"]["size"] if isinstance(p.get("bbox"), dict) else p["printed_size_mm"]
        if bb[2] > bh + 1e-9:
            too_big.append({"label": p["label"], "reason": f"高度 {bb[2]:.1f}mm 超出 Z {bh}mm",
                            "kind": p["kind"], "mark": p["mark"]})
            continue
        items.append((max(bb[0], 0.1), max(bb[1], 0.1), i))
    res = pack([(bw, bd)] * max_plates, items, gap=gap)
    by_plate: Dict[int, List[Dict[str, Any]]] = {}
    for pl in res["placed"]:
        p = pieces[pl["index"]]
        entry = {**pl, "label": p["label"], "mark": p["mark"], "kind": p["kind"],
                 "level": p.get("level"),
                 "height_mm": round(p["bbox"]["size"][2], 2),
                 "mass_g": p.get("consumption", {}).get("mass_g", 0.0),
                 "est_minutes": p.get("consumption", {}).get("est_minutes", 0.0),
                 "orientation": (p.get("orient") or {}).get("chosen", {}).get("orientation")}
        by_plate.setdefault(pl["plate"], []).append(entry)
    plates = []
    for pi in sorted(by_plate):
        lst = by_plate[pi]
        plates.append({"index": pi, "placements": lst, "count": len(lst),
                       "mass_g": round(sum(x["mass_g"] for x in lst), 2),
                       "est_minutes": round(sum(x["est_minutes"] for x in lst), 1),
                       "utilization": res["utilization"].get(pi, 0.0)})
    unplaced = [pieces[u["index"]]["label"] if u["index"] < len(pieces) else str(u["index"])
                for u in res["unplaced"]]
    return {"plates": plates, "unplaced": unplaced, "oversize_z": too_big,
            "plate_mm": [bw, bd], "gap_mm": gap, "utilization": res["utilization"],
            "total_pieces": len(pieces), "placed_pieces": len(res["placed"]),
            "plate_count": len(plates)}
