# -*- coding: utf-8 -*-
"""selftest.py —— 用**真实 HTTP** 复跑 Verify-RevitBridge.ps1 的验收步骤（跨平台）。

为什么需要它：PowerShell 脚本只能在有 pwsh 的机器上跑；而阶段一验收脚本里最要命的两件事
（5.1 上 -SkipHttpErrorCheck 被 try/catch 吞成假 PASS、单位断言写死 $true）
恰恰是"没人能在 Linux 上发现"的缺陷。本脚本与 ps1 逐步对应，任何人在任何平台
都能先跑它再跑 ps1，两边的结论必须一致。

用法：
    python tools/mock_bridge/selftest.py                 # 自带 mock（无需 Revit）
    python tools/mock_bridge/selftest.py --host 127.0.0.1 --port 9876 --token <真机 token>
    python tools/mock_bridge/selftest.py --json

退出码 0=全 PASS；1=有 FAIL。真机模式下 FAIL 只是说明对端 Add-in 版本或模型状态不符，
不等于 Revit 有问题——所以输出里始终标明对端是不是 mock。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.Contract.planhash import plan_hash  # noqa: E402

PS1 = ROOT / "tools" / "verify_revit" / "Verify-RevitBridge.ps1"


def http(method: str, url: str, token: Optional[str] = None, body: Any = None,
         timeout: float = 10.0) -> Tuple[int, Dict[str, Any], str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, _json(raw), raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        return e.code, _json(raw), raw


def _json(raw: str) -> Dict[str, Any]:
    try:
        return json.loads(raw)
    except Exception:
        return {"_raw": raw[:200]}


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def steps(base: str, token: str, commit: bool = False) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def step(name: str, ok: bool, detail: str) -> None:
        out.append({"step": name, "ok": bool(ok), "detail": detail})

    tok = token or os.getenv("REVIT_TOKEN") or ""
    if not tok:
        win = Path(os.getenv("APPDATA", str(Path.home()))) / "AiRevitAddin" / "token.txt"
        if win.exists():
            tok = win.read_text(encoding="utf-8").strip()
    step("token 就绪", len(tok) > 0, f"len={len(tok)}")

    code, ping, _ = http("GET", f"{base}/ping")
    step("/ping 在线", code == 200 and ping.get("status") == "ok", f"status={ping.get('status')} port={ping.get('port')}")

    code, _b, _ = http("GET", f"{base}/list_walls?limit=1")
    step("缺 token -> 401", code == 401, f"HTTP {code}")
    code, _b, _ = http("GET", f"{base}/list_walls?limit=1", token="deliberately-wrong")
    step("错误 token -> 401", code == 401, f"HTTP {code}")

    code, meta, _ = http("GET", f"{base}/meta", token=tok)
    uc = (meta or {}).get("unit_contract", {})
    step("GET /meta 契约自描述",
         code == 200 and uc.get("project_system") == "metric"
         and "meter" in str(uc.get("read_unit", "")) and "millimeter" in str(uc.get("input_unit", "")),
         f"system={uc.get('project_system')} read={uc.get('read_unit')} input={uc.get('input_unit')}")
    step("契约声明 Revit 内部=英尺", "foot" in str(uc.get("revit_internal_unit", "")),
         f"internal={uc.get('revit_internal_unit')}")

    code, lw, _ = http("GET", f"{base}/list_walls?offset=0&limit=10", token=tok)
    walls = lw.get("walls") or []
    step("/list_walls 返回", code == 200 and len(walls) > 0,
         f"total={lw.get('total')} 本页={len(walls)}")

    w0 = walls[0] if walls else {}
    units_block = lw.get("units") or {}
    fields = units_block.get("fields") or {}
    looks_metric = 0.05 < float(w0.get("length_m") or 0) < 400
    step("单位=米（读侧 length_m）",
         fields.get("length_m") in ("meter", "米") and "meter" in str(units_block.get("canonical_unit"))
         and looks_metric,
         f"canonical={units_block.get('canonical_unit')} length_m={w0.get('length_m')}")

    code, fw, _ = http("GET", f"{base}/list_walls?offset=0&limit=3&units=foot", token=tok)
    f0 = (fw.get("walls") or [{}])[0]
    step("units=foot 为追加而非替换", code == 200 and "length_m" in f0 and "length_ft" in f0,
         f"keys={sorted(k for k in f0 if k.startswith('length'))}")

    wid = int(w0.get("id") or 0)
    if wid <= 0:
        step("取到可用墙 id", False, "文档里没有墙")
        return out
    items = [{"wallId": wid, "distFromStart": 1000, "sillHeight": 900, "category": "Doors",
              "typeName": "M0921", "mark": "SELFTEST-DOOR"}]
    code, plan, _ = http("POST", f"{base}/place_openings/plan", token=tok, body={"items": items})
    ph = plan.get("planHash") or plan.get("PlanHash") or ""
    step("/place_openings/plan 返回 plan_hash", bool(re.fullmatch(r"[0-9a-f]{16}", ph)),
         f"planHash={ph} (服务端{'已' if ph else '未'}实现 PBH2：本地重算={plan_hash(items)})")
    step("服务端 hash == Python 参考实现", ph == plan_hash(items),
         "若此处 FAIL 而两端都实现了 PBH2，说明字段规范化漂移（golden 向量会指出是哪一侧）")

    code, plan2, _ = http("POST", f"{base}/place_openings/plan", token=tok, body={"items": items})
    step("同 items 重复 plan 得同一 hash", (plan2.get("planHash") or "") == ph, f"{plan2.get('planHash')}")

    mutated = [dict(items[0], distFromStart=1001)]
    code, plan3, _ = http("POST", f"{base}/place_openings/plan", token=tok, body={"items": mutated})
    step("改 1mm 定位即换 hash", (plan3.get("planHash") or "") != ph, f"{plan3.get('planHash')}")

    code, _x, _ = http("POST", f"{base}/place_openings/execute", token=tok,
                       body={"items": mutated, "planHash": ph})
    step("旧 hash 配新 items 被拒(400)", code == 400, f"HTTP {code}")

    code, _x, _ = http("POST", f"{base}/place_openings/execute", token=tok,
                       body={"items": items, "planHash": "0" * 16})
    step("错 hash execute 被拒(400)", code == 400, f"HTTP {code}")

    code, _x, _ = http("POST", f"{base}/place_openings/execute", token=tok, body={"items": items})
    step("缺 hash execute 被拒(400)", code == 400, f"HTTP {code}")

    code, t404, _ = http("GET", f"{base}/task/definitely-not-a-task", token=tok)
    step("未知任务 404", code == 404, f"HTTP {code}")

    if commit:
        code, acc, _ = http("POST", f"{base}/place_openings/execute", token=tok,
                            body={"items": items, "planHash": ph, "batchSize": 1,
                                  "taskId": "selftest-commit"})
        step("-commit execute 受理(202)", code == 202, f"HTTP {code} task_id={acc.get('task_id')}")
        tid = acc.get("task_id") or "selftest-commit"
        for _ in range(100):                      # 最多等 5s：分片任务本来就是异步的
            code, task, _ = http("GET", f"{base}/task/{tid}", token=tok)
            if task.get("status") in ("completed", "partial", "failed", "cancelled"):
                break
            import time as _t; _t.sleep(0.05)
        step("任务可查询且终态", task.get("status") not in (None, "queued", "running"),
             f"status={task.get('status')} progress={task.get('progress')} errors={len(task.get('errors') or [])}")
    return out


def ps1_endpoints() -> List[str]:
    """从 Verify-RevitBridge.ps1 里抽出它请求的端点，用来核对 mock 是否覆盖脚本。"""
    if not PS1.exists():
        return []
    txt = PS1.read_text(encoding="utf-8")
    found = re.findall(r"\$base/([A-Za-z0-9_/{}.\-]+)", txt)
    return sorted(set(found))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=None, help="不给就起一个本地 mock")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default="")
    ap.add_argument("--commit", action="store_true", help="真写一步（mock 模式安全，真机慎用）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    server = None
    if args.host is None:
        from tools.mock_bridge import serve

        port = args.port or free_port()
        server, bridge = serve("127.0.0.1", port, "selftest-token")
        base, token = f"http://127.0.0.1:{port}", "selftest-token"
        mode = "mock"
    else:
        base = f"http://{args.host}:{args.port}"
        token = args.token
        mode = "real"

    try:
        rows = steps(base, token, args.commit)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()

    fails = [r for r in rows if not r["ok"]]
    if args.json:
        print(json.dumps({"mode": mode, "base": base, "steps": rows,
                          "allpass": not fails}, ensure_ascii=False, indent=1))
    else:
        print(f"[selftest] 对端={mode} base={base} 共 {len(rows)} 步")
        for r in rows:
            print(f"  [{'PASS' if r['ok'] else 'FAIL'}] {r['step']} — {r['detail']}")
        print(f"[selftest] {'ALL PASS' if not fails else str(len(fails)) + ' 个 FAIL'}")
        eps = ps1_endpoints()
        if eps:
            print("  Verify-RevitBridge.ps1 使用端点: " + ", ".join("/" + e.split("?")[0] for e in eps))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
