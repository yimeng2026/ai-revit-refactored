# -*- coding: utf-8 -*-
"""make_fake_shapes.py — 生成假 MEP 管段数据 (shapes.pkl)，用于 s3_clash.py 可行性探测。

无需 Blender/ifcopenshell：直接把管段表示为 3D 线段 + 半径（圆柱中轴），
s3_clash 用纯几何(线段最近距离)分类 hard/clearance/touch，复现手册 §3.1 的
"7 类 / hard=1 / clearance=2 / touch=0" 场景，回答关键问题：安全间距类是否为 0、
接触/间隙类的实际比例。坐标系 mm，Z 向上。
"""
import pickle

# 系统优先级（keep/yield）：重力排水/雨水(SE/SF)与结构预留优先(keep)，压力水(P)/送排风(D/T)避让(yield)
SYSTEM_PRIORITY = {"SE": 0, "SF": 0, "Z": 1, "T": 2, "P": 2, "D": 3, "C": 3}

# 假场景（手册 §3.1 目标）：1 处跨系统硬碰撞 + 2 处净距不足 + 0 处恰好接触
# 坐标 mm，Z 向上；每管为 3D 线段中轴 + 直径。
PIPES = [
    {"id": "P-01", "system": "P",  "dia": 100, "a": [0, 0, 0],        "b": [10000, 0, 0]},         # 给水 X 向
    {"id": "T-01", "system": "T",  "dia": 100, "a": [5000, -5000, 40],"b": [5000, 5000, 40]},       # 通风 Y 向, 最近距40<100 -> 硬碰撞
    {"id": "D-01", "system": "D",  "dia": 200, "a": [2000, 2000, 0],  "b": [2000, 2000, 3000]},     # 风管 Z 向
    {"id": "D-02", "system": "D",  "dia": 200, "a": [7000, 2000, 0],  "b": [7000, 2000, 3000]},     # 风管 Z 向
    {"id": "T-02", "system": "T",  "dia": 60,  "a": [0, 2150, 1500],  "b": [10000, 2150, 1500]},    # 通风 X 向, 距D-01/D-02各150 -> 两处净距不足
    {"id": "SE-01","system": "SE", "dia": 150, "a": [0, 5000, 3400],  "b": [12000, 5000, 3360]},    # 重力污水, 远离
    {"id": "SF-01","system": "SF", "dia": 110, "a": [0, 5200, 3400],  "b": [12000, 5200, 3363]},    # 雨水, 远离
    {"id": "Z-01", "system": "Z",  "dia": 80,  "a": [9000, 9000, 0],  "b": [9000, 9000, 3800]},     # 喷淋立管, 远离
]

MIN_CLEARANCE = 50   # 系统间最小施工净距 mm

def main():
    data = {"min_clearance": MIN_CLEARANCE, "priority": SYSTEM_PRIORITY, "pipes": PIPES}
    with open("shapes.pkl", "wb") as f:
        pickle.dump(data, f)
    print("wrote shapes.pkl with %d pipe segments" % len(PIPES))

if __name__ == "__main__":
    main()
