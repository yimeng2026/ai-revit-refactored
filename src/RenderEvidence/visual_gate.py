"""渲染后视觉门禁：对 PNG 做可复算的构图/曝光/非空检查。

借鉴 codex3d 的 "visual delivery gates" 思路，但保持判定透明、阈值可审计。
注意：这是「视觉证据是否可用」的门禁，不是审美评分，也不是工程精度来源。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

VIEWS = ("iso", "front", "side", "top")

# 阈值集中在此，便于审计与调参；任何一项越界即该视角 FAIL。
THRESHOLDS = {
    "bg_diff_min": 0.08,      # 与背景色的归一化欧氏距离下限（判定「有内容」）
    "coverage_min": 0.03,     # 非背景像素占比下限（防止空图/极小图）
    "coverage_max": 0.93,     # 上限（防止满屏糊住/镜头穿模）
    "edge_margin": 0.01,      # 内容包围盒距画布边缘的最小归一化间距（防裁切）
    "center_tol": 0.16,       # 内容包围盒中心相对画布中心的归一化偏移上限
    "luma_min": 0.10,         # 非背景像素平均亮度下限
    "luma_max": 0.93,         # 上限
    "overexposed_max": 0.08,  # 亮度 > 0.98 的像素占比上限
    "dark_max": 0.15,         # 亮度 < 0.05 的像素占比上限
}


def _background_color(img: np.ndarray) -> np.ndarray:
    """从四角小窗口取中位色作为背景参考，比硬编码背景色稳健。"""
    h, w, _ = img.shape
    k = max(4, min(h, w) // 25)
    corners = np.concatenate([
        img[:k, :k].reshape(-1, 3), img[:k, -k:].reshape(-1, 3),
        img[-k:, :k].reshape(-1, 3), img[-k:, -k:].reshape(-1, 3),
    ])
    return np.median(corners, axis=0)


def analyze_png(path: Path) -> Dict[str, Any]:
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.float64) / 255.0
    h, w, _ = a.shape
    bg = _background_color(a)
    diff = np.linalg.norm(a - bg, axis=2)
    mask = diff > THRESHOLDS["bg_diff_min"]

    coverage = float(mask.mean())
    checks: List[Dict[str, Any]] = []

    def add(name, ok, detail):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    add("图片可解析", h > 0 and w > 0, f"{w}x{h}")

    add("内容非空", coverage >= THRESHOLDS["coverage_min"],
        f"非背景占比={coverage:.4f} (min={THRESHOLDS['coverage_min']})")
    add("内容未糊满画布", coverage <= THRESHOLDS["coverage_max"],
        f"非背景占比={coverage:.4f} (max={THRESHOLDS['coverage_max']})")

    if mask.any():
        ys, xs = np.nonzero(mask)
        bx0, bx1, by0, by1 = xs.min(), xs.max(), ys.min(), ys.max()
        cx, cy = (bx0 + bx1) / 2.0 / w, (by0 + by1) / 2.0 / h
        off = float(max(abs(cx - 0.5), abs(cy - 0.5)))
        bbox = [int(bx0), int(by0), int(bx1), int(by1)]
    else:
        off, bbox = 1.0, None
    add("主体居中", off <= THRESHOLDS["center_tol"],
        f"中心偏移={off:.4f} (max={THRESHOLDS['center_tol']}) bbox={bbox}")

    if bbox:
        m = THRESHOLDS["edge_margin"]
        edge_ok = (bbox[0] >= m * w and bbox[1] >= m * h and
                   bbox[2] <= (1 - m) * w and bbox[3] <= (1 - m) * h)
    else:
        edge_ok = False
    add("内容未被画框裁切", edge_ok,
        f"bbox={bbox} canvas={w}x{h} margin={THRESHOLDS['edge_margin']}")

    if mask.any():
        px = a[mask]
        luma = 0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]
        mean_l = float(luma.mean())
        over = float((luma > 0.98).mean())
        dark = float((luma < 0.05).mean())
    else:
        mean_l, over, dark = 0.0, 1.0, 1.0
    add("曝光正常", THRESHOLDS["luma_min"] <= mean_l <= THRESHOLDS["luma_max"],
        f"平均亮度={mean_l:.4f} (范围 {THRESHOLDS['luma_min']}~{THRESHOLDS['luma_max']})")
    add("无过曝", over <= THRESHOLDS["overexposed_max"],
        f"过曝占比={over:.4f} (max={THRESHOLDS['overexposed_max']})")
    add("无死黑", dark <= THRESHOLDS["dark_max"],
        f"死黑占比={dark:.4f} (max={THRESHOLDS['dark_max']})")

    status = "PASS" if all(c["status"] == "PASS" for c in checks) else "FAIL"
    return {
        "view": path.stem,
        "status": status,
        "size": [w, h],
        "coverage": round(coverage, 5),
        "checks": checks,
    }


def analyze_outdir(outdir: Path, views=VIEWS) -> Dict[str, Any]:
    results = []
    for name in views:
        p = Path(outdir) / f"{name}.png"
        if not p.exists():
            results.append({
                "view": name, "status": "FAIL",
                "checks": [{"name": "文件存在", "status": "FAIL", "detail": str(p)}],
            })
        else:
            results.append(analyze_png(p))
    passed = sum(1 for r in results if r["status"] == "PASS")
    return {
        "status": "PASS" if passed == len(results) else "FAIL",
        "passed": passed,
        "total": len(results),
        "thresholds": THRESHOLDS,
        "results": results,
    }
