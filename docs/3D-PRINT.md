# AI 产物 → 3D 打印（src/Print3D）

把语义模型变成**能上机的一包东西**：分件、幅面/壁厚校核、摆放姿态、床面排版、
3MF + 逐件 STL、带尺寸的图纸（DXF + SVG）。全部零新增依赖。

```bash
python src/Print3D/run_print3d.py                      # 默认 examples/mecha_room.dsl, 1:50, Bambu A1, PLA
python src/Print3D/run_print3d.py my.dsl --scale 1:25 --printer voron_350 --outdir out/print
python src/Print3D/run_print3d.py --list-printers      # 机型/材料档案
```

实测输出（`examples/mecha_room.dsl`，1:50、Bambu A1、PLA、层高 0.2、3 周壁、15% 填充）：

```
[print] 打印件 47 个 / 床 3 张 / 耗材 362.13 g / 预估 7.8 h
[print] 水密=True 朝外=True blocker=0 warn=0
```

## 交付物（`examples/print/`）

| 文件 | 内容 |
|---|---|
| `*_plate01..NN.3mf` | **逐板 3MF**：`unit="millimeter"`、每件一个 object、build item 带排版平移、metadata 带比例/机型/材料/层高、语义色 basematerials |
| `*_all_pieces.3mf` | 全部件未排版（自己摆时用） |
| `stl/*.stl` | 逐件 binary STL（毫米）—— 分件打印后拼装 |
| `*_plan.dxf` | 平面图 R12：墙轮廓/洞口/构件号/**轴距尺寸链**，`$INSUNITS=4`（毫米，模型 1:1） |
| `*_sections.dxf` | 立面/剖面：层高、窗台、洞口高，标注真实数 |
| `*_plan.svg` | A3 图框平面图 + 尺寸 + 图例 + 标题栏（打印比例与图形比例分开标） |
| `*_parts.svg` | 件明细：每件俯投影 + 真实 mm + 姿态 + 耗材/工时 + ⛔/! 标记 |
| `*_layout.svg` | 床面排版图：床框、件位、编号、逐板利用率/克数/工时 |
| `*_print_plan.json` | 机读方案（profile、每件分析、排版、文件清单） |
| `index.html` | 交付页，链到上面所有 |

## 判据（都是可复核的，不是"看起来能打"）

| 检查 | 判据 | 触发 |
|---|---|---|
| `too_thin` | 缩放后最薄边 < `max(2×喷嘴, 2×层厚)` | **blocker**：切片会得到破面 |
| `does_not_fit` | 缩放后包围盒某轴 > 成型空间 | blocker（先递归拆分，见下） |
| `not_watertight` / `inward_normals` | 边流形性 / 带符号体积正负 | blocker |
| `too_tall` / `unplaced` | Z 超高 / 排不进任何床 | blocker |
| `supports_advised` | 朝下且离床 >1.5 层的面积占比 >15% | warn |
| `tall_thin_stability` | 高 > 3× 平面尺寸且底接触小 | warn |
| `degenerate_triangles` | 零面积三角形 | warn |

1:50 时该模型最薄边 2.0mm ≥ 0.8mm → 0 blocker；
**1:200 时最薄边 0.5mm → 8 个 `too_thin` blocker，退出码 3**（同一份几何，只改比例）。
测试 `tests/unit/test_print3d.py::TestThinFeatureAtSmallScale` 就是锁这个行为。

## 三个容易做错、因此专门写测试的点

1. **STL/3MF 一律毫米。** STL 不存单位，切片软件按 mm 解释；scene 内部是米。
   `Mesh3D.writers.write_stl` 的默认 `unit="mm"` 会 ×1000，测试同时写
   `unit="m"` 版本并断言两者**数值不同**且体积差 1e9 倍 —— 防止"忘记换算导致模型小 1000 倍"。
2. **摆放姿态必须落到网格上。** 曾经只把 `lay_flat` 记在字段里而没改变换，
   结果 3MF 里 transform 全是单位阵、STL 里墙还站着，图纸和实物对不上。
   现在 `orient.apply_orientation` 生成真实顶点，测试断言
   `after.bbox.size == chosen.bbox_mm` 且 `min(z) == 0`（坐在床面上）。
3. **拆分必须逐轴递归。** 15.0×9.0m 楼板在 1:25 是 600×360mm，
   只切长轴得到 300×360 仍然超出 350mm 床面，之前表现为"2 件排不进"。
   现在按最长超出轴轮转切分直到三轴都进床，并断言**切分前后体积守恒**
   （box/swept 是精确切分，prism 走 Sutherland-Hodgman 多边形裁剪）。

## 耗材与工时口径

`shell = perimeters × nozzle`，`plastic = shell_volume + (solid − shell_volume) × infill`，
再乘材料密度得克数；时间 = 塑料体积 ÷ 挤出速率 ×1.15（空驶/换层）。
这是 **±30% 的工程估算**，不是切片结果 —— 图纸与 JSON 里都写明模型与参数，
别拿它当报价依据。

## 已知边界

- 没有 G-code：切片必须在切片软件里做（沙箱没有 PrusaSlicer/Cura，我不会假装出时间轴）。
- 没有强度/拓扑优化，不做自动加筋、不做卡扣配合；分件只是"能放进床"，接缝处理要人工。
- 门窗按 `host_wall 厚度` 的薄板出件；真实门扇厚度语义层没有。
- 光固化（Resin）只做了幅面/层厚档案与最小特征判据，**没有**容器/液位与拔模检查。
- 房间（IfcSpace）是空腔，默认不参与打印（`--include` 可改）。
- 图纸是程序生成的示意级制图（尺寸链 + 图框 + 正投影），不是符合 GB/T 50001 的施工图深度。
