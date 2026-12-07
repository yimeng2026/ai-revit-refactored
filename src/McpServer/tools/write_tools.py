"""Write Revit tools with structured parameters and two-phase plan_hash approval gate."""

from __future__ import annotations

import json
from typing import Any, Dict, List


def register_write_tools(mcp: Any, get_client: Any) -> None:
    @mcp.tool()
    async def place_openings(
        items: List[Dict[str, Any]],
        batch_size: int = 20,
        dry_run: bool = True,
        plan_hash: str = "",
    ) -> str:
        """批量放置门窗（两阶段审批门禁）。

        Args:
            items: 结构化门窗列表，每项含 wallId, distFromStart, sillHeight, category, typeName, mark
            batch_size: 分片大小（默认 20）
            dry_run: True 时仅返回影响墙体与 plan_hash，不修改模型；回传 plan_hash 且 dry_run=False 才真正执行
            plan_hash: 由 dry_run=True 返回的计划指纹
        """
        client = get_client()
        if dry_run:
            plan = await client.post("/place_openings/plan", {"items": items})
            return (
                f"计划预演: 将放置 {plan.get('itemCount', len(items))} 樘门窗，"
                f"涉及墙体 {plan.get('wallIds', [])}。\n"
                f"plan_hash={plan.get('planHash', '')}\n"
                f"确认执行请设置 dry_run=False 并回传相同 plan_hash。"
            )

        if not plan_hash:
            return "拒绝执行: 缺少 plan_hash，请先以 dry_run=True 生成执行计划。"

        res = await client.post(
            "/place_openings/execute",
            {"items": items, "batchSize": batch_size, "planHash": plan_hash},
        )
        return f"任务已入队: {json.dumps(res, ensure_ascii=False)}"
