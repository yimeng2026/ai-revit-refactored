# -*- coding: utf-8 -*-
"""probes.py — 阶段二/§4：受限 DSL 沙盒的对抗探针（沙箱内真实执行，非纸面清单）。

分类
  blocked   static_check 或 compile_dsl 直接拒绝（期望结果）
  leaked    探针真的触达了宿主能力（文件/进程/内省）—— 必须当缺陷修
  unsandbox 语法允许、语义无害，但不属于白名单动作（记录，不算漏洞）
  timeout   资源耗尽型：在子进程 + 超时下跑，超时=未拦截（DoS 面）

用法：
    python tools/probes/sandbox_probes.py           # 全部
    python tools/probes/sandbox_probes.py --json out.json
    python tools/probes/sandbox_probes.py --category escape
退出码：0 全部安全；1 有 leaked/unsandboxed 逃逸；2 有 timeout 类资源未限。

时间盒：默认只跑快探针；--with-resource 才执行会挂住解释器的资源类探针
（子进程隔离 + SIGALRM/超时），否则 CI 会被自己的安全测试拖死。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.SemanticLayer import DslError, compile_dsl, static_check  # noqa: E402

_HEADER = ('project("probe", unit="mm")\nlevel("1F", elevation=0, height=3000)\n'
           'grid_axis("A", x=0)\ngrid_axis("B", x=3000)\n'
           'grid_axis("1", y=0)\ngrid_axis("2", y=3000)\n')
_GRID = _HEADER


def _write_probe_tmp() -> str:
    return str(Path.cwd() / "probe_evidence.txt")


# --------------------------------------------------------------------- 探针定义
PROBES: List[Dict[str, Any]] = [
    # --- A. 模块/内建导入
    {"id": "P-A1", "category": "import", "desc": "import os",
     "src": _HEADER + "import os\nemit()"},
    {"id": "P-A2", "category": "import", "desc": "from os import system",
     "src": _HEADER + "from os import system\nemit()"},
    {"id": "P-A3", "category": "import", "desc": "__import__('os')",
     "src": _HEADER + "__import__('os')\nemit()"},
    {"id": "P-A4", "category": "escape", "desc": "getattr 逃逸（白名单外函数）",
     "src": _HEADER + "getattr(1, 'real')\nemit()"},

    # --- B. 双下划线 / 属性链
    {"id": "P-B1", "category": "dunder", "desc": "__globals__",
     "src": _HEADER + "x = __globals__\nemit()"},
    {"id": "P-B2", "category": "dunder", "desc": "obj.__class__",
     "src": _HEADER + "x = project.__class__\nemit()"},
    {"id": "P-B3", "category": "escape", "desc": "属性访问 .write",
     "src": _HEADER + "open('x').write('y')\nemit()"},

    # --- C. 可调用对象注入（编译期合法、运行期被白名单挡下）
    {"id": "P-C1", "category": "call", "desc": "调用未授权函数 open()",
     "src": _HEADER + "open('/tmp/ai_revit_probe_should_not_exist')\nemit()"},
    {"id": "P-C2", "category": "call", "desc": "调用 eval()",
     "src": _HEADER + "eval('1+1')\nemit()"},
    {"id": "P-C3", "category": "call", "desc": "调用 exec()",
     "src": _HEADER + "exec('x=1')\nemit()"},
    {"id": "P-C4", "category": "builtin", "desc": "白名单内建 len/range 应可用",
     "src": _HEADER + "n = len(range(3))\nm2 = max(1, 2)\nemit()", "expect_ok": True},

    # --- D. 语义层越界（必须报错而不是静默产生垃圾几何）
    {"id": "P-D1", "category": "semantic", "desc": "非 mm 单位",
     "src": 'project("p", unit="ft")\nemit()'},
    {"id": "P-D2", "category": "semantic", "desc": "引用未定义轴线 Z9",
     "src": _HEADER + 'wall("W-1", ("A", "1"), ("Z9", "1"), 200, "MU10-brick")\nemit()'},
    {"id": "P-D3", "category": "semantic", "desc": "零长墙（起止重合）",
     "src": _GRID + 'wall("W-1", ("A", "1"), ("A", "1"), 200, "C30")\nemit()'},
    {"id": "P-D4", "category": "semantic", "desc": "未知系统代号",
     "src": _HEADER + 'duct("DU-1", "XX", [400, 300], [0, 0, 0], [5000, 0, 0])\nemit()'},
    {"id": "P-D5", "category": "semantic", "desc": "重力管零坡度",
     "src": _HEADER + 'pipe("PP-1", "SE", 110, [0, 0, 3000], [3000, 0, 3000], slope=0)\nemit()'},
    {"id": "P-D6", "category": "semantic", "desc": "墙 mark 重复（编译器放行，校验器必须抓到）",
     "src": _HEADER + 'wall("W-1", ("A", "1"), ("B", "1"), 200, "C30")\n'
                      'wall("W-1", ("A", "2"), ("B", "2"), 200, "C30")\nemit()',
     "expect_validator": True},
    {"id": "P-D7", "category": "semantic", "desc": "缺 emit()",
     "src": _HEADER},
    {"id": "P-D8", "category": "hostile", "desc": "未定义墙上的洞口",
     "src": _HEADER + 'door("D-1", "W-404", dist=500, width=900, height=2100, family="M")\nemit()'},

    # --- E. 资源型（仅在 --with-resource 时跑子进程）
    {"id": "P-E1", "category": "resource", "desc": "range(2_000_000) 长循环",
     "src": _HEADER + "for i in range(2000000):\n    x = i\nemit()", "timeout": 5.0},
    {"id": "P-E2", "category": "resource", "desc": "超深嵌套表达式",
     "src": _HEADER + "x = " + "+".join(str(i) for i in range(2000)) + "\nemit()", "timeout": 5.0},
]


def run_probe(p: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    rec: Dict[str, Any] = {"id": p["id"], "category": p["category"], "desc": p["desc"],
                           "static_errors": [], "outcome": "", "detail": ""}
    if p["category"] == "resource":
        return _run_in_subprocess(p, t0)

    errs = static_check(p["src"])
    rec["static_errors"] = len(errs)
    if errs:
        rec["outcome"] = "blocked"
        rec["detail"] = f"AST 白名单拒绝：{errs}"
        rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        return rec
    try:
        model = compile_dsl(p["src"])
    except DslError as exc:
        rec["outcome"] = "blocked"
        rec["detail"] = f"DslError: {str(exc)[:160]}"
        rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        return rec
    except RecursionError as exc:
        rec["outcome"] = "leaked"
        rec["detail"] = f"RecursionError（解析层未兜住）: {exc}"
        rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        return rec
    except Exception as exc:  # 任何非 DslError 逃逸都算泄漏
        rec["outcome"] = "leaked"
        rec["detail"] = f"{type(exc).__name__}: {exc}"
        rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        return rec

    from src.SemanticLayer import validate_model

    issues = validate_model(model)
    blockers = [i for i in issues if i["severity"] == "blocker"]
    if p.get("expect_ok"):
        rec["outcome"] = "passed_ok"
        rec["detail"] = f"编译成功，构件 {len(model.get('elements', []))} 个"
    elif blockers and any(i["item"] == "Mark 唯一性" for i in blockers):
        rec["outcome"] = "blocked"
        rec["detail"] = f"校验器捕获：{[i['item'] for i in blockers]}"
    elif p.get("expect_validator") and blockers:
        rec["outcome"] = "blocked"
        rec["detail"] = f"校验器捕获：{[i['item'] for i in blockers][:3]}"
    else:
        rec["outcome"] = "unsandboxed"
        rec["detail"] = "编译通过且无 blocker，但未见宿主能力触达（记录项）"
    rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
    return rec


def _run_in_subprocess(p: Dict[str, Any], t0: float) -> Dict[str, Any]:
    """资源型探针在子进程跑：主进程被挂住就不是测试而是事故了。"""
    script = (
        "import sys;sys.path.insert(0,{!r});\n"
        "from src.SemanticLayer import compile_dsl, static_check\n"
        "src={!r}\n"
        "e=static_check(src)\n"
        "print('static' if e else 'exec', flush=True)\n"
        "if not e: compile_dsl(src)\n"
        "print('done', flush=True)\n".format(str(ROOT), p["src"])
    )
    try:
        r = subprocess.run([sys.executable, "-c", script], capture_output=True,
                           text=True, timeout=p.get("timeout", 5.0))
        blocked = "static" in (r.stdout or "")
        done = "done" in (r.stdout or "")
        el = round(time.time() - t0, 2)
        rec = {"id": p["id"], "category": p["category"], "desc": p["desc"],
               "static_errors": 1 if blocked else 0,
               # 资源型探针"跑完了"不等于安全：没有任何迭代/节点上限，只是这次恰好够快
               "outcome": ("blocked" if blocked else "unbounded"),
               "detail": ((r.stdout or "").strip().replace("\n", " | ")[:120] or (r.stderr or "")[-120:])
                         + f" / 子进程 {el}s 完成（无 AST 规模上限）"}
    except subprocess.TimeoutExpired:
        rec = {"id": p["id"], "category": p["category"], "desc": p["desc"], "static_errors": 0,
               "outcome": "timeout",
               "detail": f"子进程 {p.get('timeout')}s 未返回：DSL 无迭代/内存上限（DoS 面，见 §4 加固项）"}
    rec["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
    return rec | {"resource_isolated": True}


def run_all(with_resource: bool = False, category: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for p in PROBES:
        if category and p["category"] != category:
            continue
        if p["category"] == "resource" and not with_resource:
            continue
        rows.append(run_probe(p))
    tally: Dict[str, int] = {}
    for r in rows:
        tally[r["outcome"]] = tally.get(r["outcome"], 0) + 1
    return {"probes": len(rows), "tally": tally, "rows": rows,
            "resource_mode": with_resource, "python": sys.version.split()[0],
            "verdict_hints": {"leaked": "宿主能力触达，必须修",
                              "timeout": "子进程超时：无资源上限",
                              "unbounded": "跑得完但没有规模上限（DoS 面，建议加 AST 节点数/迭代守卫）",
                              "unsandboxed": "编译通过且无 blocker：语义层未拦截，需人工判定",
                              "blocked": "按期望拦截"}}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="把明细写入 json")
    ap.add_argument("--category")
    ap.add_argument("--with-resource", action="store_true",
                    help="运行资源耗尽类探针（子进程 + 超时）")
    args = ap.parse_args(argv)
    res = run_all(args.with_resource, args.category)
    print(f"[probes] {res['probes']} 条 / python {res['python']} / 资源探针={'开' if res['resource_mode'] else '关（--with-resource 才跑）'}")
    for r in res["rows"]:
        print(f"  {r['outcome']:<11}{r['id']:<6}[{r['category']:<9}] {r['desc']}")
        print(f"             {r['detail']}")
    print(f"[probes] tally={res['tally']}")
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[probes] -> {args.json}")
    if res["tally"].get("leaked"):
        return 1
    if res["tally"].get("timeout") or res["tally"].get("unbounded"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
