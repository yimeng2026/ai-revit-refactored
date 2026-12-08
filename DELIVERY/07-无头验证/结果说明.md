# 成果：Revit 插件无需装 Revit、无需 GPU 也能编译 + 跑测试

**结论（可复核）**：C# Revit 插件现在在一台普通 Windows 上即可 **编译 + 单元测试全绿**，不依赖任何 Revit 安装、不依赖独立显卡。

## 已达成（本机实测）
| 项 | 结果 |
|---|---|
| .NET SDK | 已装 8.0.428 |
| Revit API 桩 | `stub/RevitAPI` + `stub/RevitAPIUI`（netstandard2.0，编译期可用；几何方法一律抛 `NotImplementedException`，绝不伪造） |
| C# 插件编译 | `dotnet build … -f net8.0-windows -p:RevitApiPath=stub/bin` → **成功** |
| C# 单元测试 | `dotnet test …` → **7 通过 / 0 失败**（PlanHash PBH2 + PriorityTaskQueue） |
| Python 全量 | **181 passed / 1 skipped** |

## 复现（三条命令）
```bash
dotnet build stub/RevitAPIUI/RevitAPIUI.csproj -c Release -o stub/bin
dotnet build src/BridgeServer/AiRevitAddin.csproj -c Release -f net8.0-windows -p:RevitApiPath=stub/bin
dotnet test  tests/AiRevitAddin.Tests.csproj -c Release -f net8.0-windows -p:RevitApiPath=stub/bin
```
CI 的 `dotnet` 作业已内置这三步——**从此 C# 逻辑每次提交都真跑，不再“遇缺 Revit 就跳过”**。

## 这套办法顺带揪出并修复的 4 个真实缺陷（此前 C# 从不被编译，全被 CI 跳过掩盖）
1. `TestPlanHash.cs` 方法名里含空格（非法标识符，根本编不过）。
2. 缺 `using System.Linq;`（`.Select` 不可用）。
3. UTF-8 字节长度断言写错：`"洞口"` 是 6 字节，测试写死 4。
4. **PBH2 跨语言契约 bug**：`OpeningItem` 用 camelCase `[JsonPropertyName]`，golden 用 PascalCase，测试反序列化没开 `PropertyNameCaseInsensitive` → 字段全落默认、hash 与 Python/golden 不符。这直接影响两阶段写入门禁的跨端一致性，是最有价值的一处修复。

## 边界（不是限制，是分工）
- 桩让**我们自己的 C# 逻辑**（路由、鉴权、plan_hash、单位换算、任务队列、幂等、回滚编排）可无头编译与测试。
- **真实 Revit 几何/族实例创建**仍需真机 Revit（这属于“现场验收”，本就该在装了 Revit 的机器上做一次端到端确认）；桩刻意对这些调用抛异常，**不会给出假绿**。
