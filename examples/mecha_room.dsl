# -*- coding: utf-8 -*-
"""Example drawing DSL for the Stage-2 pipeline (s1 -> s2 -> IFC).

Units: millimetres only (SemanticLayer enforces meta.unit == "mm").
Grid spacings are 3M-module multiples so validator item "轴距 3M 模数" passes.
Materials come from SemanticLayer.validator.MATERIALS (whitelist -> 算量可用).

Geometry (plan):
    y=9000  A3 ---- W-E ---- B3 ---- W-D -------- C3
                     |                  |           |
                     |   R-HALL         |  R-MACHINE|
                     |                  |           |
    y=0     A1 ---- W-A ---- B1 ---- W-B --------- C1
                    (B3..B1 之间是内隔墙 W-G)

MEP 段特意布置成能同时命中 s3_clash 的 hard / clearance / touch 三类，
用作 §3.2 的几何自检输入。
"""

project("机电机房-示例", unit="mm", code=["GB 50016-2014(2018)", "GB 50096-2011", "GB/T 50001"])

level("1F", elevation=0, height=4000)
level("2F", elevation=4000, height=4000)

# 轴线：A/B/C 为 X 向定位，1/2/3 为 Y 向定位
grid_axis("A", x=0)
grid_axis("B", x=3000)
grid_axis("C", x=15000)
grid_axis("1", y=0)
grid_axis("2", y=3000)
grid_axis("3", y=9000)

# 外围护 + 内隔墙（W-H 演示多标高）
wall("W-A", ("A", "1"), ("B", "1"), 200, "MU10-brick", level="1F")
wall("W-B", ("B", "1"), ("C", "1"), 200, "MU10-brick", level="1F")
wall("W-C", ("C", "1"), ("C", "3"), 200, "MU10-brick", level="1F")
wall("W-D", ("C", "3"), ("B", "3"), 200, "MU10-brick", level="1F")
wall("W-E", ("B", "3"), ("A", "3"), 200, "MU10-brick", level="1F")
wall("W-F", ("A", "3"), ("A", "1"), 200, "MU10-brick", level="1F")
wall("W-G", ("B", "1"), ("B", "3"), 100, "AAC-A5.0", level="1F")
wall("W-H", ("A", "1"), ("C", "1"), 200, "MU10-brick", level="2F")

# 洞口（dist 为沿墙起点毫米数；疏散门宽 >= DOOR_MIN=900）
door("D-01", "W-A", dist=800, width=1000, height=2100, family="M1021")
door("D-02", "W-G", dist=1500, width=900, height=2100, family="M0921")
door("D-03", "W-C", dist=1500, width=1200, height=2100, family="M1221")
window("N-01", "W-B", dist=1500, sill=900, width=1500, height=1500, family="C1515")
window("N-02", "W-D", dist=1000, sill=900, width=1000, height=1000, family="C1010")
window("N-03", "W-C", dist=6000, sill=900, width=1800, height=1200, family="C1812")
window("N-04", "W-F", dist=1200, sill=900, width=1500, height=1500, family="C1515")
window("N-05", "W-F", dist=4900, sill=900, width=1800, height=1200, family="C1812")

slab("S-1F", "1F", 150, "C30")

room("R-HALL", ["W-A", "W-G", "W-E", "W-F"], min_area=5.0, window_floor_ratio_min=1.0 / 7.0)
room("R-MACHINE", ["W-G", "W-B", "W-C", "W-D"], min_area=4.0, window_floor_ratio_min=1.0 / 7.0)

# MEP 管段（from_pt / to_pt 为 [x, y, z] 毫米）
duct("D-101", "SF", [400, 320], [500, 500, 3200], [7000, 500, 3200], insulation=25)
duct("D-102", "EF", [500, 400], [7000, 500, 3250], [7000, 3500, 3250], insulation=25)
pipe("P-201", "CHW", 89, [13000, 400, 3355], [13000, 3500, 3355], insulation=30)
pipe("P-202", "SE", 110, [500, 7500, 3048], [3500, 7500, 2952], slope=0.032)
tray("T-301", "EL", [300, 100], [500, 1200, 3675], [14000, 1200, 3675])
beam("B-401", [300, 500], [0, 2000, 3500], [9000, 2000, 3500])

emit()
