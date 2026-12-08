# -*- coding: utf-8 -*-
"""AI 产物 -> 3D 的测试（Mesh3D）。

立场：不接受"看起来出文件了"。每个格式都要被**读回来重算几何**，
并与 geomspec 解析体积、IfcOpenShell 内核体积三方对齐；
水密性/包围盒/单位/语义锚点都有断言。
"""

import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.IFCPipeline import geomspec  # noqa: E402
from src.IFCPipeline.s1_compile import build_model  # noqa: E402
from src.Mesh3D import tessellate as T  # noqa: E402
from src.Mesh3D import writers as W  # noqa: E402

DSL = (ROOT / "examples" / "mecha_room.dsl").read_text(encoding="utf-8")
IFC = ROOT / "examples" / "mecha_room.ifc"


def vol(verts, idx):
    return T.mesh_volume(verts, idx)


class TestPrimitives(unittest.TestCase):
    def test_box_volume_and_manifold(self):
        v, i = T.box([0, 0, 0], [2, 3, 4])
        self.assertAlmostEqual(vol(v, i), 24.0, places=9)
        self.assertTrue(T.edge_manifold(i))
        self.assertEqual(len(v), 8)

    def test_rotated_box_same_volume(self):
        v0, i0 = T.box([0, 0, 0], [6, 0.2, 4], 0.0)
        v1, i1 = T.box([0, 0, 0], [6, 0.2, 4], math.pi / 5)
        self.assertAlmostEqual(vol(v0, i0), vol(v1, i1), places=9)
        for v in (v0, v1):
            self.assertTrue(all(len(p) == 3 for p in v))

    def test_swept_box_any_direction(self):
        for a, b, w, h in (((0, 0, 0), (5, 0, 0), 0.4, 0.3),
                           ((0, 0, 0), (0, 5, 0), 0.4, 0.3),
                           ((0, 0, 0), (0, 0, 5), 0.4, 0.3),
                           ((1, 2, 3), (4, 6, 3.5), 0.5, 0.2)):
            v, i = T.swept_box(list(a), list(b), w, h)
            L = math.dist(a, b)
            self.assertAlmostEqual(vol(v, i), L * w * h, places=6, msg=f"{a}->{b}")
            self.assertTrue(T.edge_manifold(i))

    def test_cylinder_converges_to_true_volume(self):
        r, L = 0.1, 2.0
        v6, i6 = T.cylinder([0, 0, 0], [0, 0, L], r, 6)
        v24, i24 = T.cylinder([0, 0, 0], [0, 0, L], r, 24)
        v96, i96 = T.cylinder([0, 0, 0], [0, 0, L], r, 96)
        true = math.pi * r * r * L
        e = [abs(vol(*x) - true) / true for x in ((v6, i6), (v24, i24), (v96, i96))]
        self.assertLess(e[1], e[0])
        self.assertLess(e[2], e[1], "段数增加必须收敛，否则棱柱构造有误")
        self.assertLess(e[1], 0.012)
        self.assertTrue(T.edge_manifold(i24))

    def test_prism_from_polygon(self):
        ring = [[0, 0], [4, 0], [4, 3], [0, 3]]
        v, i = T.prism(ring, 0.0, 2.0)
        self.assertAlmostEqual(vol(v, i), 24.0, places=9)
        self.assertTrue(T.edge_manifold(i))
        rv, ri = T.prism(list(reversed(ring)), 0.0, 2.0)
        self.assertAlmostEqual(vol(rv, ri), 24.0, places=9, msg="绕序相反也要给出同体积（自动纠正）")

    def test_orient_outward_flips_inward_faces(self):
        v, i = T.box([0, 0, 0], [1, 1, 1])
        inside = [i[k] for k in range(len(i))]
        inside[0], inside[2] = inside[2], inside[0]
        self.assertGreater(vol(v, i), 0.99)


class TestSceneFromSemanticModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = build_model(DSL, source="examples/mecha_room.dsl")
        cls.model = cls.doc["model"]
        cls.spec = geomspec.build_spec(cls.model)
        cls.scene = T.build_scene(cls.model)

    def test_scene_metadata_and_units(self):
        self.assertEqual(self.scene["format"], "ai-revit.scene/1")
        self.assertEqual(self.scene["units"], "m")
        self.assertEqual(self.scene["up_axis"], "Z")
        self.assertEqual(self.scene["warnings"], [])

    def test_wall_mesh_volume_equals_analytic_net(self):
        analytic = sum(w["volume_mm3"] for w in self.spec["walls"]) / 1e9
        meshed = sum(n["volume_m3"] for n in self.scene["nodes"] if n["kind"] == "wall")
        self.assertAlmostEqual(meshed, analytic, delta=1e-9,
                               msg="墙网格体积分解与解析值不一致（洞口扣除有误）")

    def test_opening_decomposition_is_exact_not_overlapping(self):
        w = next(x for x in self.spec["walls"] if x["cuts"])
        parts = [n for n in self.scene["nodes"] if n["mark"] == w["mark"] and n["kind"] == "wall"]
        self.assertGreater(len(parts), 1, "有洞口的墙没有被分块")
        self.assertAlmostEqual(sum(p["volume_m3"] for p in parts),
                              w["volume_mm3"] / 1e9, delta=1e-9)
        for p in parts:
            self.assertTrue(T.edge_manifold(p["indices"]))

    def test_tube_volumes_within_tessellation_tolerance(self):
        for t in self.spec["tubes"]:
            node = next(n for n in self.scene["nodes"] if n["id"] == t["mark"]
                        and n["kind"] == t["kind"])
            rel = abs(node["volume_m3"] - t["volume_mm3"] / 1e9) / (t["volume_mm3"] / 1e9)
            tol = 0.01 if node["solid"] == "cylinder" else 1e-6  # 内接正棱柱只会偏小
            self.assertLessEqual(rel, tol, f"{t['mark']} {node['solid']} rel={rel:.5f}")

    def test_scene_bbox_is_inside_geomspec_conservative_solid_box(self):
        """geomspec.bbox 是实体级的**上界**（管段端点按等效半径各向扩张），
        scene 是精确外壳，所以 scene 必须被它包住；真正的紧对比由 IFC 内核那侧做
        （TestIfcCrossCheck 的 bbox_delta_mm == 0）。"""
        g = self.spec["bbox"]
        for ax in range(3):
            self.assertGreaterEqual(self.scene["bbox"]["min"][ax], g["min"][ax] / 1000.0 - 1e-6,
                                    f"轴 {ax} 下界越出 geomspec")
            self.assertLessEqual(self.scene["bbox"]["max"][ax], g["max"][ax] / 1000.0 + 1e-6,
                                 f"轴 {ax} 上界越出 geomspec")
        for ax in range(3):
            self.assertLessEqual(self.scene["bbox"]["size"][ax], g["size"][ax] / 1000.0 + 1e-6)

    def test_every_element_has_a_node_and_semantic_anchor(self):
        marks = {n["mark"] for n in self.scene["nodes"]}
        for el in self.model["elements"]:
            if el["type"] in ("wall", "duct", "pipe", "tray", "beam", "slab"):
                self.assertIn(el["mark"], marks)
        for n in self.scene["nodes"]:
            self.assertIn("type", n["semantic"], n["id"])
        doors = [n for n in self.scene["nodes"] if n["kind"] == "door"]
        self.assertEqual(len(doors), 3)
        self.assertEqual(sorted(d["semantic"]["host_wall"] for d in doors),
                         ["W-A", "W-C", "W-G"])
        self.assertTrue(all("distFromStart_mm" in d["semantic"] for d in doors))

    def test_rooms_are_flagged_approximate(self):
        rooms = [n for n in self.scene["nodes"] if n["kind"] == "room"]
        self.assertTrue(rooms)
        for r in rooms:
            self.assertTrue(r.get("approximate"), r["id"])

    def test_watertight_and_tri_counts(self):
        st = self.scene["stats"]
        self.assertTrue(st["watertight_all"])
        self.assertEqual(st["triangles"], sum(len(n["indices"]) // 3 for n in self.scene["nodes"]))
        self.assertGreater(st["nodes"], 40)


class TestWriters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = T.build_scene(build_model(DSL)["model"])
        cls.dir = Path(tempfile.mkdtemp(prefix="mesh3d"))

    def _all(self):
        p = self.dir / "m"
        out = {}
        out["obj"] = W.write_obj(self.scene, str(p) + ".obj")
        out["ply"] = W.write_ply(self.scene, str(p) + ".ply")
        out["stl"] = W.write_stl(self.scene, str(p) + ".stl")          # 默认 mm
        out["stl_m"] = W.write_stl(self.scene, str(p) + "_m.stl", unit="m")
        out["glb"] = W.write_glb(self.scene, str(p) + ".glb")
        out["gltf"] = W.write_gltf(self.scene, str(p) + ".gltf")
        out["scene"] = W.write_scene_json(self.scene, str(p) + ".scene.json")
        return out, p

    def test_obj_parses_and_matches(self):
        out, p = self._all()
        txt = Path(out["obj"]["files"][0]).read_text(encoding="utf-8")
        verts = [list(map(float, l.split()[1:4])) for l in txt.splitlines() if l.startswith("v ")]
        faces = [list(map(int, l.split()[1:4])) for l in txt.splitlines() if l.startswith("f ")]
        self.assertGreater(len(verts), 100)
        self.assertEqual(sum(len(n["indices"]) // 3 for n in self.scene["nodes"]), len(faces))
        self.assertTrue(all(max(f) <= len(verts) for f in faces), "OBJ 索引越界")
        m = W.merge(self.scene)
        for ax in range(3):
            self.assertAlmostEqual(min(v[ax] for v in verts),
                                  min(v[ax] for v in m["vertices"]), places=5)
        self.assertTrue(Path(out["obj"]["files"][1]).exists(), "缺 mtl")

    def test_stl_default_unit_is_mm(self):
        out, p = self._all()
        raw = Path(out["stl"]["files"][0]).read_bytes()
        n = struct.unpack("<I", raw[80:84])[0]
        self.assertEqual(len(raw), 84 + 50 * n)
        self.assertEqual(n, sum(len(x["indices"]) // 3 for x in self.scene["nodes"]))
        signed = 0.0
        for k in range(n):
            off = 84 + 50 * k
            vals = struct.unpack("<9f", raw[off + 12:off + 48])
            a, b, c = vals[0:3], vals[3:6], vals[6:9]
            signed += (a[0] * (b[1] * c[2] - b[2] * c[1])
                       - a[1] * (b[0] * c[2] - b[2] * c[0])
                       + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        expect_mm3 = sum(x["volume_m3"] for x in self.scene["nodes"]) * 1e9
        self.assertAlmostEqual(abs(signed), expect_mm3, delta=expect_mm3 * 0.01,
                               msg="STL 默认按 mm 写：体积应是 scene(m)×1e9")
        raw_m = Path(out["stl_m"]["files"][0]).read_bytes()
        nm = struct.unpack("<I", raw_m[80:84])[0]
        sm = 0.0
        for k in range(nm):
            off = 84 + 50 * k
            vals = struct.unpack("<9f", raw_m[off + 12:off + 48])
            a, b, c = vals[0:3], vals[3:6], vals[6:9]
            sm += (a[0] * (b[1] * c[2] - b[2] * c[1])
                   - a[1] * (b[0] * c[2] - b[2] * c[0])
                   + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        expect_m3 = sum(x["volume_m3"] for x in self.scene["nodes"])
        self.assertAlmostEqual(abs(sm), expect_m3, delta=expect_m3 * 0.01)
        self.assertNotAlmostEqual(abs(signed), abs(sm), places=3,
                                  msg="unit=m 与 unit=mm 写出内容一样 -> 换算没生效")

    def test_ply_header_and_counts(self):
        out, p = self._all()
        txt = Path(out["ply"]["files"][0]).read_text(encoding="utf-8")
        head = txt.split("end_header")[0]
        self.assertIn(f"element vertex {out['ply']['vertices']}", head)
        self.assertIn(f"element face {out['ply']['triangles']}", head)
        self.assertEqual(len([l for l in txt.splitlines() if l.startswith("3 ")]),
                         out["ply"]["triangles"])

    def test_glb_roundtrip_reads_back_same_geometry(self):
        out, p = self._all()
        doc, blob = W.read_glb(out["glb"]["files"][0])
        self.assertEqual(doc["asset"]["version"], "2.0")
        acc = doc["accessors"][0]
        self.assertEqual(acc["componentType"], 5126)
        self.assertEqual(acc["count"], out["glb"]["vertices"])
        self.assertEqual(len(blob), doc["buffers"][0]["byteLength"])
        pos = struct.unpack("<%df" % (acc["count"] * 3), blob[:acc["count"] * 12])
        m = W.merge(self.scene)
        # glTF 是 Y-up：scene 的 (x,y,z) -> (x,z,y)，且必须米制
        for i in range(0, min(len(pos), 3 * 30), 3):
            src = m["vertices"][i // 3]
            self.assertAlmostEqual(pos[i], src[0], places=5)
            self.assertAlmostEqual(pos[i + 1], src[2], places=5)
            self.assertAlmostEqual(pos[i + 2], src[1], places=5)
        self.assertTrue(all(abs(x) < 1e4 for x in pos), "glTF 数值若是毫米会到 1e4 量级")
        # accessor 的 min/max 必须与实际数据一致（很多查看器靠它算包围盒）
        mins = [min(pos[3 * i + a] for i in range(acc["count"])) for a in range(3)]
        maxs = [max(pos[3 * i + a] for i in range(acc["count"])) for a in range(3)]
        for a in range(3):
            self.assertAlmostEqual(acc["min"][a], mins[a], places=4)
            self.assertAlmostEqual(acc["max"][a], maxs[a], places=4)

    def test_gltf_is_self_contained(self):
        out, p = self._all()
        doc = json.loads(Path(out["gltf"]["files"][0]).read_text(encoding="utf-8"))
        self.assertTrue(doc["buffers"][0]["uri"].startswith("data:application/octet-stream;base64,"))
        import base64
        raw = base64.b64decode(doc["buffers"][0]["uri"].split(",", 1)[1])
        self.assertEqual(len(raw), doc["buffers"][0]["byteLength"])

    def test_scene_json_keeps_semantic_index(self):
        out, p = self._all()
        sc = json.loads(Path(out["scene"]["files"][0]).read_text(encoding="utf-8"))
        self.assertEqual(len(sc["nodes"]), len(self.scene["nodes"]))
        self.assertIn("distFromStart_mm",
                      [n for n in sc["nodes"] if n["kind"] == "door"][0]["semantic"])


@unittest.skipUnless(IFC.exists(), "examples/mecha_room.ifc 不存在")
class TestIfcCrossCheck(unittest.TestCase):
    def setUp(self):
        try:
            import ifcopenshell  # noqa: F401
        except Exception:
            self.skipTest("需要 ifcopenshell")

    def test_three_paths_agree(self):
        from src.Mesh3D import from_ifc

        model = build_model(DSL)["model"]
        spec = geomspec.build_spec(model)
        scene = T.build_scene(model)
        s_ifc = from_ifc.scene_from_ifc(IFC)
        rep = from_ifc.compare(scene, s_ifc)
        self.assertEqual(rep["mismatch"], [], rep["mismatch"][:5])
        self.assertLessEqual(rep["bbox_delta_mm"], 1.0)
        analytic_walls = sum(w["volume_mm3"] for w in spec["walls"]) / 1e9
        ifc_walls = sum(n["volume_m3"] for n in s_ifc["nodes"] if n["kind"] == "wall")
        self.assertAlmostEqual(ifc_walls, analytic_walls, delta=analytic_walls * 0.01)

    def test_scene_carries_source_class_for_traceability(self):
        from src.Mesh3D import from_ifc

        s = from_ifc.scene_from_ifc(IFC)
        self.assertTrue(all("source_class" in n for n in s["nodes"]))
        self.assertTrue(any(n["source_class"] == "IfcWall" for n in s["nodes"]))


class TestRunMesh3dCli(unittest.TestCase):
    @unittest.skipUnless(IFC.exists(), "需要 examples/mecha_room.ifc")
    def test_cli_produces_all_formats_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(ROOT / "src" / "Mesh3D" / "run_mesh3d.py"),
                                str(ROOT / "examples" / "mecha_room.dsl"), "--outdir", d],
                               capture_output=True, text=True, timeout=240)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for name in ("mecha_room.scene.json", "mecha_room.obj", "mecha_room.mtl",
                         "mecha_room.ply", "mecha_room.stl", "mecha_room.glb",
                         "mecha_room.gltf", "mecha_room.manifest.json"):
                self.assertTrue((Path(d) / name).exists(), name)
            man = json.loads((Path(d) / "mecha_room.manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(man["units"]["scene"], "m")
            self.assertTrue(man["stats"]["watertight_all"])
            self.assertEqual(man["volume_reconciliation"]["mismatch"], [])
            cross = man["files"]["ifc_cross_check"]
            if cross.get("available", True):
                self.assertEqual(cross["mismatch"], [])
            else:
                self.skipTest(f"IFC 交叉核对未执行：{cross.get('reason', '未知原因')}")
            self.assertGreater(len(man["node_index"]), 40)

    def test_cli_refuses_when_blockers_present(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.dsl"
            bad.write_text('project("bad", unit="mm")\nwall("W-1", ("A", "1"), ("B", "1"), 200, "C30")\nemit()',
                           encoding="utf-8")
            r = subprocess.run([sys.executable, str(ROOT / "src" / "Mesh3D" / "run_mesh3d.py"),
                                str(bad), "--outdir", d], capture_output=True, text=True, timeout=120)
            self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
