> **⚠️ 本文件是 2026-12-07 的历史快照，部分测试数字已过时（如 81/140 项）。
> 当前交付请先看 `DELIVERY/index.html`（甲方首页）与 `DELIVERY/README.md`（交付说明），
> 最新验收以 `tools/acceptance/run_acceptance.py` 的实跑结果为准。**

# AI Revit — 交接状态实测记录（2026-12-07 修订）

原则不变：**只报真实跑过的，不臆造**。本次续做把上一版标"受阻"的两件事做了实机验证，
也修掉了几个"看起来能过"的验收缺陷。所有数字都是本机 `python -m unittest` /
各 CLI 跑出来的，可用文末命令复现。

## ✅ 本机已跑通（可复现）

### 全仓离线测试
`python3 -m unittest discover -s tests/unit` → **81 项，全部 OK**（1 项在没装 mcp 的机器上 skip）。

### SemanticLayer 基线
- Python 3.11/3.13 均绿：AST 拦截逃逸、canonical_hash 忽略改名、重力管坡度、房间编译、对抗违规、MCP 适配器语义级。

### 阶段一：契约层（不需要 Revit 的部分）
- `tools/mock_bridge`：**契约级仿真 BridgeServer**（纯标准库）。内部按英尺存储、读侧×0.3048→米、
  写侧入参按毫米解释 —— 与 C# 侧同构，因此单位断言不会因走 mock 而变松。
- `tools/mock_bridge/selftest.py`：17 步（token / ping / 401 / /meta 单位 / 分页 /
  plan 幂等 / hash 敏感 / 错 hash 与缺 hash 400 / 202 + 任务终态 / 越界洞口报 partial / 幂等跳过）。
- **单位冲突已定案**（原 §C 阻塞项）：对外=公制，读米、写毫米、IFC 米；
  Revit 内部英尺只是存储层。依据写在 `docs/UNIT-CONTRACT.md`，
  并由 `/meta` 与响应里的 `units` 块变成机器可读，脚本不再靠记忆断言。
- **plan_hash 规范化**：旧实现绑 `JsonSerializer.Serialize` 的隐式行为，跨语言复现不了。
  现在改成显式规范 **PBH2**（`docs/PLAN-HASH-CONTRACT.md`），
  共享向量 `contracts/plan_hash_golden.json`（11 条）由 Python 与 C# 同时断言。
- 顺手修掉两个会让验收"假绿"的缺陷：ps1 的 `-SkipHttpErrorCheck`（PowerShell 5.1 不认，
  被 catch 成 PASS）、单位步骤写死 `$true`（永不失败）。见 `docs/REVIEW-NOTES.md`。
- 响应 JSON 键大小写统一为 camelCase（`Models.cs` 加 `JsonPropertyName`）：
  真机上 Python 客户端读 `planHash` 会取到 `None` → 两阶段门禁永远 400。已在 MCP 层测试覆盖。

### 阶段二 §3.2：IFC 链路（上一版误记为"受阻"）
`pip install ifcopenshell` 本机可装（0.9.x，含 `ifcopenshell.geom` 内核），所以不需要 Blender：

```
python src/IFCPipeline/run_stage2.py
[1/4] s1      counts={'walls':8,'openings':8,'ducts':2,'pipes':2,'trays':1,'beams':1,'rooms':2,'slabs':1,'blockers':0,'majors':1}
[2/4] to_ifc  -> mecha_room.ifc  ~38 KB, 25 实体（schema=IFC4，层级 1F/2F）
[3/4] s2      -> mecha_room.shapes.json  内核交叉核对 25 件，不一致 0 处
[4/4] s3      -> mecha_room.clash.json  hard=2 / clearance=1 / touch=1（B2=2,B3=1,B4=1）
```

对账方式是"两条独立路径"：Python 解析几何 vs IfcOpenShell C++ 内核重算体积/包围盒。
它当场抓出 4 个真缺陷（`IfcBlock` 用中心定位、旋转墙尺寸轴向反、标高叠加两次、mcp 2.x 改名），
细节与已知边界写在 `docs/PHASE-2-IFC.md`。

### AI 产物 -> 3D 建模（新增 `src/Mesh3D`）
`python -m src.Mesh3D.run_mesh3d` 一条命令出 `scene.json / obj+mtl / ply / stl / glb / gltf / manifest`，
以及 `web/viewer.html` 零依赖 WebGL 查看页（图层、轨道、**点选构件回看语义与 Revit 计划字段**）。

- 墙用"沿轴切段 + 竖向扣洞口"的**互不重叠长方体分解**等价实现布尔差：
  网格体积 vs geomspec 解析体积差 **1e-14 m³**，且每块水密（每条边恰好被 2 个三角形共用）。
- 圆管用正棱柱近似（N=32，体积偏小 0.64%，测试用"误差随段数单调下降"锁死构造正确性）。
- glTF/GLB 是 Y-up：导出做 `(x,y,z)->(x,z,y)` + 绕序翻转，测试**把 GLB 读回来**逐顶点核对
  （以及 accessor min/max —— 写错时查看器会直接看不到模型）。
- 默认顺带与 `examples/mecha_room.ifc` 做内核几何对账：25 件、包围盒差 **0.0 mm**、不一致 0 处。

这条链路也抓出一个真缺陷：`geomspec.bbox()` 原来只收墙端点与管段端点，
**漏了墙高与管半径**，导致 s1/s2 报的包围盒比 IFC/3D 实际小一层楼；已改成实体级包盒并有测试。
详见 `docs/AI-TO-3D.md`。

### AI 产物 -> 3D 打印（新增 `src/Print3D`）
`python -m src.Print3D.run_print3d` 一条命令出打印包（实测 1:50 / Bambu A1 / PLA）：
**47 件、3 张床、362 g、预估 7.8 h，blocker=0**。产物含
逐板 **3MF**（`unit="millimeter"` + 平移变换 + 语义色）、逐件 **STL**、
**DXF**（R12，`$INSUNITS=4`，轴距尺寸链）与 **SVG** 图纸（A3 图框：平面 / 件明细 / 床面排版）、
机读 `print_plan.json`。校核项：壁厚 vs 喷嘴、成型幅面、水密、朝外、悬垂支撑、细长失稳。

这条链也靠自己写的测试抓出三个真 bug（都已修 + 有断言，见 `docs/3D-PRINT.md`）：
1. **STL/3MF 单位**：场景是米，STL 无单位字段 -> 切片会当成 15mm 的模型；现在默认写毫米，
   `unit="m"` 只用于对账，测试断言两种写法数值确实差 1e3。
2. **姿态只记录不落几何**：3MF 里 transform 全成单位阵、墙还是站着 -> `orient.apply_orientation` 落实。
3. **拆分只切一根轴**：1:25 楼板 600×360 切成 300×360 后仍超出 350 床面 -> 改成逐轴递归切分，
   并断言切分前后体积守恒（box/swept 精确，prism 走多边形裁剪）。

MCP 侧同样可达：`build_3d_model` / `plan_3d_print` / `describe_3d_nodes`，
比例过小（如 1:200，最薄边 0.5mm < 0.8mm）会返回 `ok:false` + blocker 而不是静默出废件。

### 阶段二 MEP 碰撞（上版已入库，本次修正一处逻辑）
- `make_fake_shapes.py` + `s3_clash.py` 仍复现手册 §3.1：hard=1 / clearance=2 / touch=0。
- 但 **touch 分支原本不可达**（判定顺序把 clearance 写在 touch 前，`d==r` 必落在 clearance），
  手册"接触类是否为 0"其实是这个 bug 的表象。改为 hard→touch→clearance 后，
  假场景结果不变，而新例子能真正报出 B4=1。

### 阶段二/§4 加固台架
- `tools/probes/sandbox_probes.py`：21 条对抗探针真实执行 ——
  **blocked=18 / passed_ok=1 / unbounded=2 / leaked=0 / timeout=0**。
  `leaked=0` 才是这条链路的合格线；两条 `unbounded` 是已知事实：白名单不限制迭代规模（DoS 面）。
- `tools/bench/bench.py`：可插拔 backend 的 DSL 生成台架。默认 `rules`（确定性、离线）
  在 3 个任务上 `pass_rate=1.0`；`--selftest` 会先证明评分器会把坏样本判 FAIL（否则 1.0 没意义）。
  接 LLM 用 `--backend llm --llm-command <脚本>`：stdin 收需求、stdout 出 DSL。

## ⛔ 仍然受阻 / 未验证（需要外部真实环境）

### 阶段一 Windows/Revit 编译联调
本机 `dotnet --list-sdks` 没有 SDK，`RevitApiPath` 指向的 `RevitAPI.dll` 也不存在 →
**C# 侧一行都没编译过**。已做两道离线防线：
golden 向量的文本一致性断言（`tests/unit/test_plan_hash_contract.py`）、
以及 `TestPlanHash.cs`（Windows 上跑）。
`docs/REVIEW-NOTES.md` 还列了一条只能靠日志确认的可疑点：`App.cs` 用 `sender is UIApplication`
取 UI 入口，而 `Idling` 的 sender 类型我无法在沙箱证实 —— 若它不是 `UIApplication`，
表现就是"装了插件但 /ping 连不上"。我没有改它，因为不想把猜测写成事实。

### 未接线的功能（不是 mock 的缺口）
真实 BridgeServer 的路由只有
`/ping /meta /capabilities /list_levels /list_walls /place_openings/{plan,execute} /task/{id} /export* /ws`。
`BulkDeleteExecutor`、`BulkUpdateExecutor`、`RollbackExecutor` 全仓无调用点 → 批量删除/改参/回滚
**目前只有类没有端点**。`/meta` 用 `unroutedInRealServer` 自报，避免有人以为 mock 少了功能。

## 复现命令

```bash
python3 -m unittest discover -s tests/unit -v        # 140 项
python3 tools/mock_bridge/selftest.py --commit       # 契约自检（无需 Revit）
python3 tools/verify_revit/mcp_smoke.py --serve-mock # MCP 客户端路径
python3 src/IFCPipeline/run_stage2.py                # 阶段二 IFC 全链
python3 tools/probes/sandbox_probes.py --with-resource
python3 tools/bench/bench.py --selftest && python3 tools/bench/bench.py
python3 tools/render_ifc.py                          # IFC -> ifcopenshell.geom 镶嵌渲染 PNG

## 2026-12-08 续：Windows 控制台兼容 · 成本 · IFC 可视化（本机实测）

**全仓测试**：`python3 -m pytest tests/unit -q` → **181 passed / 1 skipped**（本轮新增 8 项）。

**中文控制台兼容（真实缺陷）**：`run_print3d.py --list-printers` 与 `run_fabrication.py` 在
中文 Windows（gbk/cp936）打印 `m³`/`g/cm³` 触发 `UnicodeEncodeError` → 退出码 1，
`test_print3d.py::TestCLI` 与 2 项 `test_fabrication` 用例因此红。修法：6 个 `run_*.py` 的 `main()`
起始统一 `sys.stdout/stderr.reconfigure(errors="replace")`（保留 locale，让中文断言仍解码），
并把 `g/cm³` 改 `g/cm3`。新增 `tests/unit/test_console_encoding.py`（`PYTHONIOENCODING=gbk` 子进程实跑，
**4 passed**）+ CI 增设 **`windows-gbk` 作业**（故意不设 UTF-8）锁死。原 CI 靠 `PYTHONIOENCODING=utf-8`
掩盖，故"CI 绿但本地崩"。

**成本报告（新特征）**：`src/Print3D/cost.py` 产 `{stem}_cost_report.json`（材料/能耗/机器/人工/
失败缓冲/加价 → 合计 + 每件均摊，单价集中可编辑表）。`tests/unit/test_print_cost.py` **4 passed**，
并据此**抓出并修复**一处真实 bug：能耗把功率瓦特当千瓦乘（虚高 1000×）。示例 mecha_room：
47 件 / 362.13g / 7.77h。

**IFC 可视化**：`tools/render_ifc.py` 用 `ifcopenshell.geom`（`settings()` + `g.verts/g.faces`）
逐构件镶嵌 `mecha_room.ifc` 的 **25 个构件**，出等距+俯视 PNG（`examples/mecha_room_render.png`）。
诚实记录：本机 **FreeCAD 26.3 与 1.1.1 无头导入 IFC 均崩溃**（`tools/freecad_viz.py` 保留尝试），
属环境/构建限制，故可视化走已验证的 ifcopenshell 几何路径，产物仍源自同一份真 IFC。
