# -*- coding: utf-8 -*-
"""run_acceptance.py — 一条命令跑完可自动化的验收项，汇总 PASS/FAIL/NOT_VERIFIED。

自动项：仓库审计 + 全量单测 + Print3D 全流程 + 独立产物读回
       + 算量/加工读回 + 渲染视觉门禁（有 Blender 时）。
需真机项（Revit 编译/实机、真实 CAD、WebGL 像素）一律标 NOT_VERIFIED，
不冒充通过。无 Blender 时渲染项也标 NOT_VERIFIED，不让 CI 变红。

用法：
    python tools/acceptance/run_acceptance.py
    python tools/acceptance/run_acceptance.py --json acceptance_report.json
退出码：0 全部自动项 PASS；1 有自动项 FAIL。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from tools.acceptance.audit_repository import audit as audit_repo  # noqa: E402
from tools.acceptance.verify_artifacts import verify as verify_artifacts  # noqa: E402

NOT_VERIFIED = [
    {"item": "WebGL 像素级交互/点选", "reason": "需有 GPU 的真实浏览器；沙箱无 WebGL 上下文"},
    {"item": "DXF 在真实 CAD 打开", "reason": "需 AutoCAD/LibreCAD；已做结构级读回≠CAD 兼容"},
    {"item": "Revit 2022-2026 编译", "reason": "需 Windows + .NET SDK + RevitAPI.dll"},
    {"item": "Revit 实机加载/保存重开", "reason": "需真机 Revit 环境"},
    {"item": "切片与 G-code", "reason": "未实现；耗材/工时为解析估算，以切片软件为准"},
]


def _run(cmd: List[str]) -> Dict[str, Any]:
    try:
        r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=600)
        return {"cmd": " ".join(cmd), "exit": r.returncode,
                "stdout_tail": r.stdout[-1500:], "stderr_tail": r.stderr[-1500:]}
    except Exception as e:
        return {"cmd": " ".join(cmd), "exit": -1, "error": str(e)}


def run() -> Dict[str, Any]:
    sections: Dict[str, Any] = {}
    all_ok = True

    sections["repository"] = audit_repo()
    all_ok &= sections["repository"]["status"] == "PASS"

    ut = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests/unit"])
    # unittest 把测试结果写到 stderr，判定必须同时看两个流
    ut_ok = ut["exit"] == 0 and "OK" in (ut["stderr_tail"] + ut["stdout_tail"])
    sections["unit_tests"] = {"status": "PASS" if ut_ok else "FAIL", **ut}
    all_ok &= ut_ok

    with tempfile.TemporaryDirectory(prefix="acceptance_") as d:
        out = Path(d)
        pr = _run([sys.executable, "-m", "src.Print3D.run_print3d",
                   "--outdir", str(out), "--scale", "1:50"])
        pr_ok = pr["exit"] == 0
        sections["print3d_pipeline"] = {"status": "PASS" if pr_ok else "FAIL", **pr}
        all_ok &= pr_ok
        if pr_ok:
            sections["artifacts"] = verify_artifacts(out, "1:50")
            all_ok &= sections["artifacts"]["status"] == "PASS"
        else:
            sections["artifacts"] = {"status": "NOT_VERIFIED", "reason": "Print3D 流程失败"}

    # 实用化：工程量清单（独立读回，核对分部汇总与几何对账）
    with tempfile.TemporaryDirectory(prefix="acceptance_boq_") as d:
        out = Path(d)
        r = _run([sys.executable, "-m", "src.QuantityTakeoff.run_takeoff",
                  "--outdir", str(out)])
        ok = r["exit"] == 0
        if ok:
            tk = json.loads((out / "boq.json").read_text(encoding="utf-8"))
            item_sum = sum(i["volume_m3"] for i in tk["items"])
            group_sum = sum(g["volume_m3"] for g in tk["groups"])
            ok = (tk["schema"] == "ai-revit.takeoff/1"
                  and abs(item_sum - group_sum) < 1e-4
                  and tk["reconciliation"]["status"] != "FAIL"
                  and (out / "boq.csv").exists() and (out / "boq.svg").exists())
        sections["quantity_takeoff"] = {"status": "PASS" if ok else "FAIL", **r}
        all_ok &= ok

    # 实体化：1:1 加工清单（独立读回，核对逐墙体积守恒）
    with tempfile.TemporaryDirectory(prefix="acceptance_fab_") as d:
        out = Path(d)
        r = _run([sys.executable, "-m", "src.Fabrication.run_fabrication",
                  "--outdir", str(out)])
        ok = r["exit"] == 0
        if ok:
            cl = json.loads((out / "cutlist.json").read_text(encoding="utf-8"))
            ok = (cl["schema"] == "ai-revit.cutlist/1"
                  and cl["reconciliation"]["status"] == "PASS"
                  and all(w["status"] == "PASS" for w in cl["by_wall"])
                  and all(p["cut_length_mm"] > 0 and p["cut_height_mm"] > 0
                          for p in cl["pieces"])
                  and (out / "cutlist.csv").exists() and (out / "cutlist.svg").exists())
        sections["fabrication"] = {"status": "PASS" if ok else "FAIL", **r}
        all_ok &= ok

    # 表现层：Blender 无头渲染 + 视觉门禁。
    # 有 Blender 且门禁 FAIL -> FAIL；无 Blender -> NOT_VERIFIED（不冒充通过，也不让 CI 变红）。
    with tempfile.TemporaryDirectory(prefix="acceptance_render_") as d:
        r = _run([sys.executable, "-m", "src.RenderEvidence.run_render",
                  "--outdir", str(Path(d) / "render")])
        rep_path = Path(d) / "render" / "render_evidence.json"
        rep = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
        st = rep.get("status", "FAIL")
        sections["render_evidence"] = {"status": st,
                                       "reason": rep.get("reason", ""),
                                       "gate": rep.get("gate"),
                                       "exit": r["exit"]}
        if st == "FAIL":
            all_ok = False

    # WebGL 像素级交互现在由 Blender 无头多视角渲染 + 视觉门禁部分覆盖，
    # 但仍不能等同于「有 GPU 的真实浏览器交互」，故原 NOT_VERIFIED 项保留并更正说明。
    NOT_VERIFIED[0] = {
        "item": "WebGL 真实浏览器像素/交互",
        "reason": "沙箱无 WebGL 上下文；已用 Blender 无头渲染+视觉门禁覆盖构图/曝光/裁切，但不等于浏览器交互",
    }
    sections["not_verified"] = NOT_VERIFIED
    return {"status": "PASS" if all_ok else "FAIL", "sections": sections}


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    report = run()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
    print(f"[acceptance] 总体 {report['status']}")
    for k, v in report["sections"].items():
        if isinstance(v, dict) and "status" in v:
            print(f"  {k}: {v['status']}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
