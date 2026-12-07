# 验收工具集（tools/verify_revit + tools/mock_bridge）

## 三个工具，各自能证明什么

| 工具 | 环境 | 证明 |
|---|---|---|
| `verify_revit/Verify-RevitBridge.ps1` | Windows + 真 Revit（或任何端点） | 端点契约：鉴权、单位自描述、两阶段护栏、任务查询 |
| `verify_revit/mcp_smoke.py` | 任何装了 httpx 的机器 | **Python MCP 客户端这条真实代码路径**可用（字段大小写、PBH2 hash 一致性） |
| `mock_bridge/selftest.py` | 任何有 Python 3 的机器 | 契约逻辑本身可跑通，不依赖 Revit / 不依赖 pwsh |

三者的判据必须一致，所以 `tests/unit/test_verify_kit_contract.py` 会：
1. 从 ps1 里抽出它请求的端点，逐个打到 mock 上，mock 若没实现就红；
2. 跑 `selftest.py`（含 `--commit`）并断言每一步的期望码；
3. 检查 ps1 里不再残留 PowerShell 5.1 不认的 `-SkipHttpErrorCheck`
   （那会让 401/400 步骤在 catch 里被当成 PASS —— 恒绿的验收脚本比没有脚本更危险）。

## 跨平台先跑一遍（无需 Revit）

```bash
python tools/mock_bridge/selftest.py            # 17 步全 PASS 才算契约没坏
python tools/verify_revit/mcp_smoke.py --serve-mock
python -m unittest discover -s tests/unit -v    # 全仓测试
```

## 真机跑法

```powershell
# 装了 Revit 且插件已加载（/ping 能回）之后：
pwsh -File tools/verify_revit/Verify-RevitBridge.ps1 -Port 9876
powershell -ExecutionPolicy Bypass -File tools/verify_revit/Verify-RevitBridge.ps1   # 5.1 同样可用
pwsh -File tools/verify_revit/Verify-RevitBridge.ps1 -Commit      # 唯一会真写模型的一步
```

token 解析顺序：`-Token` → `REVIT_TOKEN` → `%APPDATA%\AiRevitAddin\token.txt`；
三者都没有就直接 FAIL 并退出 2（不再让后续步骤用空 token 跑出"假绿"）。

## 每步的判据来自哪里

- 单位：读 `/meta` 的 `unit_contract` 与响应里的 `units.fields`，脚本不再自行断言米或英尺
  （手册 §2.2 的"应为尺"已作废，见 `docs/UNIT-CONTRACT.md`）。
- plan_hash：形状 `^[0-9a-f]{16}$` + **同 items 重复 plan 必须同 hash** +
  **改 1mm 定位必须换 hash** + **旧 hash 配新 items 必须 400**。
  规范与向量见 `docs/PLAN-HASH-CONTRACT.md`。
- execute：`202` 之后轮询 `/task/{id}` 到终态，并打印 `errors`（不吞异常）。

## 输出物

- `verify_revit_<时间戳>.json`（脚本目录当前工作区）
- `mcp_smoke.py` 与 `selftest.py` 的退出码供 CI 直接判红绿

## mock 的边界（别把它当 Revit）

`/ping /meta /capabilities /list_walls /list_levels /place_openings/plan /place_openings/execute
/task/{id}` 有实现；`/export*`、`/ws` 返回 404 并在 `/meta.notImplemented` 里自报；
`BulkDeleteExecutor / BulkUpdateExecutor / RollbackExecutor` 在真实 Add-in 里也**没有路由**
（`meta()["unroutedInRealServer"]` 同样自报）。
mock 能证明的是契约与状态机，不能证明 Revit 事务、族符号、外部事件调度。
