# -*- coding: utf-8 -*-
"""阶段二 §3.2 全链路测试：DSL -> model.json -> IFC4 -> shapes.json -> 碰撞分类。

需要 ifcopenshell（可选依赖，本机 0.9.x 可用）。缺失时 IFC 相关用例 skip，
纯解析部分（s1/s2/s3）仍然执行。

测试的立场是"两条独立路径必须给出同一个数"：
  1) 解析几何（geomspec / s2_shapes）；
  2) 写入磁盘后用 IfcOpenShell 内核重开的真实体积与包围盒。
两者不一致就说明 IFC 写坏了（历史上 Here 出现过 IfcBlock 用中心定位导致墙体偏移半格、
墙体积多算 12% 的真实缺陷，本测试就是为它写的）。
"""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.Contract.planhash import plan_hash  # noqa: E402
from src.IFCPipeline import geomspec  # noqa: E402
from src.IFCPipeline.s1_compile import build_model  # noqa: E402
from src.IFCPipeline.s2_shapes import check_against_ifc, shapes_document  # noqa: E402
from src.ClashLab.s3_clash import classify, load_shapes  # noqa: E402

try:
    import ifcopenshell  # noqa: F401
    import ifcopenshell.guid  # noqa: F401

    HAS_IFC = True
except Exception:  # pragma: no cover
    HAS_IFC = False

DSL = (ROOT / "examples" / "mecha_room.dsl").read_text(encoding="utf-8")


class TestS1Compile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = build_model(DSL, source="examples/mecha_room.dsl")
        cls.model = cls.doc["model"]

    def test_scenario_is_clean_but_not_suspiciously_clean(self):
        c = self.doc["counts"]
        self.assertEqual(c["blockers"], 0, f"示例不得带 blocker: {self.doc['issues']}")
        self.assertEqual(c["walls"], 8)
        self.assertEqual(c["openings"], 8)
        self.assertEqual(c["ducts"] + c["pipes"] + c["trays"] + c["beams"], 6)
        self.assertEqual(c["rooms"], 2)
        self.assertGreaterEqual(c["majors"], 1, "示例应至少暴露一条需人工决策的规范问题")
        for issue in self.doc["issues"]:
            self.assertTrue(issue["requires_human_decision"])

    def test_units_are_declared_mm_everywhere(self):
        self.assertEqual(self.model["meta"]["unit"], "mm")
        spec = geomspec.build_spec(self.model)
        self.assertEqual(spec["units"], "mm")
        self.assertIn("kind", spec["bbox"])  # solid / axis：单位混用一眼可见
        self.assertGreaterEqual(spec["bbox"]["size"][0], 15000.0)   # 轴网 15 m
        self.assertLess(spec["bbox"]["size"][0], 16000.0)          # 而不是 15000 mm 被当成 m
        self.assertGreaterEqual(spec["bbox"]["size"][1], 9000.0)
        self.assertLess(spec["bbox"]["size"][1], 10000.0)
        self.assertGreater(spec["bbox"]["size"][2], 8000.0, "两层楼高的实体包盒必须覆盖 2F 墙顶")

    def test_dsl_rejects_bad_units_and_escapes(self):
        from src.SemanticLayer import DslError

        with self.assertRaises(DslError):
            build_model('project("x", unit="in")\nemit()')
        with self.assertRaises(DslError):
            build_model('import os\nemit()')


class TestGeomspec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = build_model(DSL)["model"]
        cls.spec = geomspec.build_spec(cls.model)

    def test_wall_volumes_are_gross_minus_void(self):
        for w in self.spec["walls"]:
            self.assertAlmostEqual(w["gross_volume_mm3"],
                                   w["length_mm"] * w["thickness_mm"] * w["height_mm"], delta=1.0)
            self.assertAlmostEqual(w["volume_mm3"],
                                   w["gross_volume_mm3"] - w["void_volume_mm3"], delta=1.0)
            for cut in w["cuts"]:
                self.assertAlmostEqual(cut["volume_mm3"],
                                       cut["width_mm"] * cut["height_mm"] * w["thickness_mm"], delta=1.0)
                # 洞口中心必须落在墙体内（沿轴方向）
                proj = (cut["center"][0] - w["start"][0]) * w["axis"][0] + \
                       (cut["center"][1] - w["start"][1]) * w["axis"][1]
                self.assertGreaterEqual(proj, cut["width_mm"] / 2.0 - 1e-6)
                self.assertLessEqual(proj, w["length_mm"] - cut["width_mm"] / 2.0 + 1e-6)

    def test_axis_direction_is_normalized_and_orthogonal(self):
        for w in self.spec["walls"]:
            self.assertAlmostEqual(math.dist(w["axis"], [0.0, 0.0, 0.0]), 1.0, places=12)
            self.assertAlmostEqual(sum(a * b for a, b in zip(w["axis"], w["normal"])), 0.0, places=12)

    def test_tube_radius_is_conservative(self):
        for t in self.spec["tubes"]:
            sec = t["section"]
            if sec["shape"] == "circle":
                self.assertAlmostEqual(t["radius_mm"], sec["diameter_mm"] / 2.0, places=9)
            else:
                self.assertGreaterEqual(t["radius_mm"], sec["width_mm"] / 2.0 - 1e-9)
                self.assertGreaterEqual(t["radius_mm"], sec["height_mm"] / 2.0 - 1e-9)
                self.assertGreaterEqual(t["volume_mm3"], 0.0)

    def test_levels_drive_element_elevations(self):
        two_f = [w for w in self.spec["walls"] if w["level"] == "2F"]
        self.assertEqual(len(two_f), 1)
        self.assertEqual(two_f[0]["elevation_mm"], 4000.0)
        self.assertAlmostEqual(two_f[0]["center"][2], 4000.0 + two_f[0]["height_mm"] / 2.0)

    def test_room_ring_reconstruction(self):
        for r in self.spec["rooms"]:
            self.assertTrue(r["closed"], f"房间 {r['mark']} 的墙段没有闭环")
            self.assertGreater(r["footprint_area_mm2"], 1e6)


@unittest.skipUnless(HAS_IFC, "需要 ifcopenshell")
class TestIfcRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import ifcopenshell.geom as geom
        import numpy

        cls.model = build_model(DSL)["model"]
        cls.tmp = tempfile.mkdtemp(prefix="ifctest")
        cls.ifc_path = Path(cls.tmp) / "mecha_room.ifc"
        from src.IFCPipeline import to_ifc

        f, cls.builder = to_ifc.convert(cls.model)
        f.write(str(cls.ifc_path))
        cls.f = ifcopenshell.open(str(cls.ifc_path))
        cls.st = geom.settings()
        cls.st.set("use-world-coords", True)
        cls.geom = geom
        cls.np = numpy

    @classmethod
    def tearDownClass(cls):
        try:
            cls.ifc_path.unlink()
        except Exception:
            pass

    def measure(self, e):
        g = self.geom.create_shape(self.st, e).geometry
        v = self.np.array(g.verts).reshape(-1, 3)
        fa = self.np.array(g.faces).reshape(-1, 3)
        self.assertGreaterEqual(len(v), 8, f"{e.Name} 的三角化顶点过少")
        vol = float(self.np.sum(self.np.einsum(
            "ij,ij->i", v[fa[:, 0]], self.np.cross(v[fa[:, 1]], v[fa[:, 2]]))) / 6.0)
        return abs(vol) * 1e9, (v.max(0) - v.min(0)) * 1000.0

    def test_01_file_reopens_with_expected_classes(self):
        self.assertEqual(self.f.schema, "IFC4")
        expect = {"IfcProject": 1, "IfcSite": 1, "IfcBuilding": 1, "IfcBuildingStorey": 2,
                  "IfcWall": 8, "IfcDoor": 3, "IfcWindow": 5, "IfcDuctSegment": 2,
                  "IfcPipeSegment": 2, "IfcCableCarrierSegment": 1, "IfcBeam": 1,
                  "IfcSlab": 1, "IfcSpace": 2}
        for cls, n in expect.items():
            self.assertEqual(len(self.f.by_type(cls)), n, cls)

    def test_02_project_units_are_metre_not_millimetre(self):
        units = {u.Name for u in self.f.by_type("IfcSiUnit")} \
            if self.f.by_type("IfcSiUnit") else {u.Name for u in self.f.by_type("IfcSIUnit")}
        self.assertIn("METRE", units)
        self.assertNotIn("MILLIMETRE", units)
        wall = [w for w in self.f.by_type("IfcWall") if w.Name == "W-A"][0]
        _vol, size = self.measure(wall)
        # W-A 实际长 3.000 m。若 IFC 里写成毫米数值，这里会量到 3,000,000 mm。
        self.assertAlmostEqual(size[0], 3000.0, delta=2.0,
                               msg=f"墙长应为 3000mm，量得 {size[0]}mm（单位/换算错）")

    def test_03_every_product_volumes_match_geomspec(self):
        spec = geomspec.build_spec(self.model)
        want = {w["mark"]: w["volume_mm3"] for w in spec["walls"]}
        want.update({t["mark"]: t["volume_mm3"] for t in spec["tubes"]})
        want.update({s["mark"]: s["volume_mm3"] for s in spec["slabs"]})
        checked = 0
        for prod in list(self.f.by_type("IfcWall")) + list(self.f.by_type("IfcSlab")) \
                + list(self.f.by_type("IfcDuctSegment")) + list(self.f.by_type("IfcPipeSegment")) \
                + list(self.f.by_type("IfcCableCarrierSegment")) + list(self.f.by_type("IfcBeam")):
            self.assertIn(prod.Name, want, prod.Name)
            vol, _ = self.measure(prod)
            rel = abs(vol - want[prod.Name]) / max(want[prod.Name], 1.0)
            self.assertLessEqual(rel, 0.02, f"{prod.Name} 体积偏差 {rel:.3%}")
            checked += 1
        self.assertGreaterEqual(checked, 15)  # 8 墙 + 6 管 + 1 板

    def test_04_wall_boolean_cuts_removed_material(self):
        spec = {w["mark"]: w for w in geomspec.build_spec(self.model)["walls"]}
        for mark, w in spec.items():
            if not w["cuts"]:
                continue
            prod = [x for x in self.f.by_type("IfcWall") if x.Name == mark][0]
            vol, _ = self.measure(prod)
            self.assertLess(vol, w["gross_volume_mm3"] * 0.98,
                            f"{mark} 的洞口没有被布尔减掉（净体积==毛体积）")
            self.assertAlmostEqual(vol, w["volume_mm3"], delta=w["volume_mm3"] * 0.02 + 1.0)

    def test_05_storey_elevation_not_double_counted(self):
        w2f = [x for x in self.f.by_type("IfcWall") if x.Name == "W-H"][0]
        _vol, size = self.measure(w2f)
        g = self.geom.create_shape(self.st, w2f).geometry
        v = self.np.array(g.verts).reshape(-1, 3) * 1000.0
        self.assertGreater(v[:, 2].min(), 3000.0, "2F 墙体的 z 必须高于 1F")
        self.assertLess(v[:, 2].max(), 9000.0, "2F 墙体 z 若接近 8000+4000 说明标高被叠加了两次")

    def test_06_psets_carry_provenance_and_human_gate(self):
        tube = [x for x in self.f.by_type("IfcDuctSegment") if x.Name == "D-101"][0]
        props = {}
        for rel in tube.IsDefinedBy:
            d = rel.RelatingPropertyDefinition
            for p in getattr(d, "HasProperties", []) or []:
                val = p.NominalValue
                props[p.Name] = val.wrapped_value if hasattr(val, "wrapped_value") and val is not None else val
        self.assertEqual(props["system"], "SF")
        self.assertIs(bool(props["requires_human_decision"]), True)
        self.assertIn("volume_mm3", props)

    def test_07_shapes_json_matches_the_same_ifc(self):
        shapes = shapes_document(self.model)
        chk = check_against_ifc(shapes, str(self.ifc_path))
        self.assertTrue(chk["available"])
        self.assertEqual(chk["mismatch"], [], f"交叉核对不通过: {chk['mismatch']}")
        self.assertGreaterEqual(chk["checked"], 25)

    def test_08_clash_over_real_tubes(self):
        shapes = shapes_document(self.model)
        self.assertGreaterEqual(len(shapes["clash"]["pipes"]), 4)
        res = classify(shapes["clash"])
        kinds = {r["kind"] for r in res}
        self.assertIn("hard", kinds, "示例应包含真实硬碰撞")
        for r in res:
            self.assertTrue(r["requires_human_decision"])
            if not r["needs_escalation"]:
                self.assertNotEqual(r["keep"], r["yield"])
                self.assertIn(r["keep"], (r["pair"].split("/")[0], r["pair"].split("/")[1]))
        # 同优先级（SF/EF=3）的交叉硬碰撞必须升级人工，而不是自动给出让位方
        esc = [r for r in res if r["needs_escalation"]]
        self.assertTrue(esc)
        for r in esc:
            self.assertIsNone(r["keep"])
            self.assertIsNone(r["yield"])

    def test_09_opening_plan_hash_matches_bridge_contract(self):
        plan = build_model(DSL)["revit_plan"]
        self.assertEqual(len(plan["openings"]), 8)
        h = plan_hash(plan["openings"])
        self.assertRegex(h, r"^[0-9a-f]{16}$")
        # 换一个 mark 就必须变（否则两阶段护栏可被无关字段绕过）
        other = [dict(x) for x in plan["openings"]]
        other[0]["mark"] = other[0]["mark"] + "-X"
        self.assertNotEqual(h, plan_hash(other))


if __name__ == "__main__":
    unittest.main(verbosity=2)
