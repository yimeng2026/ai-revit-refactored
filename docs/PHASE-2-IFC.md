# 阶段二 §3.2：IFC 链路（s1_compile -> to_ifc -> s2_shapes -> s3_clash）

## 状态：本机已跑通，不再"受阻"

`HANDOVER-STATUS.md` 之前记的是"缺 ifcopenshell / 没有可用 Blender，故 §3.2 未做"。
复核结果：**`pip install ifcopenshell` 在本机可装（0.9.x），`ifcopenshell.geom` 内核可用**，
Blender 本来就不是必须（几何判定与建模器无关）。所以 §3.2 现在是可运行的代码 + 可复核的数：

```bash
pip install ifcopenshell                     # 只有做 IFOP/IFC 时才需要
python src/IFCPipeline/run_stage2.py         # DSL -> model.json -> .ifc -> shapes.json -> clash
```

示例：`examples/mecha_room.dsl`（6 面墙 + 8 洞口 + 2 风管 + 2 水管 + 1 桥架 + 1 梁 + 2 房间 + 1 楼板）。

## 单位

- 语义模型 / model.json / shapes.json / DSL：**mm**（`Dsl.project(unit="mm")` 强制）
- IFC：**m**（`IfcSIUnit METRE`，`to_ifc.mm2m()` 是唯一换算点）
- 与桥接层的关系见 `docs/UNIT-CONTRACT.md`：写 mm、读 m，IFC 用 m。

## 各件产出什么

| 件 | 作用 | 关键实现点 |
|---|---|---|
| `s1_compile.py` | `.dsl` -> `model.json` | AST 白名单编译 + 12 项校验；有 blocker 默认拒绝写出；同时给出 PBH2 的 `opening_plan_hash` |
| `geomspec.py` | 唯一几何真相 | 墙/洞口/管段/房间/楼板的中心、轴向、包围盒、体积（全 mm） |
| `to_ifc.py` | `model.json` -> `.ifc` | IfcProject→Site→Building→Storey；墙=IfcBlock + `IfcBooleanResult(DIFFERENCE)` 真开洞；管段=IfcExtrudedAreaSolid（圆/矩形截面，含保温）；房间=IfcSpace 竖直棱柱；每构件带 `Pset_AiRevit` |
| `s2_shapes.py` | `model.json` -> `shapes.json` | 兼容 `src/ClashLab/s3_clash.py` 的 `clash.{min_clearance,priority,pipes}` 载荷；`--ifc` 做内核交叉核对 |
| `run_stage2.py` | 一键全链 | 任一步不干净就非零退出 |

## "两条独立路径对账"是什么意思

`geomspec` 由 Python 解析式算体积/包围盒；`to_ifc` 把同一份 spec 写成 IFC 实体；
`s2_shapes --ifc` 再用 IfcOpenShell 的**C++ 内核**把文件重开、三角化、用散度定理重新算体积。
两者一致才说明 IFC 真写对了，而不是"自己写的几何自己验"。

实测（`python src/IFCPipeline/run_stage2.py`）：

```
[1/4] s1      counts={'walls': 8, 'openings': 8, 'ducts': 2, 'pipes': 2, 'trays': 1,
                     'beams': 1, 'rooms': 2, 'slabs': 1, 'blockers': 0, 'majors': 1}
[2/4] to_ifc  -> mecha_room.ifc  ~38 KB, 25 实体
        重开校验 schema=IFC4 构件=25 层级=1F/2F
[3/4] s2      -> mecha_room.shapes.json  核对 25 件，不一致 0 处
[4/4] s3      -> mecha_room.clash.json  {'hard': 2, 'touch': 1, 'clearance': 1} ...
```

## 这条链路替我们抓到的真实缺陷（都已修 + 有测试）

1. **`IfcBlock` 的 Position 是角点不是中心**：早期版本按中心传参，
   墙体会整体偏移半格、洞口布尔切空，墙体积多算约 12%（内核一算就露馅）。
2. **旋转墙的包围盒轴向写反**：`_box_solid` 的长/厚两轴固定到 X/Y，
   导致沿 Y 的墙"长度=厚度"；现在长边永远沿墙轴 `angle_rad`。
3. **标高被算两次**：storey placement 已含 elevation，构件几何又叠加一次，
   2F 墙跑到 8 m。现在几何一律相对所在 storey（`zref_mm`）。
4. **mcp 2.x 改名 FastMCP -> MCPServer**：`server.py` 直接 `ModuleNotFoundError`。
   现在两条导入路径都试，导入失败时给出可读提示。

## 已知边界（不假装做到）

- 洞口用布尔差表达，**没有** `IfcOpeningElement` + `IfcRelFillsElement`；
  真开洞走 Revit 侧 `/place_openings`，IFC 只是中间产物（这是设计选择，不是漏做）。
- 房间体积由 `bounded_by` 墙轴网环闭合成棱柱近似；楼板取墙轴网外包盒。
- 弧墙不支持（DSL 只能产生直线轴网），遇到零长轴直接报错而不是拉直。
- 碰撞等效半径取截面长边一半（含保温），偏保守，所以计数是"候选清单"。
  详细判据与人工决策标记见 `src/ClashLab/s3_clash.py` 与 `requires_human_decision`。
- `ifcopenshell` 没装时 `to_ifc` 返回 3（跳过），其余纯解析测试照常跑。
