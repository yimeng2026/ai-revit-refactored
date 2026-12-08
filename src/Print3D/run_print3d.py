# -*- coding: utf-8 -*-
"""run_print3d.py — 一条命令：AI 产物 -> 3D 打印包（3MF/STL/图纸/方案）。

用法：
    python src/Print3D/run_print3d.py                         # examples/mecha_room.dsl, 1:50, Bambu A1
    python src/Print3D/run_print3d.py my.dsl --scale 1:20 --printer voron_350 --outdir out/print
    python src/Print3D/run_print3d.py model.json --list-printers
退出码：0 可打印；3 有 blocker（幅面/壁厚/水密…）；4 前置不满足（blocker 语义模型等）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.Print3D import pipeline, printers  # noqa: E402
from src.Print3D.gate import PrintGate, sha256_file, GateError  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    # 跨平台稳健：中文 Windows 控制台默认 gbk，遇到不可编码字符(如 ³/某些符号)不应崩溃。
    # 仅降级不可编码字符(errors=replace)，保留 locale 编码使中文输出在父进程仍按 gbk 正确解码。
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src", nargs="?", default=str(REPO_ROOT / "examples" / "mecha_room.dsl"))
    ap.add_argument("--outdir", default=str(REPO_ROOT / "examples" / "print"))
    ap.add_argument("--stem", default="mecha_room")
    ap.add_argument("--printer", default="bambu_a1")
    ap.add_argument("--material", default="PLA")
    ap.add_argument("--scale", default="1:50", help='如 "1:50" 或 0.02')
    ap.add_argument("--layer-mm", type=float, default=0.2)
    ap.add_argument("--perimeters", type=int, default=3)
    ap.add_argument("--infill", type=float, default=0.15)
    ap.add_argument("--nozzle", type=float, default=None)
    ap.add_argument("--prefer", choices=["fast", "sturdy", "no_supports"], default="fast")
    ap.add_argument("--include", default=",".join(pipeline.PRINTABLE),
                    help="参与打印的构件类型，逗号分隔（默认不含 room）")
    ap.add_argument("--list-printers", action="store_true")
    ap.add_argument("--json", action="store_true", help="打印方案 json 到 stdout")
    ap.add_argument("--dispatch", action="store_true",
                    help="发送前安全门干跑：校验批准是否仍有效（哈希/过期），不调用任何真实设备")
    args = ap.parse_args(argv)

    if args.list_printers:
        for k, v in printers.PRINTERS.items():
            print(f"{k:<18} {v['name']:<28} {v['tech']:<6} 床 {'×'.join(str(x) for x in v['build'])}mm"
                  f" 喷嘴 {v['nozzle']}mm 层厚 {v['layers'][0]}-{v['layers'][1]}mm")
        for k, v in printers.MATERIALS.items():
            print(f"材料 {k:<8} 密度 {v['density_g_cm3']} g/cm3 最小喷嘴 {v['nozzle_min']}mm")
        return 0
    includes = [i.strip() for i in args.include.split(",") if i.strip()]
    rc = pipeline.run(Path(args.src), Path(args.outdir), printer=args.printer,
                      material=args.material, scale=args.scale, layer_mm=args.layer_mm,
                      perimeters=args.perimeters, infill=args.infill, nozzle=args.nozzle,
                       include=includes, prefer=args.prefer, stem=args.stem)

    # 发送前安全门：打印包生成后，对 print_plan 建立"绑定哈希+时间戳"的批准（有 blocker 则不批准）
    pj = Path(args.outdir) / f"{args.stem}_print_plan.json"
    gate = PrintGate(str(Path(args.outdir) / f"{args.stem}_gate.json"))
    if pj.exists():
        try:
            blockers = json.loads(pj.read_text(encoding="utf-8"))["stats"]["blockers"]
        except Exception:
            blockers = -1
        if blockers == 0:
            rec = gate.approve(args.stem, str(pj))
            print(f"[gate] 已批准 {args.stem}：绑定 print_plan SHA256={rec['file_sha256'][:16]}… "
                  f"有效期 {int(rec['expires_at']-rec['approved_at'])}s（改文件/过期即作废）")
        else:
            print(f"[gate] 存在 blocker={blockers}，不生成批准（拒绝进入发送）", file=sys.stderr)

    if args.dispatch:
        # 干跑：只校验批准是否仍有效，绝不调用真实 sender（无设备时不假装发送）
        try:
            gate._check_approval(args.stem, str(pj))
            print("[gate] dispatch 干跑：批准有效（哈希一致、未过期）。真实发送需注入设备 sender。")
        except GateError as e:
            print(f"[gate] dispatch 干跑被拒：{e}", file=sys.stderr)
            return 5

    if args.json:
        if pj.exists():
            print(pj.read_text(encoding="utf-8"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
