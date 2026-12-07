"""Unit tests for Blender-free SemanticLayer (DSL compiler, AST sandbox, Shapely validator, Revit plan)."""

import unittest

from src.SemanticLayer import (
    DslError,
    McpAdapter,
    RevitAdapter,
    canonical_hash,
    compile_dsl,
    compile_to_revit_plan,
    static_check,
    validate_model,
)


VALID_ROOM_DSL = """
project("示例住宅", unit="mm", code=["GB 50016-2014(2018)", "GB 50096-2011"])
level("1F", elevation=0, height=3300)
grid_axis("1", x=0)
grid_axis("2", x=3600)
grid_axis("A", y=0)
grid_axis("B", y=5400)

wN = wall("W-01", from_axis=("1", "B"), to_axis=("2", "B"), thickness=200, material="AAC-A5.0")
wS = wall("W-02", from_axis=("1", "A"), to_axis=("2", "A"), thickness=200, material="AAC-A5.0")
wW = wall("W-03", from_axis=("1", "A"), to_axis=("1", "B"), thickness=200, material="AAC-A5.0")
wE = wall("W-04", from_axis=("2", "A"), to_axis=("2", "B"), thickness=200, material="AAC-A5.0")

door("M-01", host=wS, dist=1200, width=900, height=2100, family="M0921")
window("C-01", host=wN, dist=900, sill=900, width=1800, height=1500, family="C1515")
room("主卧", bounded_by=[wN, wS, wW, wE], min_area=9, window_floor_ratio_min=0.14)
emit()
"""


class TestDslCompilerAndSecurity(unittest.TestCase):
    def test_valid_room_compiles_and_passes_validator(self) -> None:
        model = compile_dsl(VALID_ROOM_DSL)
        issues = validate_model(model)
        self.assertEqual(issues, [], f"预期零违规，实际: {issues}")

        plan = compile_to_revit_plan(model, wall_id_map={"W-01": 101, "W-02": 102})
        self.assertEqual(plan["counts"], {"walls": 4, "openings": 2})
        self.assertEqual(len(plan["plan_hash"]), 16)
        by_mark = {op["mark"]: op["wallId"] for op in plan["openings"]}
        self.assertEqual(by_mark, {"C-01": 101, "M-01": 102})

    def test_ast_blocks_import_and_dunder_and_attribute(self) -> None:
        for bad in (
            "import os\nemit()",
            "__import__('os')\nemit()",
            "x = ().__class__\nemit()",
            "open('/etc/passwd')\nemit()",
        ):
            errs = static_check(bad)
            self.assertTrue(len(errs) > 0, f"应拦截危险脚本: {bad}")
            with self.assertRaises(DslError):
                compile_dsl(bad)

    def test_canonical_hash_ignores_mark_renaming(self) -> None:
        m1 = compile_dsl(VALID_ROOM_DSL)
        m2 = compile_dsl(VALID_ROOM_DSL.replace("W-01", "WALL-NORTH").replace("M-01", "DOOR-1"))
        self.assertEqual(canonical_hash(m1), canonical_hash(m2))

    def test_mep_gravity_pipe_slope_check(self) -> None:
        good_mep = """
project("mep", unit="mm")
level("1F", elevation=0, height=4200)
pipe("P-02", "SE", diameter=150, from_pt=[0, 2400, 3400], to_pt=[12000, 2400, 3360], slope=0.0033)
emit()
"""
        model = compile_dsl(good_mep)
        self.assertEqual(model["elements"][0]["system"], "SE")

        bad_zero_slope = """
pipe("P-03", "SE", diameter=150, from_pt=[0, 0, 3400], to_pt=[12000, 0, 3400], slope=0)
emit()
"""
        with self.assertRaises(DslError):
            compile_dsl(bad_zero_slope)


class TestShapelyValidatorAdversarial(unittest.TestCase):
    def test_catches_adversarial_violations(self) -> None:
        bad_dsl = """
project("bad", unit="mm")
level("1F", elevation=0, height=3300)
grid_axis("1", x=0)
grid_axis("2", x=2500)  # 非 300 模数
grid_axis("A", y=0)
grid_axis("B", y=2400)

wN = wall("W-01", ("1", "B"), ("2", "B"), thickness=173, material="AAC-A5.0")  # 非 50 模数
wS = wall("W-02", ("1", "A"), ("2", "A"), thickness=200, material="AAC-A5.0")
wW = wall("W-03", ("1", "A"), ("1", "B"), thickness=200, material="AAC-A5.0")
wE = wall("W-04", ("2", "A"), ("2", "B"), thickness=200, material="AAC-A5.0")

door("M-01", host=wS, dist=500, width=750, height=2100, family="M0721")  # < 900mm
window("C-01", host=wN, dist=600, sill=900, width=600, height=600, family="C0606")
window("C-02", host=wN, dist=900, sill=900, width=600, height=600, family="C0606")  # 重叠
room("小主卧", bounded_by=[wN, wS, wW, wE], min_area=9, window_floor_ratio_min=0.2)
emit()
"""
        model = compile_dsl(bad_dsl)
        issues = validate_model(model)
        items = " | ".join(i["item"] for i in issues)
        self.assertIn("横轴间距", items)
        self.assertIn("墙 W-01 厚度", items)
        self.assertIn("门 M-01 洞宽", items)
        self.assertIn("洞口重叠 C-01/C-02", items)
        self.assertIn("房间 小主卧 面积", items)
        self.assertIn("房间 小主卧 窗地比", items)
        self.assertTrue(all(i["requires_human_decision"] is True for i in issues))

    def test_mcp_adapter_blocks_mesh_producing_bim_walls(self) -> None:
        adapter = McpAdapter({"tool": "tripo", "semantic_level": "mesh"})
        with self.assertRaises(ValueError):
            adapter.ingest({"elements": [{"type": "wall", "mark": "W-1"}]})

        revit_norm = RevitAdapter().ingest(compile_dsl(VALID_ROOM_DSL))
        self.assertEqual(revit_norm.semantic_level, "bim")
        self.assertEqual(revit_norm.unit, "mm")


if __name__ == "__main__":
    unittest.main()
