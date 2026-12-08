# AI 产物的五化：现状诊断与扩展路线

> 核心命题：本项目的价值不在"AI 能生成一段 DSL"，而在**把 AI 产物变成工程上可交付、
> 工业上可复制、实体上可制造、业务上可用、规范上可审计的东西**。
> 本文只写基于仓库现状的判断，不写空想。

## 一、诊断：产出侧已成型，决策侧是空白

把现有能力按"从 AI 到现实"的链条排开：

| 环节 | 现状 | 证据 |
| --- | --- | --- |
| AI 产物入口 | DSL 编译器 + AST 白名单 + 12 项规范校验 | `src/SemanticLayer` |
| 语义 → 工程数据 | IFC4 导出 + 内核几何对账 + 碰撞分类 | `src/IFCPipeline` `src/ClashLab` |
| 工程数据 → 3D | 网格 + obj/ply/stl/glb + 点选查看器 | `src/Mesh3D` |
| 3D → 物理模型 | 缩尺 3D 打印包（3MF/STL/图纸） | `src/Print3D` |
| **工程决策 / 算量 / 采购** | **空白** | 此前无任何模块 |
| **1:1 实体加工 / 下料** | **空白**（只有 1:50 缩尺模型） | 此前无任何模块 |
| 工程化基础设施 | 契约/验收/CI（本轮已补强） | `tools/acceptance` `.github/workflows/ci.yml` |

结论：**五化里，"规范化""工程化"已有骨架，"实体化""实用化"存在结构性缺口**。
继续堆"再出一种文件格式"边际价值很低；补上算量与加工清单，价值最大。

## 二、五化各自的定义与判据

| 化 | 含义（在本项目里） | 判据（可复核） |
| --- | --- | --- |
| **工程化** | 产物可构建、可测试、可追溯、可复算 | CI 全绿；验收脚本逐项 PASS/FAIL/NOT_VERIFIED；内容哈希可追溯 |
| **工业化** | 同一输入稳定产出、批量一致、可排产 | 确定性构建；批处理后逐件对账；无随机 GUID/时间戳漂移 |
| **实体化** | 能指导真实制造，而非只给缩尺模型 | 1:1 净料尺寸 + 体积守恒 + 材料清单 + 可对账 |
| **实用化** | 工程师/造价/采购每天真能用的东西 | 工程量清单、BOM、成本与采购依据，Excel/SVG 可交付 |
| **规范化** | 规则可引用、可版本化、可审计 | 校验项带规范条文引用；口径写明；不确定的标 NOT_VERIFIED |

## 三、本轮落地的两个垂直切片

### 切片 1：实用化 — `src/QuantityTakeoff`（工程量清单 / BOQ）

一条命令从解析几何出分部分项工程量：

```bash
python -m src.QuantityTakeoff.run_takeoff --shapes examples/mecha_room.shapes.json --outdir out/boq
```

- **单一真相**：几何量取 `shapes.json` 的解析实体，密度取 `validator.MATERIALS`，
  没有第二份密度表、不重新从三角网格算。
- 输出 `boq.json`（机读）+ `boq.csv`（Excel 可开，UTF-8 BOM）+ `boq.svg`（A4 可打印）。
- 实测示例：25 件 → 7 个分部，已知材料总重 137,852 kg；墙体 50.923 m³、楼板 20.25 m³。
- **诚实的口径**：MEP/门窗无密度档案 → 重量标 `unknown_density`，不编密度。
- **对账抓出隐藏问题**：`shapes.volume_mm3.tubes` 含保温（3.66 m³），逐件 `volume_mm3`
  是净管体（2.31 m³），差额 1.35 m³ 是保温层——模块把它**显式列出**，而不是藏进容差。
- 从 DSL 现算时拿不到 IFC 对账 → 标 `NOT_VERIFIED`，不冒充 PASS。

### 切片 2：实体化 — `src/Fabrication`（1:1 构件加工清单）

一条命令把墙体按洞口切成可下料净料块：

```bash
python -m src.Fabrication.run_fabrication --shapes examples/mecha_room.shapes.json --outdir out/fab
```

- **与网格同源**：直接复用 `tessellate._wall_nodes` 的切段算法，只取净料尺寸，
  不重写第二套切段逻辑（否则两处迟早算出不同块数）。
- 实测示例：8 面墙 → 29 块净料，逐面墙体积守恒 `rel_diff=0.0`；
  每块标注 `长×厚×高 mm`、材料、楼层、中心坐标，洞口原样带出供加工核对。
- `scale="1:1（真实尺寸，非缩尺模型）"`——明确区别于 Print3D 的 1:50 展示模型。
- 输出 `cutlist.json` / `cutlist.csv` / `cutlist.svg`（A4 车间下料单）。

## 四、优先级排序（接下来该做什么）

按"价值 ÷ 风险"排序，先做前两项：

| 优先级 | 扩展 | 为什么 |
| --- | --- | --- |
| **P0** | 把算量/加工清单接入验收与 CI | 已在做，确保不回归 |
| **P1** | 规则包外置（rule pack） | 现状 12 项校验硬编码在 validator.py，规范条文散落；抽成可版本化 JSON 规则集，才能谈"规范化可审计" |
| **P1** | 确定性构建 | 3MF 的 GUID/时间戳随复跑变化 → 同一输入产物不同字节，CI 无法判断回归；改为内容寻址 + SHA256 manifest |
| **P2** | 成本与采购清单 | 有了 BOQ 与 BOM，接单价库即可出造价估算（需明确"参考价，非报价"）；采购规格书 |
| **P2** | 方案变体对比 | 同一需求多个 DSL 变体 → 算量/成本/碰撞对比矩阵，支撑选型 |
| **P3** | Revit 实机闭环 | 需 Windows + RevitAPI.dll；CI 已设计"缺失即跳过 ≠ 通过" |

## 五、明确不做/不假装做

- BOQ 是**设计阶段工程量近似**，不是 GB 50500 清单计价：无损耗、工作面、措施项。
- 加工清单的净料尺寸**未含加工余量、锯缝、损耗**，现场下料需另加工艺余量。
- 没有把缩尺模型当成实体制造：Print3D 是模型，Fabrication 才是 1:1 下料依据。
- 没有单价库时不报造价数字，避免把估算当报价。
- 所有 `NOT_VERIFIED`（IFC 内核不可用、Revit 实机、WebGL 像素）保持原样标注。

## 六、复现

```bash
python -m unittest discover -s tests/unit -v                    # 全量测试
python -m src.QuantityTakeoff.run_takeoff --outdir out/boq      # 工程量清单
python -m src.Fabrication.run_fabrication --outdir out/fab      # 1:1 加工清单
python tools/acceptance/run_acceptance.py                       # 验收汇总
```
