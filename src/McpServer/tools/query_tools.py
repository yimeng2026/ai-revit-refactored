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
        """列出当前 Revit 模型中的所有标高（单位：米）。"""
        res = await get_client().get("/list_levels")
        return json.dumps(res, ensure_ascii=False, indent=2)

    @mcp.tool()
    async def list_walls(offset: int = 0, limit: int = 50) -> str:
        """分页列出当前 Revit 模型中的墙体（含曲线类型、半径与米制坐标）。"""
        res = await get_client().get("/list_walls", params={"offset": offset, "limit": limit})
        walls = res.get("walls", [])
        lines = [f"共 {res.get('total', len(walls))} 面墙，当前展示 offset={offset} 的 {len(walls)} 面："]
        for w in walls:
            curve_info = f"arc(r={w['radius_m']:.2f}m)" if w.get("curve_type") == "arc" else "line"
            lines.append(
                f"- Wall {w['id']} [{w['type']}] {curve_info} "
                f"L={w['length_m']:.2f}m ({w['start_x_m']:.2f},{w['start_y_m']:.2f})->({w['end_x_m']:.2f},{w['end_y_m']:.2f})"
            )
        return "\n".join(lines)
