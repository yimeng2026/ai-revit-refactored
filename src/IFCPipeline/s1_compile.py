# -*- coding: utf-8 -*-
"""s1_compile.py — 阶段二 §3.2 第一步：图纸 DSL -> 语义模型 JSON（model.json）。

串联仓内既有能力，不重复实现：
  src.SemanticLayer.dsl_compiler.compile_dsl  AST 白名单沙盒编译
  src.SemanticLayer.validator.validate_model  12 项规范校验
  src.SemanticLayer.adapters.compile_to_revit_plan  Revit 执行计划 + plan_hash

默认**拒绝**带 blocker 的模型写出 model.json（护栏与 Revit 两阶段一致）；--force 才强制输出。
model.json 是 s2_shapes.py 与 to_ifc.py 的唯一输入契约。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.Contract.planhash import plan_hash  # noqa: E402
from src.SemanticLayer import (  # noqa: E402
    DslError,
    canonical_hash,
    compile_dsl,
    compile_to_revit_plan,
    static_check,
    validate_model,
)

SCHEMA_VERSION = 1


def build_model(dsl_text: str, source: str = "<inline>") -> Dict[str, Any]:
    """Compile DSL to the model.json document (pure data, no IFC dependency)."""
    errs = static_check(dsl_text)
    if errs:
        raise DslError("; ".join(errs))
    model = compile_dsl(dsl_text)
    issues = validate_model(model)
    blockers = [i for i in issues if i["severity"] == "blocker"]

    dsl_name = model.get("meta", {}).get("name", "untitled")
    revit_plan = compile_to_revit_plan(model) if not blockers else None
    semantic_hash = canonical_hash(model)
    # 与 C# BridgeServer 的 /place_openings/plan 同一算法（PBH2）：
    # 客户端先算出的 hash 必须与真机一致，否则两阶段门禁在离线阶段就已失效。
    opening_hash = plan_hash(revit_plan["openings"]) if revit_plan else ""

    return {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "model": model,
        "semantic_hash": semantic_hash,
        "opening_plan_hash": opening_hash,
        "issues": issues,
        "counts": {
            "levels": len(model.get("levels", {})),
            "axes": len(model.get("axes", {})),
            "elements": len(model.get("elements", [])),
            "walls": sum(1 for e in model.get("elements", []) if e.get("type") == "wall"),
            "ducts": sum(1 for e in model.get("elements", []) if e.get("type") == "duct"),
            "pipes": sum(1 for e in model.get("elements", []) if e.get("type") == "pipe"),
            "trays": sum(1 for e in model.get("elements", []) if e.get("type") == "tray"),
            "beams": sum(1 for e in model.get("elements", []) if e.get("type") == "beam"),
            "rooms": len(model.get("rooms", [])),
            "openings": sum(len(e.get("openings", [])) for e in model.get("elements", [])),
            "blockers": len(blockers),
            "majors": sum(1 for i in issues if i["severity"] == "major"),
        },
        "revit_plan": revit_plan,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DSL -> model.json（阶段二 s1）")
    ap.add_argument("dsl", help="输入 .dsl / .py 文本")
    ap.add_argument("-o", "--out", default=None, help="输出 model.json（默认 <dsl>.model.json）")
    ap.add_argument("--force", action="store_true", help="带 blocker 也写出")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    dsl_path = Path(args.dsl)
    doc = build_model(dsl_path.read_text(encoding="utf-8"), source=str(dsl_path))
    out = Path(args.out) if args.out else dsl_path.with_suffix(".model.json")
    blockers = doc["counts"]["blockers"]
    if blockers and not args.force:
        print(f"[s1] 拒绝写出：{blockers} 个 blocker（见 issues）", file=sys.stderr)
        for i in doc["issues"]:
            if i["severity"] == "blocker":
                print(f"  - {i['item']}: {i['note']} ({i['code_ref']})", file=sys.stderr)
        return 2
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    if not args.quiet:
        c = doc["counts"]
        print(f"[s1] {dsl_path} -> {out}")
        print(f"[s1] levels={c['levels']} walls={c['walls']} openings={c['openings']} "
              f"ducts={c['ducts']} pipes={c['pipes']} trays={c['trays']} beams={c['beams']} "
              f"rooms={c['rooms']}")
        print(f"[s1] issues={c['blockers'] + c['majors'] + sum(1 for i in doc['issues'] if i['severity'] == 'minor')} "
              f"(blocker={blockers} major={c['majors']})  semantic_hash={doc['semantic_hash']}")
        print(f"[s1] opening_plan_hash(PBH2)={doc['opening_plan_hash'] or 'N/A'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
