# 工程验收工具

把「文件生成成功」与「产物工程正确」分开。每个结论都要有可复算的证据，
没有证据的项一律标 `NOT_VERIFIED`，不冒充通过。

## 三个脚本

| 脚本 | 判据 | 退出码 |
| --- | --- | --- |
| `audit_repository.py` | HEAD/分支、指定提交在历史中、Print3D/Mesh3D 源文件齐全、README 登记入口、工作树无泄露凭据 | 0 全 PASS / 1 有 FAIL |
| `verify_artifacts.py` | 打印包独立读回：STL 闭合流形/法向/落床面/无 NaN、3MF 单位与 OPC、DXF R12+mm、SVG A3+比例+无溢出 | 0 PASS / 1 FAIL / 2 产物缺失 |
| `run_acceptance.py` | 串起上面两项 + 全量单测 + Print3D 全流程，汇总 PASS/FAIL/NOT_VERIFIED | 0 全 PASS / 1 有 FAIL |

```bash
python tools/acceptance/audit_repository.py --expect-sha 6059cab
python tools/acceptance/verify_artifacts.py --outdir out/print --json out/acceptance.json
python tools/acceptance/run_acceptance.py --json out/acceptance_summary.json
```

`verify_artifacts.py` 不调用任何写盘路径，只从磁盘重新解析产物并计算几何指标——
这样它校验的是「交付出去的文件本身」，而不是写盘时内存里的对象。

## 逐项判据

### 仓库审计（本地 git 元数据，不联网）

- HEAD 非空、分支可识别
- 指定提交 SHA 在 `--all` 历史中
- `EXPECT_FILES` 清单全部存在（Print3D 9 个 + Mesh3D 2 个 + 测试）
- README 含 `src.Print3D.run_print3d` 入口
- 工作树文本文件中无 `ghp_` / `github_pat_` 凭据

### 打印包独立读回

| 项目 | 判据 | 为什么 |
| --- | --- | --- |
| STL 闭合流形 | 每条无向边恰好出现 2 次 | 水密才能切片 |
| STL 法向朝外 | 有向体积 > 0 | 法向反了打印会失败 |
| STL 落床面 | `min(z) >= -1e-4` | 姿态变换必须真正作用于几何 |
| STL 无 NaN/Inf | 全部顶点有限 | 数值退化 |
| 3MF unit | `unit="millimeter"` | STL 不存单位，换算错就是「15m 打成 15mm」 |
| 3MF OPC | rels + content-types 含 3MF 标识 | 切片软件能否打开 |
| 3MF build | 每个 build item 指向有效 object | 逐板件数对账 |
| DXF | `AC1009`(R12) + `$INSUNITS=4` + LINE/TEXT 尺寸链 + 图层表 | CAD 可读、量出来是真实 mm |
| SVG | 可解析 + A3 420×297mm + 比例标注 + 标题栏无溢出 | 图纸能直接打印贴装箱单 |

### 恒定 NOT_VERIFIED（需真机环境）

- **WebGL 像素级交互/点选**：需有 GPU 的真实浏览器；无头沙箱连最小 WebGL 页面都返回 `GL_NULL`，
  不能据此判定查看器代码有问题，也不能声称已验收。
- **DXF 在真实 CAD 打开**：结构级读回 ≠ CAD 兼容。
- **Revit 2022–2026 编译与实机加载**：需 Windows + .NET SDK + RevitAPI.dll + 真机 Revit。
  CI 里找不到 RevitAPI.dll 就跳过，并在日志写明「跳过不等于通过」。
- **切片与 G-code**：未实现；耗材/工时为解析估算，最终以切片软件为准。

## CI 接入

`.github/workflows/ci.yml` 在 Print3D 生成打印包后增加两步：
`verify_artifacts.py`（独立读回）与 `run_acceptance.py`（汇总）。
任何自动项 FAIL 都会让 CI 变红——不再把「测试数量多」当成质量证明。
