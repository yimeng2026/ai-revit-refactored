# AI Revit Full Solution (v2 — Blender-Free Refactored Edition)

本项目参考 GitHub 主流 Revit MCP 工程（`mcp-servers-for-revit/mcp-servers-for-revit`、`mcp-servers-for-revit/mcp-server-for-revit-python`、`shervindavarifard/revit-mcp-bridge`、`armanwu/revit-2027-mcp`）对原工程进行全面重构升级，当前版本**完全剥离 Blender 依赖**，聚焦两条可独立落地的链路：

1. **SemanticLayer（纯 Python + Shapely）**：AST 白名单受限 DSL 编译器、12 项建筑/规范约束校验器（`requires_human_decision: true`）、协议适配器与 Revit 两阶段执行计划生成器（`plan_hash`）。
2. **BridgeServer + McpServer（C# Revit Add-in + Python FastMCP）**：`net48` / `net8.0-windows` 双目标编译、本地环回 `HttpListener` + WebSocket 鉴权、纯 UI 线程分片执行、`TaskHistoryDb` SQLite 持久化与防公式注入 CSV/JSON 导出。

## 版本与环境矩阵

| 组件 | 目标框架 / 运行时 | 适配版本 | 验证状态 |
|---|---|---|---|
| `SemanticLayer` | Python 3.11 + Shapely | 跨平台 (Linux/Win/Mac) | **已实测通过** (`test_semantic_layer.py` 全绿) |
| `McpServer` | Python 3.11 + FastMCP | Claude Desktop / Cursor / Docker | 语法与模块导入已对齐 `mcp>=1.0`；未连真机 Revit |
| `BridgeServer` | `net48` (Revit 2022–2024) / `net8.0-windows` (Revit 2025–2026) | Autodesk Revit 2022–2026 | **未编译/未实机验证**（当前 Linux 环境无 Revit/.NET SDK） |

## 快速验证（纯 Python 语义层）

```bash
python3 -m unittest discover -s tests/unit -v
```
