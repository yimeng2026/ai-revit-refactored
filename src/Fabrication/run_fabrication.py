# -*- coding: utf-8 -*-
"""run_fabrication.py — AI 产物 → 1:1 构件加工清单，一条命令。

    python -m src.Fabrication.run_fabrication
    python -m src.Fabrication.run_fabrication --shapes examples/mecha_room.shapes.json --outdir out/fab

退出码：0 成功；3 体积守恒 FAIL；4 输入缺失。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

REPO = Path(__file__).resolve().parents[2]
# 同时支持 `python -m src.Fabrication.run_fabrication` 与
# `python src/Fabrication/run_fabrication.py`（CI 用后者）。
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO))
    from src.Fabrication.cutlist import build_cutlist
    from src.Fabrication import report
else:
    from .cutlist import build_cutlist
    from . import report


def main(argv: List[str] | None = None) -> int:
    # 跨平台稳健：中文 Windows 控制台默认 gbk，m³/² 等不可编码字符不应让 CLI 崩溃。
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src", nargs="?", default="examples/mecha_room.dsl")
    ap.add_argument("--shapes", help="直接指定 shapes.json")
    ap.add_argument("--outdir", default="examples/fabrication")
    args = ap.parse_args(argv)

    src = Path(args.shapes) if args.shapes else Path(args.src)
    if not src.is_absolute():
        src = REPO / src
    if not src.exists():
        print(f"[fab] 输入不存在：{src}", file=sys.stderr)
        return 4

    if src.name.endswith(".shapes.json"):
        shapes = json.loads(src.read_text(encoding="utf-8"))
    else:
        from src.IFCPipeline.s1_compile import build_model
        from src.IFCPipeline.s2_shapes import shapes_document
        doc = build_model(src.read_text(encoding="utf-8"), source=str(src))
        if doc["counts"]["blockers"]:
            print(f"[fab] 语义模型有 {doc['counts']['blockers']} blocker", file=sys.stderr)
            return 3
        shapes = shapes_document(doc["model"])

    cl = build_cutlist(shapes)
    out = Path(args.outdir)
    if not out.is_absolute():
        out = REPO / out
    report.write_json(cl, out / "cutlist.json")
    report.write_csv(cl, out / "cutlist.csv")
    report.write_svg(cl, out / "cutlist.svg")

    r = cl["reconciliation"]
    print(f"[fab] 1:1 净料 {r['total_pieces']} 块 / {r['total_volume_m3']} m³ / 守恒 {r['status']}")
    for w in cl["by_wall"]:
        if w["status"] != "PASS":
            print(f"  FAIL {w['wall']} rel={w['rel_diff']}", file=sys.stderr)
    print(f"[fab] 输出 -> {out}  (cutlist.json / cutlist.csv / cutlist.svg)")
    return 0 if r["status"] != "FAIL" else 3


if __name__ == "__main__":
    raise SystemExit(main())
