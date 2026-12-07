"""Semantic Layer for AI-driven CAD/BIM parametric modeling (Blender-free)."""

from .dsl_compiler import (
    ALLOWED_DSL_FUNCS,
    SAFE_BUILTINS,
    SYSTEMS,
    Dsl,
    DslError,
    canonical_hash,
    compile_dsl,
    static_check,
)
from .validator import AXIS_MOD, DOOR_MIN, EGRESS_MAX, MATERIALS, validate_model
from .adapters import (
    NormalizedModel,
    ProtocolAdapter,
    RevitAdapter,
    McpAdapter,
    compile_to_revit_plan,
)

__all__ = [
    "ALLOWED_DSL_FUNCS",
    "SAFE_BUILTINS",
    "SYSTEMS",
    "Dsl",
    "DslError",
    "canonical_hash",
    "compile_dsl",
    "static_check",
    "AXIS_MOD",
    "DOOR_MIN",
    "EGRESS_MAX",
    "MATERIALS",
    "validate_model",
    "NormalizedModel",
    "ProtocolAdapter",
    "RevitAdapter",
    "McpAdapter",
    "compile_to_revit_plan",
]
