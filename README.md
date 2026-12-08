# AI Revit Full Solution (v2 — Blender-Free Refactored Edition)

> **甲方交付包**：`DELIVERY/index.html` —— 双击即可打开的自包含交付首页，
> 汇总项目模型、工程图纸、工程量清单、1:1 加工清单、3D 打印包与渲染证据。
> 一条命令重新生成：`python tools/delivery/build_package.py --outdir DELIVERY`。
> 交付边界与验收状态见 `DELIVERY/README.md` 与 `DELIVERY/MANIFEST.json`。

本项目参考 GitHub 主流 Revit MCP 工程（`mcp-servers-for-revit/mcp-servers-for-revit`、
`mcp-servers-for-revit/mcp-server-for-revit-python`、`shervindavarifard/revit-mcp-bridge`、
`armanwu/revit-2027-mcp`）对原工程做重构，**核心建模/IFC/打印链路完全不依赖 Blender**，聚焦两条可独立落地的链路：
（表现层另用 Blender 无头渲染产出视觉验收证据 `src/RenderEvidence/`，可选用、缺失时标 NOT_VERIFIED，不影响核心链路。）

1. **SemanticLayer（纯 Python + Shapely）**：AST 白名单受限 DSL 编译器、12 项建筑/规范约束校验器
   （每条 issue 带 `requires_human_decision: true`）、协议适配器与 Revit 两阶段执行计划（`plan_hash`）。
2. **BridgeServer + McpServer + IFCPipeline（C# Revit Add-in + Python FastMCP + IfcOpenShell）**：
   `net48` / `net8.0-windows` 双目标、本地环回 `HttpListener` + WebSocket 鉴权、纯 UI 线程分片执行、
   `TaskHistoryDb` 持久化与防公式注入导出；离线侧可用 IFC 链路做几何与碰撞对账。

## 仓库结构

```
src/BridgeServer/     C# Revit Add-in（App / Api / Core / Data / Models / Services）
src/McpServer/        Python FastMCP（query / write / dsl 三组工具 + Docker SSE）
src/SemanticLayer/    DSL 编译器、Shapely 校验器、协议适配、Revit 执行计划
src/Contract/         PBH2 plan_hash 的 Python 参考实现（与 C# 对账）
src/IFCPipeline/      阶段二 §3.2：s1_compile -> geomspec -> to_ifc -> s2_shapes -> run_stage2
src/ClashLab/         纯几何 MEP 碰撞分类（B1–B5、keep/yield、人工决策标记）
tools/mock_bridge/    契约级仿真 BridgeServer + selftest（没有 Revit 也能验收契约）
tools/verify_revit/   阶段一验收脚本（PowerShell / Python 两条 + CHECKLIST.md）
src/Print3D/          AI 产物 -> 3D 打印：分件、幅面/壁厚校核、排版、3MF/STL、DXF+SVG 图纸
src/QuantityTakeoff/  AI 产物 -> 工程量清单/BOQ：分部分项、材料重量、几何对账（实用化）
src/Fabrication/      AI 产物 -> 1:1 构件加工清单：墙体按洞口切净料、体积守恒（实体化）
src/RenderEvidence/   AI 产物 -> Blender 无头渲染 + 视觉门禁（构图/曝光/裁切，表现层验收）
tools/probes/         §4 受限 DSL 沙盒的对抗探针（真实执行，不是纸面清单）
tools/bench/          §4 DSL 生成基准台架（可插拔 backend，默认离线确定性）
contracts/            plan_hash 跨语言黄金向量 + 生成器
docs/                 UNIT-CONTRACT / PLAN-HASH-CONTRACT / PHASE-2-IFC / VERIFY-KIT / REVIEW-NOTES
examples/             mecha_room.dsl 与它的 model/ifc/shapes/clash/3d 产物
web/                  零依赖 WebGL 查看器（点选构件看语义）（点选构件回看语义与 Revit 计划）
tests/unit/           Python（unittest）+ C#（xunit）两侧测试
```

## 快速验证（纯 Python，跨平台）

```bash
python3 -m unittest discover -s tests/unit -v       # 语义层 + 契约 + IFC + 工具
python3 tools/mock_bridge/selftest.py               # 契约验收（不需要 Revit）
python3 src/IFCPipeline/run_stage2.py               # DSL -> IFC -> shapes -> clash 全链
python3 tools/probes/sandbox_probes.py              # 沙盒对抗探针
python3 tools/bench/bench.py                        # DSL 生成基准（rules 后端）
python3 -m src.Mesh3D.run_mesh3d                     # AI 产物 -> OBJ/PLY/STL/glTF/GLB + 3D 查看页
python3 -m src.Print3D.run_print3d                  # AI 产物 -> 3D 打印包（3MF+STL+图纸+校核）
python3 -m src.QuantityTakeoff.run_takeoff          # AI 产物 -> 工程量清单/BOQ（实用化）
python3 -m src.Fabrication.run_fabrication          # AI 产物 -> 1:1 构件加工清单（实体化）
python3 src/RenderEvidence/run_render.py            # AI 产物 -> Blender 无头多视角渲染 + 视觉门禁（需 Blender，无则 NOT_VERIFIED）
python3 tools/acceptance/run_acceptance.py          # 工程验收汇总（仓库/测试/打印包/算量/加工/渲染）
```

验收分三层，不混为一谈：**代码实现**（源文件存在）、**自动化验证**（上面的脚本可复算）、
**真实环境验收**（Revit 实机 / 真实 CAD / WebGL 像素，需专门环境）。
后者在 `run_acceptance.py` 的 JSON 里一律标 `NOT_VERIFIED`，不会冒充通过。
`tools/acceptance/README.md` 记录逐项判据与证据格式。

阶段一试运行：`pwsh -File tools/verify_revit/Verify-RevitBridge.ps1`（真机），
或先 `python3 tools/mock_bridge/server.py --port 9877` 再 `-Port 9877 -Token <打印的 token>`。
说明与判据见 `tools/verify_revit/CHECKLIST.md` 与 `docs/VERIFY-KIT.md`。

## 版本与环境矩阵

| 组件 | 目标框架 / 运行时 | 适配版本 | 验证状态 |
|---|---|---|---|
| `SemanticLayer` | Python 3.11+ / Shapely | 跨平台 | **已实测通过**（`tests/unit/test_semantic_layer.py`） |
| `Contract`(PBH2) + `tools/mock_bridge` | Python 3.9+（标准库） | 跨平台 | **已实测通过**（契约、鉴权、两阶段、单位自描述） |
| `IFCPipeline` | Python + `ifcopenshell` 0.9.x | 跨平台 | **已实测通过**（写盘 + 内核重开 + 体积/包围盒对账） |
| `ClashLab` | Python（纯几何） | 跨平台 | **已实测通过**（hard / clearance / touch 三类齐全） |
| `McpServer` | Python + `mcp`（1.x 与 2.x 都兼容） | Claude Desktop / Cursor / Docker | 工具注册与客户端路径已测；**未连真机 Revit** |
| `BridgeServer` | `net48` (Revit 2022–2024) / `net8.0-windows` (2025–2026) | Autodesk Revit 2022–2026 | **未编译、未实机验证**（本机无 .NET SDK / 无 RevitAPI.dll） |

## 单位与计划指纹（两处必须一致的地方）

- **单位**：读侧米、写侧毫米、IFC 米、Revit 内部英尺。手册 §2.2 的"长度单位应为尺"已作废；
  判据从 `/meta` 与响应的 `units` 块读出，不由脚本自行假设 → `docs/UNIT-CONTRACT.md`。
- **plan_hash**：两阶段门禁的凭据，改为显式规范化 **PBH2** 并配跨语言黄金向量 →
  `docs/PLAN-HASH-CONTRACT.md`、`contracts/plan_hash_golden.json`。

## AI 产物 → 3D 与 3D 打印

```bash
python3 -m src.Mesh3D.run_mesh3d          # -> examples/*.scene.json/.obj/.ply/.stl/.glb/.gltf + 查看页
python3 -m src.Print3D.run_print3d       # -> examples/print/：3MF(逐板) + STL(逐件) + DXF/SVG 图纸 + 方案 json
```

打印链会做分件、幅面/壁厚/水密/悬垂校核与床面排版；
`--scale 1:200` 之类过小的比例会直接判 blocker（不是静默出错）。
详见 `docs/AI-TO-3D.md` 与 `docs/3D-PRINT.md`。

## 可选依赖

```bash
pip install ifcopenshell   # src/IFCPipeline（IFC 导出与内核交叉核对）
```
`requirements.txt` 只列必需项；没装 ifcopenshell 时 IFC 相关测试自动 skip，纯解析部分照常跑。
