# Revit 桥接端点验收清单（阶段一 · 手册 §2）

> 在装有 **.NET SDK + Autodesk Revit 2022–2026** 的 Windows 上运行。
> 脚本默认**非破坏性**；只有 `-Commit` 才真写模型。

## A. 编译与部署（§2.1）
1. 选目标框架：Revit 2022–2024 → `net48`；2025–2026 → `net8.0-windows`。用 `-p:RevitVersion=2024 -p:RevitApiPath="C:\Program Files\Autodesk\Revit 2024"`。
2. `dotnet build src/BridgeServer/AiRevitAddin.csproj -c Release`
3. `dotnet test tests/AiRevitAddin.Tests.csproj` → **TestPriorityTaskQueue 须通过**。
4. 把生成的 `AiRevitAddin.dll` + `AiRevitAddin.addin` 拷到 `%AppData%\Autodesk\Revit\Addins\<版本>\`。

## B. 启动与端点（§2.2）——运行 `Verify-RevitBridge.ps1`
启动 Revit 后，App.cs 会后台起 `http://127.0.0.1:9876/`，token 落 `%AppData%\AiRevitAddin\token.txt`（或 `REVIT_TOKEN` 环境变量）。

| 脚本步骤 | 手册验收标准 | 判据 |
|---|---|---|
| `/ping 在线` | `curl /ping` 返回 `{"status":"ok","port":9876}` | HTTP 200 且 status=ok |
| `/list_walls 返回` | 核对返回墙长度 | walls 非空，取 total/length |
| **单位核对** | 手册说"长度单位应为**尺**" | **⚠ 服务端返回字段是 `length_m`/`*_m`＝米**，与手册"尺"表述不一致——见下 |
| `错误 token 被拒(401)` | 鉴权 | 401 |
| `/place_openings/plan` | 取 plan_hash | 16 位十六进制 |
| `错 hash execute 被拒(400)` | 两阶段护栏 | 400（非破坏性即验证） |
| `-Commit execute` | dry_run=False 同 hash 执行 | 202 queued + `/task/{id}` 可查 |

## C. ⚠ 一个必须先解决的代码/手册不一致
BridgeServer `/list_walls` 用 `UnitUtils.ConvertFromInternalUnits(..., UnitTypeId.Meters)` 返回 **米**（字段名 `length_m`），
而手册 §2.2 写"核对返回的**墙长**，返回长度单位应为**尺**"。**二者冲突。** 先决定单一真相：
- 若项目约定**米**（公制）→ 手册措辞改为"米"，脚本断言 length_m 即可；
- 若约定**英尺**（美制/Revit 默认项目单位常为 feet）→ 改服务端为 `UnitTypeId.Feet` 并字段改名 `length_ft`。
别两边都留旧说法。**这是我在你机器跑之前就能确定的、真实的验收阻塞点。**

## D. MCP 客户端连通（§2.2 末）
```bash
# env: REVIT_HOST=127.0.0.1 REVIT_HTTP_PORT=9876 REVIT_TOKEN=<token>
python -m src.McpServer.server          # stdio；配到 Claude Desktop / Cursor
```
或跑 `mcp_smoke.py`（需 `pip install mcp httpx`）：调 `place_openings(dry_run=True)` 取 plan_hash → `dry_run=False` 回传同一 plan_hash，核对两次 plan_hash 一致。

## E. 交回内容（手册 §5）
1. `dotnet build` / `dotnet test` 成功日志（关键：TestPriorityTaskQueue 通过）。
2. `Verify-RevitBridge.ps1` 的汇总输出 + 生成的 `verify_revit_*.json`。
3. `/list_walls` 与 `/place_openings` 两段式实测返回 JSON。
4. 你对 C 项单位问题的决定（米 or 英尺）。
