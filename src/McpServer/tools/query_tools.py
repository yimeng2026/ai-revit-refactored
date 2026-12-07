"""Read-only Revit query tools for FastMCP."""

from __future__ import annotations

import json
from typing import Any


def register_query_tools(mcp: Any, get_client: Any) -> None:
    @mcp.tool()
    async def ping() -> str:
        """检查 Revit BridgeServer 是否在线。"""
        try:
            res = await get_client().get("/ping")
            return f"Revit 在线: {json.dumps(res, ensure_ascii=False)}"
        except Exception as exc:
            return f"Revit 离线: {exc}"

    @mcp.tool()
    async def list_levels() -> str:
        """列出当前 Revit 模型中的所有标高（读侧单位：米，见 docs/UNIT-CONTRACT.md）。"""
        res = await get_client().get("/list_levels")
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def list_walls(offset: int = 0, limit: int = 50) -> str:
        """分页列出墙体。

        读侧单位是**米**（字段后缀 `_m`）；写回 /place_openings 时 distFromStart、
        sillHeight 用**毫米**。弧墙的 radius_m 只在 curve_type=="arc" 时存在。
        """
        res = await get_client().get("/list_walls", params={"offset": offset, "limit": limit})
        walls = res.get("walls", [])
        unit = (res.get("units") or {}).get("canonical_unit", "meter")
        lines = [f"共 {res.get('total', len(walls))} 面墙，本页 {len(walls)} 面（单位：{unit}）："]
        for w in walls:
            if w.get("curve_type") == "arc":
                # radius_m 对直墙是 null —— 必须先判类型再格式化，否则 None 会抛
                # TypeError 并被当成"模型里没有墙"（阶段一实测踩过）。
                r = w.get("radius_m")
                curve_info = f"arc(r={r:.2f}m)" if isinstance(r, (int, float)) else "arc"
            else:
                curve_info = "line"
            sx, sy = w.get("start_x_m", 0.0), w.get("start_y_m", 0.0)
            ex, ey = w.get("end_x_m", 0.0), w.get("end_y_m", 0.0)
            lines.append(
                f"- Wall {w.get('id')} [{w.get('type', '')}] {curve_info} "
                f"L={w.get('length_m', 0.0):.2f}m ({sx:.2f},{sy:.2f})->({ex:.2f},{ey:.2f})"
            )
        return "\n".join(lines)

    @mcp.tool()
    async def bridge_meta() -> str:
        """读取 BridgeServer 的自描述契约（单位/端点/plan_hash 规范），排查单位与字段漂移用。"""
        res = await get_client().get("/meta")
        return json.dumps(res, ensure_ascii=False, indent=2)
