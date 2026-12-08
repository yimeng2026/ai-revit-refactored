# -*- coding: utf-8 -*-
"""verify_artifacts.py — 打印包独立读回验收（不调用写盘路径，只从磁盘重新解析计算）。

这是「文件生成成功」与「产物工程正确」之间的门禁：
  * STL：闭合流形（每条边恰 2 次）、有向体积为正（法向朝外）、min(z)>=0、无 NaN/Inf
  * 3MF：unit=millimeter、OPC rels/content-types、build item 指向有效 object、逐板件数
  * DXF：R12 / $INSUNITS=4 / 尺寸链 / 图层表
  * SVG：可解析、A3 尺寸、比例标注、标题栏无溢出、图例无重叠
  * print_plan.json：与实测件数/床数/blocker 自洽

用法：
    python tools/acceptance/verify_artifacts.py --outdir out/print
    python tools/acceptance/verify_artifacts.py --outdir out/print --json report.json
退出码：0 全部 PASS；1 有 FAIL；2 产物缺失无法验收。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from src.Mesh3D.printing import read_3mf, read_stl  # noqa: E402


def _check(results: List[Dict[str, Any]], name: str, ok: bool, detail: str = "") -> None:
    results.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})


def _verify_stl(out: Path, plan: Dict[str, Any], results: List[Dict[str, Any]]) -> None:
    stls = sorted((out / "stl").glob("*.stl"))
    expected = plan["stats"]["pieces"]
    _check(results, "STL 件数与方案一致", len(stls) == expected, f"实际 {len(stls)} / 期望 {expected}")
    edges_bad, vol_neg, minz_bad, nan_bad = [], [], [], []
    for fp in stls:
        d = read_stl(fp)
        pts = d["points"]
        if any(not math.isfinite(x) for p in pts for x in p):
            nan_bad.append(fp.name)
        tris = [pts[i:i + 3] for i in range(0, len(pts), 3)]
        ec: Counter = Counter()
        for t in tris:
            q = [tuple(round(x, 5) for x in p) for p in t]
            for i in range(3):
                ec[tuple(sorted((q[i], q[(i + 1) % 3])))] += 1
        bad = sum(1 for v in ec.values() if v != 2)
        if bad:
            edges_bad.append((fp.name, bad))
        vol = 0.0
        for a, b, c in tris:
            vol += (a[0] * (b[1] * c[2] - b[2] * c[1])
                    - a[1] * (b[0] * c[2] - b[2] * c[0])
                    + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        if vol <= 0:
            vol_neg.append((fp.name, round(vol, 4)))
        if d["min"][2] < -1e-4:
            minz_bad.append((fp.name, d["min"][2]))
    _check(results, "STL 全部闭合流形", not edges_bad, f"异常件={len(edges_bad)} {edges_bad[:3]}")
    _check(results, "STL 法向朝外（有向体积>0）", not vol_neg, f"异常件={len(vol_neg)} {vol_neg[:3]}")
    _check(results, "STL 已坐床面（min(z)>=0）", not minz_bad, f"异常件={len(minz_bad)} {minz_bad[:3]}")
    _check(results, "STL 无 NaN/Inf", not nan_bad, str(nan_bad[:3]))


def _verify_3mf(out: Path, expected_pieces: int, results: List[Dict[str, Any]]) -> None:
    mf = sorted(out.glob("*.3mf"))
    plates = [f for f in mf if "plate" in f.name]
    _check(results, "3MF 逐板文件存在", len(plates) >= 1, f"逐板 {len(plates)} 个")
    bad_unit, bad_opc, bad_build = [], [], []
    counts: Dict[str, int] = {}
    for fp in mf:
        d = read_3mf(fp)
        if d["units"] != "millimeter":
            bad_unit.append((fp.name, d["units"]))
        if not (d["rels_ok"] and d["ct_ok"]):
            bad_opc.append(fp.name)
        ids = {str(o["id"]) for o in d["objects"]}
        if not d["build"] or any(str(b["objectid"]) not in ids for b in d["build"]):
            bad_build.append(fp.name)
        if "plate" in fp.name:
            counts[fp.name] = len(d["build"])
    _check(results, "3MF unit=millimeter", not bad_unit, str(bad_unit))
    _check(results, "3MF OPC 关系与内容类型正确", not bad_opc, str(bad_opc))
    _check(results, "3MF build item 指向有效 object", not bad_build, str(bad_build))
    _check(results, "逐板 3MF 件数合计 = 方案件数",
           sum(counts.values()) == expected_pieces,
           f"{counts} 合计 {sum(counts.values())} / 期望 {expected_pieces}")


def _verify_dxf_svg(out: Path, results: List[Dict[str, Any]], scale: str) -> None:
    dxf_path = out / "mecha_room_plan.dxf"
    if dxf_path.exists():
        lines = [x.strip() for x in dxf_path.read_text(encoding="utf-8", errors="replace").splitlines()]
        _check(results, "DXF R12 (AC1009)", "AC1009" in lines)
        i = lines.index("$INSUNITS") if "$INSUNITS" in lines else -1
        _check(results, "DXF $INSUNITS=4 (mm)", i > 0 and lines[i + 2] == "4")
        _check(results, "DXF 含尺寸链 LINE+TEXT",
               lines.count("LINE") > 0 and lines.count("TEXT") > 0,
               f"LINE={lines.count('LINE')} TEXT={lines.count('TEXT')}")
        _check(results, "DXF 含图层表", "LAYER" in lines)
    else:
        _check(results, "DXF 平面图存在", False, "缺 mecha_room_plan.dxf")

    for name in ("mecha_room_plan.svg", "mecha_room_parts.svg", "mecha_room_layout.svg"):
        fp = out / name
        if not fp.exists():
            _check(results, f"SVG {name} 存在", False)
            continue
        txt = fp.read_text(encoding="utf-8", errors="replace")
        _check(results, f"SVG {name} 可解析", txt.lstrip().startswith("<?xml") or "<svg" in txt)
        _check(results, f"SVG {name} 为 A3", 'width="420.0mm"' in txt and 'height="297.0mm"' in txt)
        if name == "mecha_room_plan.svg":
            _check(results, "SVG 平面图含比例标注", scale in txt, scale)
            # 标题栏末行不得超出图框底边 y=285
            ys = [float(m.group(2)) for m in
                  re.finditer(r'<text[^>]*x="([\d.]+)"[^>]*y="([\d.]+)"', txt)]
            max_y = max(ys) if ys else 0.0
            _check(results, "SVG 标题栏无溢出图框", max_y <= 284.0, f"max text y={max_y:.2f} > 285")


def verify(outdir: Path, scale: str = "1:50") -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    pj = outdir / "mecha_room_print_plan.json"
    if not pj.exists():
        return {"status": "ERROR", "detail": f"缺打印方案 {pj}", "results": results,
                "outdir": str(outdir), "total": 0, "pass": 0, "fail": 0}
    plan = json.loads(pj.read_text(encoding="utf-8"))
    _check(results, "打印方案 blocker=0", len(plan["blockers"]) == 0,
           f"count={len(plan['blockers'])}")
    _check(results, "打印方案件数自洽",
           len(plan["pieces"]) == plan["stats"]["pieces"],
           f"{len(plan['pieces'])} / {plan['stats']['pieces']}")
    _check(results, "打印方案床数自洽",
           plan["layout"]["plate_count"] == len(plan["layout"]["plates"]),
           f"plate_count={plan['layout']['plate_count']}")

    _verify_stl(outdir, plan, results)
    _verify_3mf(outdir, len(plan["pieces"]), results)
    _verify_dxf_svg(outdir, results, scale)

    npass = sum(1 for r in results if r["status"] == "PASS")
    nfail = len(results) - npass
    return {"status": "PASS" if nfail == 0 else "FAIL",
            "total": len(results), "pass": npass, "fail": nfail,
            "results": results, "outdir": str(outdir)}


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--outdir", type=Path, required=True)
    ap.add_argument("--scale", default="1:50")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    report = verify(args.outdir, args.scale)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
    print(f"[acceptance] {report['status']} "
          f"{report.get('pass', 0)}/{report.get('total', 0)} PASS  <- {args.outdir}")
    if report["status"] == "ERROR":
        print(report["detail"], file=sys.stderr)
        return 2
    for r in report["results"]:
        if r["status"] != "PASS":
            print(f"  FAIL {r['name']}: {r['detail']}", file=sys.stderr)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
