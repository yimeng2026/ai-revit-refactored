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
python3 -m unittest discover -s tests/unit -v        # 81 项
python3 tools/mock_bridge/selftest.py --commit       # 契约自检（无需 Revit）
python3 tools/verify_revit/mcp_smoke.py --serve-mock # MCP 客户端路径
python3 src/IFCPipeline/run_stage2.py                # 阶段二 IFC 全链
python3 tools/probes/sandbox_probes.py --with-resource
python3 tools/bench/bench.py --selftest && python3 tools/bench/bench.py
```
