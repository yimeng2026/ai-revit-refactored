# -*- coding: utf-8 -*-
"""run_takeoff.py — AI 产物 → 工程量清单，一条命令。

用法：
    python -m src.QuantityTakeoff.run_takeoff
    python -m src.QuantityTakeoff.run_takeoff examples/mecha_room.dsl --outdir out/boq
    python -m src.QuantityTakeoff.run_takeoff --shapes examples/mecha_room.shapes.json --outdir out/boq

退出码：0 成功；2 语义模型有 blocker；3 几何对账 FAIL；4 输入文件缺失。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

REPO = Path(__file__).resolve().parents[2]
# 同时支持 `python -m src.QuantityTakeoff.run_takeoff` 与
# `python src/QuantityTakeoff/run_takeoff.py`（CI 用后者）：后者没有父包，
# 必须先把仓库根加入 sys.path 再走绝对导入。
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO))
    from src.QuantityTakeoff.takeoff import build_takeoff
    from src.QuantityTakeoff import report
else:
    from .takeoff import build_takeoff
    from . import report


def _load_shapes(src: Path) -> dict:
    if src.suffix == ".json" and src.name.endswith(".shapes.json"):
        return json.loads(src.read_text(encoding="utf-8"))
    # DSL -> 解析几何：复用现有 s1/s2，不另起炉灶
    from src.IFCPipeline.s1_compile import build_model
    from src.IFCPipeline.s2_shapes import shapes_document
    doc = build_model(src.read_text(encoding="utf-8"), source=str(src))
    if doc["counts"]["blockers"]:
        return {"__blockers__": doc["counts"]["blockers"]}
    return shapes_document(doc["model"])


def main(argv: List[str] | None = None) -> int:
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src", nargs="?", default="examples/mecha_room.dsl",
                    help="DSL 或 *.shapes.json")
    ap.add_argument("--shapes", help="直接指定 shapes.json（优先于位置参数）")
    ap.add_argument("--outdir", default="examples/boq")
    args = ap.parse_args(argv)

    src = Path(args.shapes) if args.shapes else Path(args.src)
    if not src.is_absolute():
        src = REPO / src
    if not src.exists():
        print(f"[boq] 输入不存在：{src}", file=sys.stderr)
        return 4

    shapes = _load_shapes(src)
    if "__blockers__" in shapes:
        print(f"[boq] 语义模型有 {shapes['__blockers__']} 个 blocker，不出清单", file=sys.stderr)
        return 2

    tk = build_takeoff(shapes)
    out = Path(args.outdir)
    if not out.is_absolute():
        out = REPO / out
    j = report.write_json(tk, out / "boq.json")
    c = report.write_csv(tk, out / "boq.csv")
    s = report.write_svg(tk, out / "boq.svg")

    rec = tk["reconciliation"]
    cats = {b["key"]: b["category"] for b in tk["by_category"]}
    mass = sum(b["mass_kg"] or 0 for b in tk["by_material"])
    print(f"[boq] 构件 {len(tk['items'])} 件 / 分部 {len(tk['by_category'])} 个")
    print(f"[boq] 已知材料总重 {mass:,.1f} kg（无密度档案的 MEP/门窗不计）")
    print(f"[boq] 几何对账 {rec['status']}")
    for r in rec["rows"]:
        if r["status"] != "PASS":
            print(f"  [{r['status']}] {r['name']} {r.get('detail', '')}")
    print(f"[boq] 输出 -> {out}  (boq.json / boq.csv / boq.svg)")
    return 0 if rec["status"] != "FAIL" else 3


if __name__ == "__main__":
    raise SystemExit(main())
