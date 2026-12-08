# -*- coding: utf-8 -*-
"""run_stage2.py — 阶段二 §3.2 全链路一键跑：s1 -> to_ifc -> s2 -> s3。

用法：
    python src/IFCPipeline/run_stage2.py [examples/mecha_room.dsl] [--outdir examples]

任何一步不干净都会非零退出（而不是静默通过）：
  * s1 有 blocker            -> 2（两阶段护栏，不继续写几何）
  * IFC 写不出/重开失败       -> 3
  * s2 与 IFC 内核对不上       -> 1（几何不一致）
产物：*.model.json / *.ifc / *.shapes.json / *.clash.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.IFCPipeline import s1_compile, s2_shapes, to_ifc  # noqa: E402


def _count(res: List[dict], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in res:
        out[str(r[key])] = out.get(str(r[key]), 0) + 1
    return out


def run(dsl: Path, outdir: Path) -> int:
    outdir.mkdir(parents=True, exist_ok=True)
    model_json = outdir / (dsl.stem + ".model.json")
    ifc_path = outdir / (dsl.stem + ".ifc")
    shapes_json = outdir / (dsl.stem + ".shapes.json")
    clash_json = outdir / (dsl.stem + ".clash.json")

    doc = s1_compile.build_model(dsl.read_text(encoding="utf-8"), source=str(dsl))
    model_json.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[1/4] s1      {dsl.name} -> {model_json.name}  counts={doc['counts']}")
    if doc["counts"]["blockers"]:
        print("        存在 blocker：按两阶段护栏不继续生成几何", file=sys.stderr)
        return 2

    f, builder = to_ifc.convert(doc["model"])
    f.write(str(ifc_path))
    print(f"[2/4] to_ifc  -> {ifc_path.name}  {ifc_path.stat().st_size} bytes, "
          f"{len(builder.created)} 实体")

    import ifcopenshell

    reopened = ifcopenshell.open(str(ifc_path))
    classes = ("IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcSpace", "IfcBeam",
               "IfcDuctSegment", "IfcPipeSegment", "IfcCableCarrierSegment")
    print(f"        重开校验 schema={reopened.schema} 构件="
          f"{sum(len(reopened.by_type(c)) for c in classes)} "
          f"层级={'/'.join(str(s.Name) for s in reopened.by_type('IfcBuildingStorey'))}")

    shapes = s2_shapes.shapes_document(doc["model"])
    chk = s2_shapes.check_against_ifc(shapes, str(ifc_path))
    shapes["ifc_check"] = chk
    shapes_json.write_text(json.dumps(shapes, ensure_ascii=False, indent=1), encoding="utf-8")
    if not chk["available"]:
        print(f"[3/4] s2      交叉核对不可用: {chk['reason']}", file=sys.stderr)
        return 3
    print(f"[3/4] s2      -> {shapes_json.name}  核对 {chk['checked']} 件，"
          f"不一致 {len(chk['mismatch'])} 处")
    for m in chk["mismatch"][:10]:
        print("        ! " + m, file=sys.stderr)

    from src.ClashLab import s3_clash

    res = s3_clash.classify(s3_clash.load_shapes(str(shapes_json)))
    payload = {"summary": {"n_tubes": len(shapes["clash"]["pipes"]),
                           "by_kind": _count(res, "kind"), "by_class": _count(res, "class"),
                           "needs_escalation": sum(1 for r in res if r["needs_escalation"]),
                           "all_require_human_decision": all(r["requires_human_decision"] for r in res)},
               "results": res}
    clash_json.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[4/4] s3      -> {clash_json.name}  {payload['summary']['by_kind']} "
          f"类={payload['summary']['by_class']} 需升级={payload['summary']['needs_escalation']}")
    return 1 if chk["mismatch"] else 0


def main(argv: Optional[List[str]] = None) -> int:
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="阶段二 §3.2 全链路一键跑")
    ap.add_argument("dsl", nargs="?", default=str(REPO_ROOT / "examples" / "mecha_room.dsl"))
    ap.add_argument("--outdir", default=str(REPO_ROOT / "examples"))
    args = ap.parse_args(argv)
    return run(Path(args.dsl), Path(args.outdir))


if __name__ == "__main__":
    raise SystemExit(main())
