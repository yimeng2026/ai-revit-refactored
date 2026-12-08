# -*- coding: utf-8 -*-
"""QuantityTakeoff — AI 产物 → 工程量清单 / BOM（分部分项、可对账、可采购）。

数据源是 src/IFCPipeline 的解析几何（shapes.json），不是三角网格、不是第二套尺寸计算。
密度复用 src/SemanticLayer/validator.py 的 MATERIALS，避免两份密度表漂移。
"""
from .takeoff import build_takeoff, reconcile

__all__ = ["build_takeoff", "reconcile"]
