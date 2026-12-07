"""Blender-free DSL compilation and Shapely compliance validation MCP tools."""

from __future__ import annotations

import json
from typing import Any

from src.SemanticLayer import canonical_hash, compile_dsl, compile_to_revit_plan, validate_model


def register_dsl_tools(mcp: Any) -> None:
    @mcp.tool()
    async def compile_and_validate_dsl(script: str) -> str:
        """在 AST 白名单沙盒中编译建筑/机电 DSL 脚本，运行 Shapely 12 项规范校验并输出 Revit 执行计划。"""
        model = compile_dsl(script)
        issues = validate_model(model)
        blockers = [i for i in issues if i["severity"] == "blocker"]
        plan = compile_to_revit_plan(model) if not blockers else None
        return json.dumps(
            {
                "semantic_hash": canonical_hash(model),
                "issue_count": len(issues),
                "blocker_count": len(blockers),
                "issues": issues,
                "revit_plan": plan,
            },
            ensure_ascii=False,
            indent=2,
        )
