# -*- coding: utf-8 -*-
"""bench.py — 阶段二/§4：DSL 生成基准台架（可插拔 backend，默认离线零依赖）。

这个台架**只做三件事**，且都可复核：
  1. 从 tasks/*.task.json 读需求（自然语言 requirement + 期望计数 expected）；
  2. 用 backend 产生 DSL 文本 —— 默认 `rules`：把需求里的尺寸/房间数关键词落到 DSL 模板，
     完全离线、确定性、可 diff；换 LLM 时 `--backend llm --llm-command FILE`；
  3. 评分：static_check（AST 白名单）→ compile_dsl → validate_model（无 blocker）
     → 期望计数误差（轴线数/墙数/洞口数）→ 逐条 pass/fail + 汇总。

护栏：
  * 只有真正能跑的才计入 pass；未实现/未接通的后端**不产生分数**（直接报错退出）。
  * expected 与实际计数都用同一段代码算，避免"看着对"。

用法：
  python tools/bench/bench.py --tasks tools/bench/tasks --backend rules
  python tools/bench/bench.py --backend llm --llm-command my_wrapper.py   # 见文档
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.SemanticLayer import DslError, compile_dsl, static_check, validate_model  # noqa: E402

DEFAULT_H = 3600.0


# --------------------------------------------------------------------- backend
def backend_rules(requirement: str) -> str:
    """确定性关键词 -> DSL。这是台架的"地板"，不代表任何 LLM 的成绩。

    房间按开间**逐间四面独立成墙**，不是长外墙 + 隔墙：
    validator 的第 8-10 项用墙段端点首尾相接判断房间闭合，
    长外墙 + 中间隔墙的写法必然报 blocker（这里踩过，写成契约锁住）。

    关键词：柱距/轴距/开间 N、N 间房间、每间 N 门 / 共 N 门、每间 N 窗 / 共 N 窗、走廊。
    """
    text = requirement.lower()
    axis = 6000
    m = re.search(r"(?:柱距|轴距|开间|axis|span)[^0-9]{0,6}(\d{3,5})", text)
    if m:
        axis = int(m.group(1))
    rooms = 1
    m = re.search(r"(\d+)\s*(?:间|个)?\s*(?:房间|room)", text)
    if m:
        rooms = max(1, int(m.group(1)))

    def per_room(kind: str, default: int) -> int:
        m2 = re.search(r"每间\s*(\d+)\s*(?:个|樘)?\s*" + kind, text)
        if m2:
            return int(m2.group(1))
        m3 = re.search(r"共\s*(\d+)\s*(?:个|樘)?\s*" + kind, text)
        if m3:
            return max(1, round(int(m3.group(1)) / rooms))
        m4 = re.search(r"(\d+)\s*(?:个|樘)?\s*" + kind, text)
        if m4:
            return int(m4.group(1))
        return default if re.search(kind, text) else 0

    doors = per_room(r"(?:门|door)", 1)
    windows = per_room(r"(?:窗|window)", 1)
    depth = 1800 if ("走廊" in text or "corridor" in text) else max(axis, 3000)
    dw = 1000 if doors else 0
    nw = 1500 if windows else 0

    lines = ['project("bench", unit="mm")', f'level("1F", elevation=0, height={DEFAULT_H:g})']
    for i in range(rooms + 1):
        lines.append(f'grid_axis("X{i}", x={axis * i})')
    lines.append('grid_axis("Y0", y=0)')
    lines.append(f'grid_axis("Y1", y={depth})')

    door_seq = 0
    win_seq = 0
    for i in range(rooms):
        w_s, w_w, w_n, w_e = f"W-S{i + 1}", f"W-W{i + 1}", f"W-N{i + 1}", f"W-E{i + 1}"
        thick = 200 if i == 0 else 100
        mat = "MU10-brick" if i == 0 else "AAC-A5.0"
        lines.append(f'wall("{w_s}", ("X{i}", "Y0"), ("X{i + 1}", "Y0"), 200, "MU10-brick", level="1F")')
        lines.append(f'wall("{w_w}", ("X{i}", "Y1"), ("X{i}", "Y0"), {thick}, "{mat}", level="1F")')
        lines.append(f'wall("{w_n}", ("X{i + 1}", "Y1"), ("X{i}", "Y1"), 200, "MU10-brick", level="1F")')
        mat_e = "MU10-brick" if i == rooms - 1 else "AAC-A5.0"
        lines.append(f'wall("{w_e}", ("X{i + 1}", "Y0"), ("X{i + 1}", "Y1"), 200, '
                     f'"{mat_e}", level="1F")')
        for k in range(doors):
            door_seq += 1
            d = max(200, min(int(axis * (k + 1) / (doors + 1)) - dw // 2, axis - dw - 200))
            lines.append(f'door("D-{door_seq:02d}", "{w_s}", dist={d}, width={dw}, height=2100, '
                         f'family="M{dw // 100:02d}21")')
        for k in range(windows):
            win_seq += 1
            d = max(200, min(int(axis * (k + 1) / (windows + 1)) - nw // 2, axis - nw - 200))
            lines.append(f'window("N-{win_seq:02d}", "{w_n}", dist={d}, sill=900, width={nw}, '
                         f'height=1500, family="C{nw // 100:02d}15")')
        lines.append(f'room("R-{i + 1:02d}", ["{w_s}", "{w_w}", "{w_n}", "{w_e}"], min_area=1.0)')
    lines.append("emit()")
    return "\n".join(lines)


def backend_llm(requirement: str, command: List[str], timeout: float = 120.0) -> str:
    """通过外部命令调用模型：stdin 收需求，stdout 出 DSL（含 ``` 也会被剥掉）。"""
    if not command:
        raise SystemExit("--backend llm 需要 --llm-command（例如 --llm-command llm.py）；"
                         "未接通后端不参与评分。")
    r = subprocess.run(command, input=requirement, capture_output=True, text=True,
                       timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"llm backend 退出码 {r.returncode}: {r.stderr[:200]}")
    out = r.stdout.strip()
    fence = re.search(r"```(?:python)?\s*(.+?)```", out, re.S)
    if fence:
        out = fence.group(1).strip()
    return out


# --------------------------------------------------------------------- scoring
def scores(dsl: str, expected: Dict[str, Any]) -> Dict[str, Any]:
    s: Dict[str, Any] = {"static_ok": False, "compile_ok": False, "no_blocker": False,
                         "counts_ok": False, "pass": False, "detail": ""}
    errs = static_check(dsl)
    s["static_ok"] = not errs
    if errs:
        s["detail"] = f"AST: {errs[:3]}"
        return s
    try:
        model = compile_dsl(dsl)
    except (DslError, Exception) as exc:  # noqa: BLE001
        s["detail"] = f"编译失败 {type(exc).__name__}: {str(exc)[:160]}"
        return s
    s["compile_ok"] = True
    issues = validate_model(model)
    blockers = [i for i in issues if i["severity"] == "blocker"]
    s["no_blocker"] = not blockers
    s["blockers"] = [f"{i['item']}: {i['note']}" for i in blockers][:5]
    got = {"axes": len(model.get("axes", {})),
           "walls": sum(1 for e in model.get("elements", []) if e.get("type") == "wall"),
           "rooms": len(model.get("rooms", [])),
           "openings": sum(len(e.get("openings", [])) for e in model.get("elements", []))}
    s["counts"] = got
    tol = expected.get("counts_tolerance", {})
    s["counts_ok"] = all(got[k] >= v - tol.get(k, 0) for k, v in expected.items() if k != "counts_tolerance")
    s["pass"] = s["static_ok"] and s["compile_ok"] and s["no_blocker"] and s["counts_ok"]
    if not s["pass"] and not s["detail"]:
        s["detail"] = f"no_blocker={s['no_blocker']} counts_ok={s['counts_ok']} got={got}"
    return s


def run(tasks: List[Dict[str, Any]], backend: str, llm_command: Optional[List[str]] = None) -> Dict[str, Any]:
    rows = []
    for t in tasks:
        t0 = time.time()
        try:
            dsl = backend_rules(t["requirement"]) if backend == "rules" else \
                backend_llm(t["requirement"], llm_command or [])
        except Exception as exc:  # noqa: BLE001
            rows.append({"task": t["id"], "error": f"backend: {type(exc).__name__}: {exc}",
                         "scores": {"pass": False}})
            continue
        sc = scores(dsl, t.get("expected", {}))
        sc["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        rows.append({"task": t["id"], "backend": backend, "scores": sc,
                     "dsl_chars": len(dsl), "dsl_lines": dsl.count("\n") + 1})
    n = len(rows) or 1
    def rate(key):
        return round(sum(1 for r in rows if r["scores"].get(key)) / n, 3)
    return {"tasks": len(rows), "backend": backend,
            "metrics": {"static_ok_rate": rate("static_ok"), "compile_ok_rate": rate("compile_ok"),
                        "no_blocker_rate": rate("no_blocker"), "counts_ok_rate": rate("counts_ok"),
                        "pass_rate": rate("pass")},
            "rows": rows}


BAD_SAMPLES = [
    # 评分器自检：这三段必须判 FAIL。若它们被判 PASS，分数就没有意义。
    {"why": "AST 白名单外调用", "dsl": 'project("x", unit="mm")\nopen("/tmp/x")\nemit()'},
    {"why": "非 mm 单位", "dsl": 'project("x", unit="ft")\nemit()'},
    {"why": "重复 mark 导致 blocker",
     "dsl": 'project("x", unit="mm")\nlevel("1F", elevation=0, height=3000)\n'
            'grid_axis("A", x=0)\ngrid_axis("B", x=3000)\ngrid_axis("1", y=0)\n'
            'wall("W-1", ("A", "1"), ("B", "1"), 200, "C30")\n'
            'wall("W-1", ("A", "1"), ("B", "1"), 200, "C30")\nemit()'},
]


def selftest() -> int:
    print("[bench] 评分器自检（这些必须全部判 FAIL）")
    bad = 0
    for b in BAD_SAMPLES:
        sc = scores(b["dsl"], {})
        flag = "PASS(!!)" if sc["pass"] else "FAIL(ok)"
        print(f"  {flag}  {b['why']}")
        if sc["pass"]:
            bad += 1
    if bad:
        print(f"[bench] 评分器不可信：{bad} 个坏样本被判通过", file=sys.stderr)
        return 1
    print("[bench] 评分器可信：坏样本全部拒绝")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tasks", default=str(ROOT / "tools" / "bench" / "tasks"))
    ap.add_argument("--backend", choices=["rules", "llm"], default="rules")
    ap.add_argument("--llm-command", nargs="*", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--selftest", action="store_true", help="只验评分器本身")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    files = sorted(Path(args.tasks).glob("*.task.json"))
    if not files:
        print(f"没有任务文件：{args.tasks}/*.task.json", file=sys.stderr)
        return 2
    tasks = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    res = run(tasks, args.backend, args.llm_command)
    print(f"[bench] backend={res['backend']} tasks={res['tasks']} metrics={res['metrics']}")
    for r in res["rows"]:
        flag = "PASS" if r["scores"].get("pass") else "FAIL"
        extra = r.get("error") or r["scores"].get("detail") or ""
        print(f"  {flag} {r['task']:<12} lines={r.get('dsl_lines', '-'):>4} "
              f"counts={r['scores'].get('counts', {})} {('— ' + extra) if extra else ''}")
    if args.out:
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[bench] -> {args.out}")
    return 0 if res["metrics"]["pass_rate"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
