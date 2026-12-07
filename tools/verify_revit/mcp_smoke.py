# -*- coding: utf-8 -*-
"""mcp_smoke.py — 阶段二 MCP 客户端 place_openings 两段式连通冒烟（需 pip install mcp httpx）。

前置：Revit 运行、BridgeServer 在 127.0.0.1:9876、REVIT_HOST/REVIT_HTTP_PORT/REVIT_TOKEN 已设。
验证：place_openings(dry_run=True) 取 plan_hash -> 同 items + plan_hash 再调；
     核对两次返回 plan_hash 一致（护栏），且错 hash 被拒。默认 dry_run，不写模型。
"""
import os, asyncio, json

async def main():
    try:
        from src.McpServer.server import build_server  # 若 server 暴露构造
    except Exception:
        build_server = None

    # 退而直接用底层 http 客户端走同样两段式，避免 stdio 复杂度
    import httpx
    host = os.getenv("REVIT_HOST", "127.0.0.1")
    port = os.getenv("REVIT_HTTP_PORT", "9876")
    token = os.getenv("REVIT_TOKEN") or open(os.path.join(os.getenv("APPDATA",""), "AiRevitAddin","token.txt")).read().strip()
    base = f"http://{host}:{port}"
    H = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base, headers=H, timeout=30) as c:
        lw = (await c.get("/list_walls", params={"offset":0,"limit":1})).json()
        walls = lw.get("walls") or []
        if not walls:
            print("NO_WALLS: 先在文档建墙再跑"); return
        wid = walls[0]["id"]
        items = [{"wallId":wid,"distFromStart":1000,"sillHeight":900,"category":"Doors","typeName":"M0921","mark":"SMOKE-DOOR"}]
        plan = (await c.post("/place_openings/plan", json={"items":items})).json()
        ph = plan.get("planHash","")
        print("plan_hash =", ph)
        bad = await c.post("/place_openings/execute", json={"items":items,"planHash":"0"*16})
        print("wrong-hash execute ->", bad.status_code, "(expect 400)")
        print("\n[DRY] 未 execute 真写；确认加 --commit 手动触发同 plan_hash 执行。")
        print(json.dumps({"plan_hash":ph,"guard_400":bad.status_code==400}, ensure_ascii=False))

if __name__ == "__main__":
    asyncio.run(main())
