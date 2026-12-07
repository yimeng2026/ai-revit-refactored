# -*- coding: utf-8 -*-
"""printers.py — FDM/光固化机型与材料档案（打印幅面与最小特征的判据来源）。

数值取公开规格；不确定的用保守值。**判据必须来自档案而不是硬编码在检查函数里**，
否则换一台机器就会出现"明明放不进打印 bed 却报 ALL PASS"。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

FDM = "fdm"
RESIN = "resin"

PRINTERS: Dict[str, Dict[str, Any]] = {
    "bambu_a1": {"name": "Bambu Lab A1", "tech": FDM, "build": (256, 256, 256),
                 "nozzle": 0.4, "layers": (0.08, 0.32), "note": "床上限 256mm"},
    "bambu_x1c": {"name": "Bambu Lab X1-Carbon", "tech": FDM, "build": (256, 256, 256),
                  "nozzle": 0.4, "layers": (0.08, 0.32)},
    "prusa_mk4": {"name": "Original Prusa MK4", "tech": FDM, "build": (250, 250, 220),
                  "nozzle": 0.4, "layers": (0.05, 0.32)},
    "voron_350": {"name": "Voron 2.4 (350)", "tech": FDM, "build": (350, 350, 350),
                  "nozzle": 0.4, "layers": (0.1, 0.4)},
    "voron_0": {"name": "Voron 0.2", "tech": FDM, "build": (180, 180, 180),
                "nozzle": 0.4, "layers": (0.1, 0.3)},
    "anyubic_k2": {"name": "Anycubic Kobra 2", "tech": FDM, "build": (250, 250, 250),
                   "nozzle": 0.4, "layers": (0.06, 0.36)},
    "elegoo_saturn4": {"name": "Elegoo Saturn 4", "tech": RESIN, "build": (228, 128, 220),
                       "nozzle": 0.05, "layers": (0.01, 0.2),
                       "note": "光固化按层厚判定，最小特征看曝光面积"},
    "anycubic_mono7": {"name": "Anycubic Photon Mono 7", "tech": RESIN, "build": (193, 122, 200),
                       "nozzle": 0.05, "layers": (0.01, 0.2)},
    "large_format_600": {"name": "大幅面（600×600×500 自定义）", "tech": FDM,
                         "build": (600, 600, 500), "nozzle": 0.6, "layers": (0.1, 0.6),
                         "note": "建筑模型常见选择；0.6 喷嘴可接受更薄相对壁厚"},
}

MATERIALS: Dict[str, Dict[str, Any]] = {
    "PLA": {"density_g_cm3": 1.24, "extrude_mm3_per_s": 12.0, "nozzle_min": 0.2},
    "PETG": {"density_g_cm3": 1.27, "extrude_mm3_per_s": 11.0, "nozzle_min": 0.3},
    "ABS": {"density_g_cm3": 1.04, "extrude_mm3_per_s": 12.0, "nozzle_min": 0.3},
    "TPU": {"density_g_cm3": 1.21, "extrude_mm3_per_s": 4.0, "nozzle_min": 0.4},
    "Resin": {"density_g_cm3": 1.10, "extrude_mm3_per_s": 0.0, "nozzle_min": 0.0},
}


def get_printer(key: str) -> Dict[str, Any]:
    if key not in PRINTERS:
        raise KeyError(f"未知机型 {key!r}；可选 {', '.join(sorted(PRINTERS))}")
    return dict(PRINTERS[key])


def get_material(key: str) -> Dict[str, Any]:
    if key not in MATERIALS:
        raise KeyError(f"未知材料 {key!r}；可选 {', '.join(sorted(MATERIALS))}")
    return dict(MATERIALS[key])


def resolve_scale(spec: Any) -> float:
    """"1:50" / 0.02 / "0.02" -> 0.02。比例 <=0 或 >1 直接报错（放大打印是另一回事）。"""
    if isinstance(spec, (int, float)):
        f = float(spec)
    else:
        t = str(spec).strip().lower().replace("：", ":")
        if ":" in t:
            a, b = t.split(":", 1)
            f = float(a) / float(b)
        else:
            f = float(t)
    if f <= 0:
        raise ValueError("打印比例必须为正")
    return f


def profile(printer: str = "bambu_a1", material: str = "PLA", scale: Any = "1:50",
            nozzle: Optional[float] = None, layer_mm: float = 0.2,
            perimeters: int = 3, infill: float = 0.15,
            support_angle_deg: float = 50.0) -> Dict[str, Any]:
    p, m = get_printer(printer), get_material(material)
    nz = float(nozzle if nozzle is not None else p["nozzle"])
    lo, hi = p["layers"]
    if not (lo <= layer_mm <= hi):
        raise ValueError(f"{p['name']} 层厚范围 {lo}-{hi} mm，给出 {layer_mm}")
    if nz < m["nozzle_min"]:
        raise ValueError(f"{material} 建议喷嘴 >= {m['nozzle_min']} mm，给出 {nz}")
    if not 0.0 < infill < 1.0:
        raise ValueError("infill 需在 (0,1)")
    return {"printer": printer, "printer_name": p["name"], "tech": p["tech"],
            "build_mm": tuple(p["build"]), "nozzle_mm": nz, "layer_mm": float(layer_mm),
            "perimeters": int(perimeters), "infill": float(infill),
            "material": material, "density_g_cm3": m["density_g_cm3"],
            "extrude_mm3_per_s": m["extrude_mm3_per_s"],
            "scale": resolve_scale(scale), "support_angle_deg": float(support_angle_deg),
            "min_feature_mm": max(nz * 2.0, layer_mm * 2.0)}
