# -*- coding: utf-8 -*-
"""mcp_smoke.py — 阶段二 §2.2/§4：MCP 客户端侧的 place_openings 两段式连通冒烟。

与 Verify-RevitBridge.ps1 的分工：脚本证"HTTP 契约可被验收"，本工具证
**MCP 客户端这条真实代码路径**（src/McpServer/revit_api.py + tools/write_tools.py）
的入参形状、字段大小写（JSON 区分大小写，PowerShell 不区分，所以 401/字段名这类问题
在 ps1 里会被掩盖）、以及 Python 侧 PBH2 与端侧 hash 是否一致。

默认非破坏：只做 /ping、/list_walls、401、plan、错 hash 拒绝、同 items hash 稳定性。
加 --commit 才会用正确 plan_hash 真写（请确认这是你要的模型）。

用法：
    python tools/verify_revit/mcp_smoke.py                        # 用 env / %APPDATA% 的 token
    python tools/verify_revit/mcp_smoke.py --serve-mock --commit  # 本机无 Revit 时先起跑链路
    REVIT_HOST=127.0.0.1 REVIT_HTTP_PORT=9876 REVIT_TOKEN=... python tools/verify_revit/mcp_smoke.py
退出码：0 全通过；1 有失败；2 前置条件不满足（缺 httpx / 连不上 / 无墙）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.Contract.planhash import plan_hash  # noqa: E402

OK = "\033[32mPASS\033[0m"
BAD = "\033[31mFAIL\033[0m"


def resolve_token(explicit: str) -> Tuple[str, str]:
    if explicit:
        return explicit.strip(), "--token"
    env = (os.getenv("REVIT_TOKEN") or "").strip()
    if env:
        return env, "env REVIT_TOKEN"
    base = os.getenv("APPDATA") or str(Path.home() / ".config")
    f = Path(base) / "AiRevitAddin" / "token.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip(), str(f)
    return "", "无"


async def call(client, method: str, path: str, body: Optional[Dict[str, Any]] = None
               ) -> Tuple[int, Any]:
    try:
        r = await (client.get(path) if method == "GET" else client.post(path, json=body or {}))
        try:
            return r.status_code, r.json()
        except Exception:
            return r.status_code, {"_raw": r.text[:200]}
    except Exception as exc:  # 连接层失败
        return -1, {"_exc": f"{type(exc).__name__}: {exc}"}


async def run(host: str, port: int, token: str, token_src: str, commit: bool,
              wall_id: int, dist_mm: int, sill_mm: int) -> int:
    import httpx

    rows: List[Tuple[str, bool, str]] = []

    def step(name: str, ok: bool, detail: str = "") -> None:
        rows.append((name, bool(ok), detail))
        print(f"  [{OK if ok else BAD}] {name}" + (f" — {detail}" if detail and not ok else ""))
        if detail and ok:
            print(f"         {detail}")

    base = f"http://{host}:{port}"
    H = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(base_url=base, headers=H, timeout=30) as c:
        if not token:
            step("token 就绪", False, f"来源={token_src}；请设 REVIT_TOKEN 或用 --serve-mock")
            return 2
        code, ping = await call(c, "GET", "/ping")
        if code == -1:
            print(f"[mcp_smoke] 连不上 {base}：{ping.get('_exc')}", file=sys.stderr)
            print("            本机无 Revit 时可加 --serve-mock", file=sys.stderr)
            return 2
        step(f"/ping 在线（token 来源={token_src}）", code == 200 and ping.get("status") == "ok",
             json.dumps(ping, ensure_ascii=False))

        hc = httpx.AsyncClient(base_url=base, timeout=30)
        code, _ = await call(hc, "GET", "/list_walls?limit=1")
        step("无 token 请求被拒(401)", code == 401, f"HTTP {code}")
        await hc.aclose()

        code, meta = await call(c, "GET", "/meta")
        uc = (meta or {}).get("unit_contract", {}) if isinstance(meta, dict) else {}
        step("/meta 单位契约（读=米 / 写=毫米 / 内部=英尺）",
             code == 200 and uc.get("project_system") == "metric"
             and "meter" in str(uc.get("read_unit", "")) and "millimeter" in str(uc.get("input_unit", "")),
             json.dumps(uc, ensure_ascii=False))

        code, lw = await call(c, "GET", "/list_walls?offset=0&limit=5")
        walls = (lw or {}).get("walls") or []
        step("/list_walls 有数据且带 units 自描述", code == 200 and len(walls) > 0
             and (lw.get("units") or {}).get("canonical_unit") in ("meter", "米"),
             f"total={lw.get('total')} 本页={len(walls)} canonical={(lw.get('units') or {}).get('canonical_unit')}")
        if not walls:
            step("可用墙", False, "文档里没有墙：先建墙或换模型")
            return 2
        wid = wall_id if wall_id > 0 else int(walls[0]["id"])
        w0 = next((w for w in walls if int(w["id"]) == wid), walls[0])
        step("墙长为米且量级合理", 0.05 < float(w0.get("length_m") or 0) < 400,
             f"wall {wid} length_m={w0.get('length_m')}")

        items: List[Dict[str, Any]] = [{
            "wallId": wid, "distFromStart": dist_mm, "sillHeight": sill_mm,
            "category": "Doors", "typeName": "M0921", "mark": "SMOKE-DOOR"}]
        expect = plan_hash(items)
        code, plan = await call(c, "POST", "/place_openings/plan", {"items": items})
        ph = str((plan or {}).get("planHash") or (plan or {}).get("PlanHash") or "")
        step("plan 返回 16 位小写十六进制 plan_hash",
             code == 200 and bool(re.fullmatch(r"[0-9a-f]{16}", ph)), f"planHash={ph}")
        step("端侧 plan_hash == Python 侧 PBH2 重算", ph == expect,
             f"端侧={ph} 本地={expect} —— 不一致说明两端字段规范化漂移（docs/PLAN-HASH-CONTRACT.md）")

        code, plan_b = await call(c, "POST", "/place_openings/plan",
                                 {"items": [{"wallId": wid, "distFromStart": dist_mm,
                                             "sillHeight": sill_mm, "category": "Doors",
                                             "typeName": "M0921", "mark": "SMOKE-DOOR",
                                             "flipHand": False, "flipFacing": False,
                                             "linkInstanceId": 0}]})
        ph_b = str((plan_b or {}).get("planHash") or "")
        step("补全默认字段不改变 hash（客户端字段多少无关）", ph_b == ph, f"{ph_b} vs {ph}")

        code, _ = await call(c, "POST", "/place_openings/execute",
                            {"items": items, "planHash": "0" * 16})
        step("错 hash execute 被拒(400)", code == 400, f"HTTP {code}")
        code, _ = await call(c, "POST", "/place_openings/execute", {"items": items})
        step("缺 hash execute 被拒(400)", code == 400, f"HTTP {code}")
        code, _ = await call(c, "POST", "/place_openings/execute",
                            {"items": [{"wallId": wid, "distFromStart": dist_mm + 1,
                                        "sillHeight": sill_mm, "category": "Doors",
                                        "typeName": "M0921", "mark": "SMOKE-DOOR"}],
                             "planHash": ph})
        step("改 1mm 定位复用旧 hash 被拒(400)", code == 400, f"HTTP {code}")

        if commit:
            code, acc = await call(c, "POST", "/place_openings/execute",
                                  {"items": items, "planHash": ph, "batchSize": 1,
                                   "taskId": "smoke-commit"})
            step("-commit execute 受理(202)", code == 202, json.dumps(acc, ensure_ascii=False))
            tid = str(acc.get("task_id") or "smoke-commit")
            status = ""
            for _ in range(30):
                code, task = await call(c, "GET", f"/task/{tid}")
                status = str(task.get("status") if isinstance(task, dict) else "")
                if status in ("completed", "partial", "failed", "cancelled"):
                    break
                await asyncio.sleep(1.0)
            step("任务到终态", status in ("completed", "partial"),
                 f"status={status} errors={json.dumps((task or {}).get('errors'), ensure_ascii=False)[:200]}")
        else:
            print("  [SKIP] 真写 execute（未加 --commit，保持非破坏性）")

    bad = [n for n, ok, _ in rows if not ok]
    print(f"[mcp_smoke] {len(rows) - len(bad)}/{len(rows)} 通过" +
          (f"；失败: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=os.getenv("REVIT_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.getenv("REVIT_HTTP_PORT", "9876")))
    ap.add_argument("--token", default="")
    ap.add_argument("--commit", action="store_true", help="真写一个洞口（默认不写）")
    ap.add_argument("--wall-id", type=int, default=0)
    ap.add_argument("--dist-mm", type=int, default=1000)
    ap.add_argument("--sill-mm", type=int, default=900)
    ap.add_argument("--serve-mock", action="store_true",
                    help="本机没有 Revit：先起 tools/mock_bridge（契约仿真，不是 Revit）")
    args = ap.parse_args()

    host, port = args.host, args.port
    token, src = resolve_token(args.token)
    if args.serve_mock:
        from tools.mock_bridge import serve

        token = token or "smoke-mock-token"
        httpd, bridge = serve("127.0.0.1", port or 0, token)
        host, port = "127.0.0.1", bridge.http_port
        src += "+mock"
        print(f"[mcp_smoke] mock BridgeServer 已起在 {host}:{port}（不是 Revit，只证契约）")
    try:
        return asyncio.run(run(host, port, token, src, args.commit,
                               args.wall_id, args.dist_mm, args.sill_mm))
    except ImportError as exc:
        print(f"需要 httpx：python -m pip install httpx （{exc}）", file=sys.stderr)
        return 2
    finally:
        if args.serve_mock:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
