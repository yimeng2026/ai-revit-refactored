# -*- coding: utf-8 -*-
"""Fabrication — AI 产物 → 1:1 构件加工清单（下料尺寸、净料分解、可对账）。

与 Print3D 的区别：Print3D 出的是**缩尺模型**（1:50 摆上打印床），
Fabrication 出的是**真实尺寸的构件净料**（墙按洞口切块、标注下料尺寸），
是把 AI 产物接向实体建造/预制加工的接缝。
"""
from .cutlist import build_cutlist

__all__ = ["build_cutlist"]
