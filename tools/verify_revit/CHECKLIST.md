# Revit 桥接端点验收清单（阶段一 · 手册 §2 · 2026-12-07 修订）

> 本清单原来有两件事必须先定案才能跑：**§C 的单位冲突**、**401/400 步骤在 Windows PowerShell 5.1 上会假 PASS**。
> 两者都已解决，判据改为从服务端的自描述读，不再靠人和脚本各自记忆。

| 状态 | 项 |
|---|---|
| ✅ 已定案 | §C 单位：对外契约=公制（读米 / 写毫米 / IFC 米），手册"应为尺"作废 → `docs/UNIT-CONTRACT.md` |
| ✅ 已定案 | plan_hash 规范化：PBH2 显式规则 + 共享黄金向量 → `docs/PLAN-HASH-CONTRACT.md` |
| ✅ 已修 | ps1 的 `-SkipHttpErrorCheck`（5.1 假 PASS）、写死 `$true` 的单位步骤 → `docs/REVIEW-NOTES.md` |
| ⬜ 需真机 | A/B/D/E 各步仍必须在装 .NET SDK + Revit 2022–2026 的 Windows 上跑一次；沙箱没有 dotnet/RevitAPI，C# 一行都没编译过 |

## A. 编译与部署（§2.1）—— 需 Windows

1. 目标框架：Revit 2022–2024 → `net48`；2025–2026 → `net8.0-windows`。
   `dotnet build src/BridgeServer/AiRevitAddin.csproj -c Release -p:RevitVersion=2024 -p:RevitApiPath="C:\Program Files\Autodesk\Revit 2024"`
2. `dotnet test tests/AiRevitAddin.Tests.csproj`
   - `TestPriorityTaskQueue`（原有）必须绿；
   - **新增 `TestPlanHash`** 读 `contracts/plan_hash_golden.json` 逐向量断言：
     这是 C# 与 Python/mock/脚本三方 hash 一致的唯一硬证明。它红说明 PBH2 两侧漂移。
3. 部署 `AiRevitAddin.dll` + `AiRevitAddin.addin` 到 `%AppData%\Autodesk\Revit\Addins\<版本>\`。

## B. 启动与端点（§2.2）

Revit 起来后 App.cs 绑 `http://127.0.0.1:9876/`；
token 取 `REVIT_TOKEN`，其次 `%AppData%\AiRevitAddin\token.txt`。

```powershell
pwsh -File tools/verify_revit/Verify-RevitBridge.ps1              # 非破坏
pwsh -File tools/verify_revit/Verify-RevitBridge.ps1 -Commit      # 唯一真写模型的一步
python tools/verify_revit/mcp_smoke.py                            # MCP 客户端真实代码路径
```

| 脚本步骤 | 判据 | 手册对应 |
|---|---|---|
| `/ping 在线` | 200 且 `status=ok`、`port` 等于 `-Port` | §2.2 curl /ping |
| `缺 token -> 401` / `错误 token -> 401` | **必须拿到 401 状态码**；异常/连不上算 FAIL | 鉴权 |
| `GET /meta 契约自描述` | `project_system=metric`、`read_unit=meter`、`input_unit=millimeter` | §2.2 + 本文 §C |
| `/list_walls 返回` | 200 且 `walls` 非空，取 `total` / `length_m` | §2.2 核对墙长 |
| `单位=米（读侧 length_m）` | 声明为米 **且** 数值量级合理（0.05–400） | §2.2（原"尺"作废） |
| `units=foot 为追加而非替换` | `length_m` 与 `length_ft` 并存，比值≈0.3048 | 新增 |
| `/place_openings/plan 取 plan_hash` | 16 位小写十六进制 + `modelVersion` 应为 `PBH2` | §2.2 plan_hash |
| `同 items 重复 plan 得同一 hash` | 幂等 | 两阶段护栏强度 |
| `改 1mm 定位即换 hash` / `旧 hash 配新 items 被拒(400)` | hash 敏感性 | 两阶段护栏强度 |
| `错 hash execute 被拒(400)` / `缺 hash execute 被拒(400)` | 400（非破坏性即验证） | §2.2 |
| `-Commit execute 受理(202)` → `任务可查询且终态` | 202 + `/task/{id}` 到 completed/partial，打印 errors | §2.2 dry_run=False |
| `NOTE: 当前对端是 MockBridge` | 若出现此行，说明你正在跑 mock，不算阶段一验收 | 反冒充 |

## C. 单位（原阻塞项）—— 结论：公制

理由完全来自仓内代码：读侧 `UnitTypeId.Meters` + `_m` 后缀；
写侧 `WallGeometry.PointOnWallAny(…, distFromStartMm, …)` 用 `UnitTypeId.Millimeters`；
语义层 `NormalizedModel.unit == "mm"`。Revit 内部英尺只是存储层。
完整推导、`units` 响应块格式、可选英文输出见 **`docs/UNIT-CONTRACT.md`**。

改这条的成本很低：`src/BridgeServer/Core/Units.cs` 里的 `UnitContract`/`FieldUnits`
（Python 镜像在 `tools/mock_bridge/server.py` 同名常量），改完 golden/测试会告诉你哪里没对齐。

## D. MCP 客户端连通（§2.2 末）

```bash
python -m pip install -r requirements.txt        # mcp>=1.0 / httpx / pyyaml / python-dotenv
REVIT_HOST=127.0.0.1 REVIT_HTTP_PORT=9876 REVIT_TOKEN=<token> python -m src.McpServer.server
```
`mcp_smoke.py` 不再依赖 stdio 复杂度，直接用真实客户端做两段式核对
（含本地 PBH2 重算与端侧 hash 比对）。MCP 侧曾有两个真缺陷：
`write_tools` 读 `planHash` 而端点是 PascalCase（真机上永远拿到空 hash → 永远 400）、
`query_tools` 对直墙的 `radius_m` 做 `None` 格式化（工具直接抛）。均已修并有测试。

## E. 交回内容（手册 §5）

1. `dotnet build` / `dotnet test` 日志，须含 `TestPriorityTaskQueue` 与 `TestPlanHash` 绿；
2. `Verify-RevitBridge.ps1` 汇总 + `verify_revit_*.json`；
3. `/list_walls`、`/place_openings` plan→execute 两段实测返回 JSON；
4. 单位问题已定案（本文 §C），无需再决策；若要翻成英制，改 `Units.cs` 的 `UnitContract` 即可，脚本判据会随之变红而不是静默通过。

## F. 没有 Revit 时的自检（本次新增）

沙箱里没有 .NET SDK、没有 RevitAPI，也没有 pwsh，所以我把"能在 Linux 证明的部分"都证明了：

```bash
python tools/mock_bridge/selftest.py                      # 17 步契约自检（起 mock）
python tools/mock_bridge/selftest.py --commit             # 含真写 + 任务轮询
python -m unittest discover -s tests/unit                 # 全仓测试（含 ps1 与 mock 一致性）
python src/IFCPipeline/run_stage2.py                      # 阶段二几何链（见 docs/PHASE-2-IFC.md）
python src/Mesh3D/run_mesh3d --with-viewer                # AI 产物 -> 3D 文件 + 查看页（docs/AI-TO-3D.md）
```

`tools/mock_bridge` 只镜像契约与状态机，不镜像 Revit 事务/API 行为；
`/meta` 的 `mock: true`、`notImplemented`、`unroutedInRealServer` 三个字段负责防止被误当成真机结果。
A/B/D/E 里凡是要动模型、要族符号、要外部事件调度的，仍然只能在 Windows 上验，
我没跑过所以不写结论 —— `docs/REVIEW-NOTES.md` 里连"App.cs 的 Idling sender 类型"这类
无法离线确认的点都单独列出了。
