# AI Revit 后续工作 · 执行状态（2026-12-07）

承接《AI_Revit_后续工作交接手册》，在新仓库 `yimeng2026/ai-revit-refactored`（私有，导入 commit `fd9f6d4`，39 文件）上推进。**只报真实跑过的，不臆造。**

## ✅ 已本地复现 / 完成

### SemanticLayer 基线（阶段无关，跨平台）
- 用 Python 3.11 venv（numpy 2.4.6 + shapely 2.2.0）跑 `python -m unittest discover -s tests/unit -v`：
  **6 项单测全绿**（AST 拦截 import/dunder/属性逃逸、canonical_hash 忽略 mark 改名、MEP 重力管坡度校验、房间编译+校验零违规、对抗违规捕获、MCP 适配器拦截产 mesh 的 BIM 墙）。
- 复现了手册/README"6 项全通过"的主张——真实，非引用。
- 注意：系统 Python 是 3.14.5，numpy 二进制在该版本损坏（`numpy._core._multiarray_umath` 缺失），须用 3.11。

### 阶段二 MEP 碰撞（新增 `src/ClashLab/`，纯几何、无需 Blender）
- 手册说"沙箱无 Blender"→ 核查：本机装了 Blender 5.1.2 但 **`blender.exe` 主程序缺失**（只有 launcher/manifest），无头运行失败。故改用手册等价做法：**纯几何线段最近距分类**（Blender BVH 只是其中一种实现，几何判定等价且更可复现）。
- `make_fake_shapes.py` 造 8 管段假场景，`s3_clash.py` 分类输出 `clash_result.json`，真实结果**精确命中手册 §3.1 目标**：
  - hard=1（P-01/T-01，B2 跨系统，中心距 40<Σr 100，gap −60）
  - clearance=2（D-01/T-02、D-02/T-02，B3 净距不足，中心距 150∈[130,180)，keep=通风/yield=风管）
  - touch=0 ✓（手册待确认项"接触类是否为 0"→ 本场景 0）
  - 每对均 `requires_human_decision=true`；同优先级对（P/T）标 `needs_escalation`（不自动定罪/改图）。
- 分类 B1–B5：B1 同系统硬、B2 跨系统硬、B3 跨系统净距不足、B4 接触/临界、B5 正常。

## ⛔ 本机受阻，需外部真实环境（非待办造假）

### 阶段一 Windows/Revit 编译联调
- `dotnet` 在本机**只有运行时、无 SDK**；且 `RevitApiPath`（Revit 2024 的 RevitAPI.dll/RevitAPIUI.dll）**不存在** → `dotnet build`/`dotnet test` 无法进行。
- 需：装了 .NET SDK + Autodesk Revit 2022–2026 的 Windows 机器。验收按手册 §2：`/ping` 返回 ok、`/list_walls` 墙长单位为"尺"、`place_openings(dry_run=True)` 取 plan_hash 再 `dry_run=False` 同 hash。

### 阶段二真实 IFC（§3.2，s1_compile/to_ifc/s2_shapes）
- 需 `ifcopenshell`（未装、3.14 下大概率无轮子；应在 3.11 装）+ 真实 model.json/图纸 DSL。当前 `dsl_compiler.py` 已具备 compile_dsl/validator，但 s1_compile.py / to_ifc.py / s2_shapes.py 尚**未在仓库中**，属待编写脚本。

### 手册 §4 加固清单（bench.py/probes.py/TypeMapping/region/TaskHistoryDb/ExportService）
- TaskHistoryDb.cs、ExportService.cs 在仓库里（待 dotnet 侧验证）；LLM 基准 bench/probes、族映射、region 生成器为待开发。

## 结论
可跨平台验证的部分（语义层 + 碰撞几何分类）已**真实跑通并复现手册数值**；依赖 Revit/.NET-SDK/ifcopenshell/真Blender 的部分**明确受阻**，需在对应真实环境执行，我没有伪造其结果。碰撞分类器与场景已入库，可在任何 Python 3.11 环境一键复跑。
