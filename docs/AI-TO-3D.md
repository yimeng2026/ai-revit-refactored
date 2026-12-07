# AI 产物 → 3D 模型（src/Mesh3D）

把 AI 生成的语义模型（DSL / `model.json`）变成 **能直接打开的 3D 文件**，
并与已有的 IFC 路径做三方体积对账。全部零新增依赖（`ifcopenshell` 仅用于可选的 IFC 对账）。

## 一条命令

```bash
python src/Mesh3D/run_mesh3d.py                      # 默认 examples/mecha_room.dsl -> examples/
python src/Mesh3D/run_mesh3d.py my.dsl --outdir out --with-viewer
```

产出（实测 `examples/`）：

| 文件 | 用途 | 关键数字 |
|---|---|---|
| `mecha_room.scene.json` | 本仓可点选场景（构件 ↔ 语义锚点） | 46 节点 / 784 三角面 |
| `mecha_room.obj` + `.mtl` | Blender、Revit Direct Design、CAD 工具 | 按语义分组成 `o <mark>` + 材质分组 |
| （同一份 `.glb` 也能被 `web/viewer.html` 旁路加载） | | 46 节点 / 784 三角面 / 水密 |
| `mecha_room.ply` | MeshLab / CloudCompare | 顶点色 = 语义类别色 |
| `mecha_room.stl` | 切片/算量复核 | binary，50 字节/三角形，**默认写毫米**（STL 无单位字段） |
| `mecha_room.glb` / `.gltf` | 浏览器、Cesium、游戏引擎 | 自包含，glTF 2.0 |
| `mecha_room.manifest.json` | 单位、包围盒、体积对账、node 索引 | `volume_reconciliation.mismatch = []` |
| `index.html`（`--with-viewer`） | 零依赖 WebGL 查看器（可点选构件看语义） | 见文末 |

退出码：0 成功；2 语义模型有 blocker（不出几何）；3 与 IFC 内核几何对不上。

## 本次为打印做的打磨（都在 tests/unit/test_mesh3d.py 里）

* `build_scene(..., unit="m"|"mm")`：**只有一套顶点生成逻辑**，切到 mm 是整体换算 + 标注单位，
  不分叉出第二份"打印专用网格代码"（那种代码迟早和渲染版算出不同的数）。
* 每个 node 现在带 `normals / bbox / surface_units2 / volume_unit / manifold / outward /
  degenerate_triangles`，打印校核不需要再算一遍。
  - `outward` 用**带符号体积**判定；`degenerate_triangles` 数零面积三角形（之前没有这个检查）。
* 新增 `src/Mesh3D/printing.py`：3MF 写出与读回（`unit="millimeter"`、object/build item/基色材料），
  分件 STL 写出与读回。STL 的单位换算走统一入口 `unit_scale(scene_unit, target)`，
  避免"scene 已是 mm，又乘一次 1000"的双乘错误 —— 这个错我自己犯过，读回测试第一件事就是抓它。
* 新增 `tessellate.clip_polygon()`（Sutherland-Hodgman），供 Print3D 沿切割面**精确**再分棱柱。
* 图元参数（`node["prim"]`）随节点一起导出：打印端按 box/swept 的参数复算子件，
  而不是在三角网上动刀。

## 单位与坐标系

| 位置 | 单位 | 上方向 |
|---|---|---|
| DSL / model.json / shapes.json | mm | Z |
| scene.json / OBJ / PLY / STL | m | Z |
| glTF / GLB | m | **Y**（规范如此，导出时做 `(x,y,z)->(x,z,y)` 并同步翻转三角形绕序） |

`tests/unit/test_mesh3d.py::test_glb_roundtrip_reads_back_same_geometry` 会把 GLB **读回来**
逐个顶点核对置换与绕序，并检查 accessor 的 `min/max` —— 这两处写错时，
模型在浏览器里会朝向正确但包围盒飞到太空或直接消失，光看文件是发现不了的。

## 几何怎么来的

`tessellate.py` 只吃 `src/IFCPipeline/geomspec.py` 的解析几何（单一真相），不做第二套尺寸计算：

* **墙**：沿墙轴按洞口边界切段，每段再在竖向上扣掉洞口区间 —— 得到**互不重叠的长方体集合**，
  等价于对贯通洞口做精确布尔差。实测与 geomspec 的净体积一致到 **1e-14 m³**。
  这也是为什么墙网格能水密（每块都是闭合壳），而"墙面 + 洞口面片"的偷懒做法不能。
* **圆管**：`cylinder()` 正棱柱近似。内接棱柱体积只会偏小，偏差 ≈ `2π²/(3N²)`；
  N=32 时 0.64%，测试用单调收敛断言锁死（段数增加误差必须下降，否则棱柱构造有错）。
* **矩形风管/桥架/梁**：`swept_box()` 沿任意方向扫掠矩形，包含保温层双边外扩。
* **房间**：`bounded_by` 轴网环闭合成竖直棱柱，`approximate: true`（语义层没有闭合边数据）。
* **门窗**：作为独立薄体放在洞口中心，`semantic` 里带 `host_wall / distFromStart_mm / sill_mm / family` ——
  也就是能从 3D 里点一个门，反查它对应 `/place_openings` 的哪一条 item。

每个 node 都带 `semantic`（type/mark/system/level/尺寸），这是"AI 产物 ↔ 模型"的双向锚点。

## 与 Revit / IFC 的分工

* **Revit 真模型**由 `BridgeServer /place_openings` 两阶段执行，本目录**不**直接写 .rvt；
* **IFC** 由 `src/IFCPipeline/to_ifc.py` 写，网格由本目录写；两条路径同源于 geomspec，
  所以差异会立刻在 `scene_from_ifc.compare()` 的对账里暴露。
* `run_mesh3d.py` 默认顺带做这次对账。

## 与 3D 打印的接缝

`src/Print3D` 直接吃本模块的图元参数（`node["prim"]`），
所以分件切割是对 **box / swept / prism** 做精确再参数化，而不是往三角网上插刀
—— 这一点决定了切出来的每件仍然水密、可切片。详见 `docs/3D-PRINT.md`。

## 查看

```bash
python -m http.server 8000 -d examples      # 或直接把 examples/index.html 拖进浏览器
```

`web/viewer.html` 是零依赖 WebGL 查看器：图层开关、正交/透视、轨道/缩放/平移、
**单击选择构件并显示其语义与体积**，可拖入任意 `*.scene.json`。
沙箱里没有可用的 Chromium 二进制，因此这里只做到
"用 node 对整个脚本做了语法校验 + 逻辑靠 scene.json 结构自证"，
渲染与拾取需要你在浏览器里跑一次（我没法替你确认像素）。

## 已知边界

1. 不做真实布尔运算库（CGAL/Manifold）：墙体靠可精确分解的长方体集合等价实现，
   **非贯通**洞口（洞口上下留肉、或侧向不贯通）不会被自动处理 —— 会被切穿；
   语义层的 `window/door` 定义就是贯通洞口，所以当前数据下正确。若以后加"埋入式设备"，
   需要引入 CSG 库（已留 TODO 在 `tessellate._wall_nodes`）。
2. 曲面/弧墙/坡屋面不支持（语义层本身没有）。
3. 无贴图/UV/PBR 材质库，只有语义颜色。
4. 网格是近似表示（圆截面离散化），**不能**当作算量依据；算量用 `shapes.json` 的解析体积。
