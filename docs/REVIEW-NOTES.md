# 代码走查与缺陷记录（本次续做发现，均已修或已标）

只记**读代码得出的真实事实**，不猜。每条给出位置、现象、处理。

## 已修

### 1. 验收脚本在 Windows PowerShell 5.1 上会给出假 PASS
`tools/verify_revit/Verify-RevitBridge.ps1` 用
`Invoke-WebRequest -SkipHttpErrorCheck` 取 401/400。该参数是 PowerShell 7 才有的，
5.1 下会抛"找不到参数"，被外层 `catch { Step … $true }` 当作"被拒 = PASS"。
脚本头又写着"`powershell -File …` 可用"，于是在最该跑真机的平台上，
鉴权与两阶段护栏两项**永远绿色**，哪怕服务端根本没实现。
现在统一走 `Invoke-HttpStatus`（7.x 用 `-SkipHttpErrorCheck`，5.1 用
`$_.Exception.Response.StatusCode`），并且"取不到状态码"一律 FAIL。
`tests/unit/test_verify_kit_contract.py` 锁住这条：脚本里不得再出现该参数。

### 2. 单位步骤写死 `$true`
旧版 `Step "单位=米…" ($true -and $null -ne $w0.length_m)`：条件里带常量 `$true`，
意味着这一步不可能失败。现在判据来自服务端自描述（`/meta` 的 `unit_contract`
与响应里的 `units.fields`），并要求数值量级自洽（见 `docs/UNIT-CONTRACT.md`）。

### 3. PBH1：plan_hash 绑死 .NET 序列化器
`Api/BridgeServer.cs` 的 `ComputePlanHash` 直接对 `JsonSerializer.Serialize(items)` 取摘要。
Python 侧 `mcp_smoke.py` 复算时 `1000.0` 会写成 `1000.0`、字段顺序也可能不同 → hash 不同。
一个"两阶段护栏"如果只有 C# 一侧算得对，就等于没有。
现在改为显式规范化串 PBH2（`docs/PLAN-HASH-CONTRACT.md`），
`contracts/plan_hash_golden.json` 为共享向量，C# (`tests/unit/TestPlanHash.cs`) 与
Python (`tests/unit/test_plan_hash_contract.py`) 各自断言同一批数；
`tools/verify_revit/mcp_smoke.py` 在线再比一次端侧与本地 hash。

### 4. 响应 JSON 大小写不一致，Python 客户端会静默读空
DTO 未加 `JsonPropertyName` 时，`System.Text.Json` 默认输出 PascalCase：
`{"PlanHash":"…"}`、`{"TaskId":"…","Status":"…"}`。
PowerShell 属性访问不区分大小写，所以 ps1 看不出问题；
`src/McpServer/tools/write_tools.py` 用 `plan.get("planHash")` 是区分大小写的，
于是真机上 `plan_hash=`（空）、execute 永远 400 —— 阶段二接 MCP 时才爆。
现在 `Models.cs` 里跨线 DTO 全部显式 camelCase（`planHash`、`itemCount`、
`taskId`、`status`、`completed`、`total`、`errors`、`progress`、`wallIds`、`inputUnit`…）。

### 5. `radius_m` 对直墙为 null，MCP 查询格式化直接抛
`query_tools.list_walls` 里 `w['radius_m']`（下标）在直墙上取到 `None` 后
走 `f"{None:.2f}"` → `TypeError: unsupported format string passed to NoneType.__format__`，
而调用方（模型侧）看到的效果是"这个工具报错/没有墙"。
现在先判 `curve_type` 再取，且整体用 `.get()`；补了直+弧混合的回归用例
（`tests/unit/test_mcp_layer.py`）。

### 6. `s3_clash.py` 的 touch 分支不可达（B4 恒为 0）
判定顺序是 hard → clearance(`d < r + C`) → touch(`|d - r| <= tol`)，
而 `d == r` 必然满足 `d < r + C`，所以恰好接触的管段被判成"净距不足"，
touch 分支永远走不到。手册 §3.1 里"待确认：接触类是否为 0"其实是这个 bug 的表象。
顺序改成 hard → touch → clearance。修正后：
- `make_fake_shapes.py` 的场景仍为 hard=1 / clearance=2 / touch=0（`clash_result.json` 不变）；
- 新例子 `examples/mecha_room.dsl` 得到 hard=2 / clearance=1 / **touch=1**，
  说明 B4 这一类以前是被吞掉的。

## 需真机确认（我没权限也没环境证明，别当已验证）

### A. `App.cs` 用 `sender is UIApplication` 取 UI 入口
```csharp
application.Idling += (sender, args) => { if (ServerInstance == null && sender is UIApplication uiApp) … }
```
`UIControlledApplication.Idling` 的 `sender` 具体类型我无法在沙箱里证实；
若它不是 `UIApplication`，这个 `is` 恒 false → **BridgeServer 永不启动**，
表现是"Revit 里装了插件但 `/ping` 连不上"（阶段一 §2.2 的第一个 FAIL 就会是它）。
建议真机加一行日志（或把 `sender` 的类型打到 `/ping` 响应里）确认。
代码我**没有**改，避免把猜测写成事实。

### B. 多版本 Revit 的 `RevitApiPath`
`Reference` 指向 `$(RevitApiPath)\RevitAPI.dll`，2025/2026 若目录命名或程序集拆分不同，
需要在真机上分别验证 `net48`（2022–2024）与 `net8.0-windows`（2025–2026）。

### 7. `BulkExecutors.cs` / `RollbackExecutor.cs` 是接了线还是不存在的功能？
`Api/BridgeServer.cs` 的路由只有 `/ping /meta /list_levels /list_walls /place_openings/{plan,execute}
/task/{id} /export /export/download/{id} /ws`。
`BulkDeleteExecutor`、`BulkUpdateExecutor`、`RollbackExecutor` 在全仓**没有任何调用点**
（`grep -rn "BulkDeleteExecutor|BulkUpdateExecutor|RollbackExecutor" --include=*.cs` 只命中定义本身）。
所以手册里"批量删除/改参/回滚"目前只有类，没有端点：既不能从 MCP 调，也不该被验收脚本当成已交付。
`tools/mock_bridge/server.py` 的 `meta()["unroutedInRealServer"]` 把这件事写在响应里，
免得别人在 mock 上调不到 `/rollback` 就以为是 mock 缺功能。
接线（加路由 + 鉴权 + 两阶段护栏）需要真机与 `dotnet test` 验证，我没有替它编一条路由上来。

## 明确没有做到的

- 没有 `dotnet` SDK 与 `RevitAPI.dll`：C# 侧**一行都没编译过**。Python 侧因此加了两道防线：
  PBH2 的 C#/Python 字段顺序一致性文本断言，以及 `tests/unit/TestPlanHash.cs` 的共享向量。
  任何一条在 Windows 上跑红，都说明我改的 C# 有问题，而不是"Python 测试骗人"。
- `/export*`、`/rollback`、`/delete`、`/ws` 未被 mock 覆盖，因此不在离线结论里。
- 没跑真 Revit、没跑 Blender、没跑 Windows PowerShell（沙箱里拉不到 pwsh 二进制，
  GitHub Releases 带宽不足）。
