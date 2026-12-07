"""Restricted Python DSL compiler with AST whitelist and sandboxed execution."""

from __future__ import annotations

import ast
import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Tuple


class DslError(Exception):
    """Raised when a DSL script fails static check or semantic compilation."""


ALLOWED_DSL_FUNCS = frozenset(
    {
        "project",
        "level",
        "grid_axis",
        "wall",
        "door",
        "window",
        "slab",
        "room",
        "duct",
        "pipe",
        "tray",
        "beam",
        "emit",
    }
)

SAFE_BUILTINS = frozenset({"range", "len", "min", "max", "abs", "round", "int", "float"})

SYSTEMS: Dict[str, Dict[str, Any]] = {
    "SF": {"kind": "air", "name": "送风", "priority": 3},
    "EF": {"kind": "air", "name": "排风", "priority": 3},
    "SE": {"kind": "gravity", "name": "污水", "priority": 5},
    "RW": {"kind": "gravity", "name": "雨水", "priority": 5},
    "HW": {"kind": "water", "name": "热水", "priority": 3},
    "CHW": {"kind": "water", "name": "冷冻水", "priority": 3},
    "EL": {"kind": "elec", "name": "电气", "priority": 1},
    "FA": {"kind": "fire", "name": "消防", "priority": 4},
    "STR": {"kind": "structure", "name": "结构", "priority": 6},
}

_BUILTIN_MAP: Dict[str, Any] = {
    "range": range,
    "len": len,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "int": int,
    "float": float,
}


def static_check(src: str) -> List[str]:
    """Validate DSL source against an AST whitelist before any execution."""
    errs: List[str] = []
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return [f"语法错误: {exc}"]

    allowed_calls = ALLOWED_DSL_FUNCS | SAFE_BUILTINS
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            errs.append("禁止 import")
        elif isinstance(node, ast.Name) and node.id.startswith("__"):
            errs.append(f"禁止双下划线标识符: {node.id}")
        elif isinstance(node, ast.Attribute):
            errs.append(f"禁止属性访问: .{node.attr}")
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                errs.append("禁止非直接函数调用 (如 obj.method() 或 lambda())")
            elif node.func.id not in allowed_calls:
                errs.append(f"禁止调用未授权函数: {node.func.id}")
    return errs


class Dsl:
    """In-memory parametric DSL builder producing a canonical semantic model."""

    def __init__(self) -> None:
        self.axes: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
        self.levels: Dict[str, Dict[str, Any]] = {}
        self.els: List[Dict[str, Any]] = []
        self.rooms: List[Dict[str, Any]] = []
        self.meta: Dict[str, Any] = {"name": "untitled", "unit": "mm", "code": []}
        self._emitted = False

    def project(self, name: str, unit: str = "mm", code: Optional[List[str]] = None) -> None:
        if unit != "mm":
            raise DslError("unit 必须为 mm")
        self.meta = {"name": name, "unit": unit, "code": list(code or [])}

    def level(self, name: str, elevation: float, height: float) -> None:
        if height <= 0:
            raise DslError(f"楼层 {name} 层高必须大于 0")
        self.levels[name] = {"elevation": float(elevation), "height": float(height)}

    def grid_axis(
        self, name: str, x: Optional[float] = None, y: Optional[float] = None
    ) -> None:
        if (x is None) == (y is None):
            raise DslError(f"轴线 {name} 必须且只能指定 x 或 y 之一")
        self.axes[name] = (
            float(x) if x is not None else None,
            float(y) if y is not None else None,
        )

    def _pt(self, pair: Tuple[str, str]) -> Tuple[float, float]:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise DslError(f"轴网交点必须是二元组，收到: {pair!r}")
        for k in pair:
            if k not in self.axes:
                raise DslError(f"轴 {k} 未定义，请先调用 grid_axis")
        (x1, y1), (x2, y2) = self.axes[pair[0]], self.axes[pair[1]]
        x = x1 if x1 is not None else x2
        y = y1 if y1 is not None else y2
        if x is None or y is None:
            raise DslError(f"{pair} 需一横一竖两根轴线才能求交点")
        return x, y

    def _mark(self, m: str) -> Dict[str, Any]:
        for e in self.els:
            if e["mark"] == m:
                return e
        raise DslError(f"找不到宿主构件: {m}")

    def wall(
        self,
        mark: str,
        from_axis: Tuple[str, str],
        to_axis: Tuple[str, str],
        thickness: float,
        material: str,
        level: Optional[str] = None,
        structural: bool = False,
    ) -> str:
        x1, y1 = self._pt(from_axis)
        x2, y2 = self._pt(to_axis)
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0:
            raise DslError(f"墙 {mark} 起止轴交点重合")
        if level is None and self.levels:
            level = next(iter(self.levels))
        self.els.append(
            {
                "type": "wall",
                "mark": mark,
                "level": level,
                "start": [x1, y1],
                "end": [x2, y2],
                "thickness": float(thickness),
                "material": material,
                "structural": bool(structural),
                "openings": [],
                "len": length,
            }
        )
        return mark

    def _opening(
        self,
        mark: str,
        typ: str,
        host: str,
        dist: float,
        sill: float,
        width: float,
        height: float,
        family: str,
    ) -> str:
        w = self._mark(host)
        if w["type"] != "wall":
            raise DslError(f"{host} 不是墙，不能挂载洞口")
        w["openings"].append(
            {
                "mark": mark,
                "type": typ,
                "dist": float(dist),
                "sill": float(sill),
                "width": float(width),
                "height": float(height),
                "family": family,
            }
        )
        return mark

    def door(
        self,
        mark: str,
        host: str,
        dist: float,
        width: float,
        height: float,
        family: str,
        sill: float = 0.0,
    ) -> str:
        return self._opening(mark, "door", host, dist, sill, width, height, family)

    def window(
        self,
        mark: str,
        host: str,
        dist: float,
        sill: float,
        width: float,
        height: float,
        family: str,
    ) -> str:
        return self._opening(mark, "window", host, dist, sill, width, height, family)

    def slab(self, mark: str, level: str, thickness: float, material: str) -> str:
        if self.levels and level not in self.levels:
            raise DslError(f"楼板 {mark} 引用了未定义楼层: {level}")
        self.els.append(
            {
                "type": "slab",
                "mark": mark,
                "level": level,
                "thickness": float(thickness),
                "material": material,
            }
        )
        return mark

    def room(
        self,
        name: str,
        bounded_by: List[str],
        min_area: Optional[float] = None,
        window_floor_ratio_min: Optional[float] = None,
    ) -> str:
        self.rooms.append(
            {
                "name": name,
                "bounded_by": list(bounded_by),
                "min_area": float(min_area) if min_area is not None else None,
                "wfr_min": (
                    float(window_floor_ratio_min)
                    if window_floor_ratio_min is not None
                    else None
                ),
            }
        )
        return name

    def _run_mep(
        self,
        mark: str,
        typ: str,
        system: str,
        a: List[float],
        b: List[float],
        **kw: Any,
    ) -> str:
        if system not in SYSTEMS:
            raise DslError(f"未知系统 {system}")
        if len(a) != 3 or len(b) != 3:
            raise DslError(f"{mark}: 起止点必须是 [x, y, z]")
        a_f = [float(v) for v in a]
        b_f = [float(v) for v in b]
        if a_f == b_f:
            raise DslError(f"{mark}: 起止点重合")
        if any(e["mark"] == mark for e in self.els):
            raise DslError(f"{mark}: Mark 重复")
        length = math.dist(a_f, b_f)
        if SYSTEMS[system]["kind"] == "gravity":
            slope = float(kw.get("slope", 0.0))
            if slope <= 0:
                raise DslError(f"{mark}: 重力管坡度必须 > 0")
            if abs(abs(a_f[2] - b_f[2]) - slope * length) > 5.0:
                raise DslError(
                    f"{mark}: 标高差 {abs(a_f[2] - b_f[2]):.1f}mm 与 坡度×长度 "
                    f"{slope * length:.1f}mm 不符 (允许 ±5mm)"
                )
        self.els.append(
            {
                "type": typ,
                "mark": mark,
                "system": system,
                "from_pt": a_f,
                "to_pt": b_f,
                "len": length,
                **kw,
            }
        )
        return mark

    def duct(
        self,
        mark: str,
        system: str,
        size: List[float],
        from_pt: List[float],
        to_pt: List[float],
        insulation: float = 0.0,
    ) -> str:
        return self._run_mep(
            mark,
            "duct",
            system,
            from_pt,
            to_pt,
            size=[float(v) for v in size],
            insulation=float(insulation),
        )

    def pipe(
        self,
        mark: str,
        system: str,
        diameter: float,
        from_pt: List[float],
        to_pt: List[float],
        insulation: float = 0.0,
        slope: float = 0.0,
    ) -> str:
        return self._run_mep(
            mark,
            "pipe",
            system,
            from_pt,
            to_pt,
            diameter=float(diameter),
            insulation=float(insulation),
            slope=float(slope),
        )

    def tray(
        self,
        mark: str,
        system: str,
        size: List[float],
        from_pt: List[float],
        to_pt: List[float],
        insulation: float = 0.0,
    ) -> str:
        return self._run_mep(
            mark,
            "tray",
            system,
            from_pt,
            to_pt,
            size=[float(v) for v in size],
            insulation=float(insulation),
        )

    def beam(
        self,
        mark: str,
        size: List[float],
        from_pt: List[float],
        to_pt: List[float],
    ) -> str:
        return self._run_mep(
            mark,
            "beam",
            "STR",
            from_pt,
            to_pt,
            size=[float(v) for v in size],
        )

    def emit(self) -> bool:
        self._emitted = True
        return True

    def result(self) -> Dict[str, Any]:
        return {
            "meta": self.meta,
            "levels": self.levels,
            "axes": self.axes,
            "elements": self.els,
            "rooms": self.rooms,
        }


def compile_dsl(src: str, require_emit: bool = True) -> Dict[str, Any]:
    """Compile DSL source in a restricted sandbox and return the semantic model."""
    errs = static_check(src)
    if errs:
        raise DslError("; ".join(errs))

    dsl = Dsl()
    env: Dict[str, Any] = {name: getattr(dsl, name) for name in ALLOWED_DSL_FUNCS}
    env.update(_BUILTIN_MAP)
    exec(compile(ast.parse(src), "<dsl>", "exec"), {"__builtins__": {}}, env)

    if require_emit and not dsl._emitted:
        raise DslError("DSL 脚本末尾缺少 emit() 调用")
    return dsl.result()


def canonical_hash(model: Dict[str, Any]) -> str:
    """Compute a deterministic semantic hash independent of Mark labels."""
    els = []
    for e in model.get("elements", []):
        if e.get("type") == "wall":
            ops = sorted(
                (
                    o["type"],
                    round(o["dist"]),
                    round(o["sill"]),
                    round(o["width"]),
                    round(o["height"]),
                )
                for o in e.get("openings", [])
            )
            els.append(
                (
                    "wall",
                    tuple(round(v) for v in e["start"]),
                    tuple(round(v) for v in e["end"]),
                    round(e["thickness"]),
                    e.get("material", ""),
                    ops,
                )
            )
        else:
            els.append((e.get("type"), e.get("level"), e.get("thickness"), e.get("material")))
    rooms = sorted(
        (r.get("name"), len(r.get("bounded_by", [])), r.get("min_area"), r.get("wfr_min"))
        for r in model.get("rooms", [])
    )
    blob = json.dumps({"els": sorted(str(x) for x in els), "rooms": rooms}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
