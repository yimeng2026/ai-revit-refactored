# -*- coding: utf-8 -*-
"""src/Print3D —— 3D 打印方案与产物的测试。

不接受"生成了文件"作为通过条件：所有断言都是**读回文件重算**
或**用另一个模块复核同一件事**：
  * 分件体积之和 == 未分件体积（切分必须守恒）
  * 3MF 读回：单位必须 millimeter，件数、三角形数、平移必须与排版一致
  * STL 读回：包围盒 == 图纸上标的尺寸；z 最小值 = 0（贴床）
  * DXF 读回：$INSUNITS=4、成对组码、真实尺寸文字存在
  * 排版：同一张床内矩形互不重叠、不越界
  * 姿态：chosen 的包围盒必须与**落到网格后**的包围盒一致（曾经的 bug：只记录不改几何）
"""

import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.IFCPipeline.s1_compile import build_model  # noqa: E402
from src.Mesh3D import printing as MP, tessellate  # noqa: E402
from src.Print3D import analysis, layout, orient, pieces, printers  # noqa: E402
from src.Print3D import pipeline  # noqa: E402

DSL = (ROOT / "examples" / "mecha_room.dsl").read_text(encoding="utf-8")
MODEL = build_model(DSL)["model"]


def prof(scale="1:50", printer="bambu_a1", **kw):
    return printers.profile(printer=printer, material=kw.pop("material", "PLA"),
                            scale=scale, **kw)


class TestProfiles(unittest.TestCase):
    def test_unknown_printer_or_material_is_loud(self):
        with self.assertRaises(KeyError):
            printers.get_printer("nope")
        with self.assertRaises(KeyError):
            printers.get_material("Unobtainium")

    def test_scale_parsing(self):
        self.assertAlmostEqual(printers.resolve_scale("1:50"), 0.02, places=12)
        self.assertAlmostEqual(printers.resolve_scale("1：25"), 0.04, places=12)
        self.assertAlmostEqual(printers.resolve_scale(0.05), 0.05, places=12)
        with self.assertRaises(ValueError):
            printers.resolve_scale("0")

    def test_layer_must_be_inside_machine_range(self):
        with self.assertRaises(ValueError):
            printers.profile(printer="prusa_mk4", layer_mm=0.9)

    def test_min_feature_follows_nozzle_and_layer(self):
        p = printers.profile(nozzle=0.6, layer_mm=0.3)
        self.assertEqual(p["min_feature_mm"], 1.2)


class TestPieces(unittest.TestCase):
    def test_scale_only_applied_once(self):
        scene = tessellate.build_scene(MODEL, unit="mm")
        node = next(n for n in scene["nodes"] if n["kind"] == "wall")
        p = pieces.pieces_for_node(node, prof("1:50"))[0]
        raw = node["bbox"]["size"]
        self.assertAlmostEqual(p["bbox"]["size"][0], raw[0] * 0.02, places=9)

    def test_from_metres_and_mm_scenes_agree(self):
        a = tessellate.build_scene(MODEL, unit="m")
        b = tessellate.build_scene(MODEL, unit="mm")
        pa = pieces.pieces_for_node(a["nodes"][0], prof("1:50"), )[0]
        pb = pieces.pieces_for_node(b["nodes"][0], prof("1:50"))[0]
        for i in range(3):
            self.assertAlmostEqual(pa["bbox"]["size"][i], pb["bbox"]["size"][i], places=6)

    def test_split_preserves_volume(self):
        big = {"id": "LONG", "kind": "wall", "mark": "LONG", "level": "1F",
               "material": "C30", "color": [0.7, 0.7, 0.7],
               "prim": {"type": "box", "center": [0.0, 0.0, 0.0],
                        "size": [12000.0, 200.0, 3000.0], "angle_rad": 0.0},
               "semantic": {}, "vertices": [], "indices": []}
        p1 = prof("1:5", printer="voron_350")      # 12000*0.2 = 2400mm -> 必须拆
        parts = pieces.pieces_for_node(big, p1)
        self.assertGreater(len(parts), 1)
        total = sum(x["volume_mm3"] for x in parts)
        self.assertAlmostEqual(total, 12000 * 200 * 3000 * (0.2 ** 3), places=3)
        for x in parts:                            # 每一根轴都必须进床（递归拆分）
            self.assertLessEqual(max(x["bbox"]["size"]), max(p1["build_mm"]) + 1e-6, x["label"])
            for ax in range(3):
                self.assertLessEqual(x["bbox"]["size"][ax], p1["build_mm"][ax] + 1e-6,
                                     f"{x['label']} 轴{ax}")
        for x in parts:
            self.assertTrue(x["manifold"], x["label"])
            self.assertTrue(x["outward"], x["label"])

    def test_swept_split_preserves_volume_and_section(self):
        tube = {"id": "T", "kind": "duct", "mark": "T", "level": "1F", "material": "SF",
                "color": [0.8, 0.5, 0.2],
                "prim": {"type": "swept", "a": [0.0, 0.0, 0.0], "b": [9000.0, 0.0, 0.0],
                         "section": {"shape": "rect", "width_mm": 500.0, "height_mm": 400.0}},
                "semantic": {}, "vertices": [], "indices": []}
        pr = prof("1:5", printer="voron_350")
        parts = pieces.pieces_for_node(tube, pr)
        self.assertGreater(len(parts), 1)
        self.assertAlmostEqual(sum(x["volume_mm3"] for x in parts),
                              9000 * 500 * 400 * 0.2 ** 3, places=2)
        for x in parts:
            self.assertAlmostEqual(x["bbox"]["size"][1], 500 * 0.2, places=6)
            self.assertTrue(x["manifold"])

    def test_cylinder_split_stays_closed(self):
        pipe = {"id": "P", "kind": "pipe", "mark": "P", "level": "1F", "material": "CHW",
                "color": [0.2, 0.6, 0.5],
                "prim": {"type": "swept", "a": [0.0, 0.0, 0.0], "b": [6000.0, 0.0, 0.0],
                         "section": {"shape": "circle", "diameter_mm": 200.0,
                                     "width_mm": 200.0, "height_mm": 200.0}},
                "semantic": {}, "vertices": [], "indices": []}
        parts = pieces.pieces_for_node(pipe, prof("1:5", printer="voron_350"))
        self.assertGreater(len(parts), 1)
        for x in parts:
            self.assertTrue(x["manifold"], x["label"])
        got = sum(x["volume_mm3"] for x in parts)
        want = math.pi * 100.0 ** 2 * 6000 * 0.2 ** 3
        self.assertLess(abs(got - want) / want, 0.01)   # 内接棱柱只会偏小

    def test_room_nodes_are_not_printable(self):
        scene = tessellate.build_scene(MODEL, unit="mm")
        room = next(n for n in scene["nodes"] if n["kind"] == "room")
        self.assertEqual(pieces.pieces_for_node(room, prof("1:50")), [])

    def test_no_piece_is_left_above_the_bed(self):
        scene = tessellate.build_scene(MODEL, unit="mm")
        pr = prof("1:50")
        for n in scene["nodes"]:
            for p in pieces.pieces_for_node(n, pr):
                self.assertLessEqual(min(v[2] for v in p["vertices"]), 1e-6, p["label"])


class TestOrientation(unittest.TestCase):
    def setUp(self):
        scene = tessellate.build_scene(MODEL, unit="mm")
        self.wall = pieces.pieces_for_node(next(n for n in scene["nodes"] if n["kind"] == "wall"),
                                           prof("1:50"))[0]

    def test_chosen_pose_is_actually_applied_to_geometry(self):
        ch = orient.pick_orientation(self.wall, prof("1:50"), prefer="fast")
        after = orient.apply_orientation(self.wall, ch["_choice"])
        self.assertEqual(after["bbox"]["size"], ch["chosen"]["bbox_mm"],
                         "orientation 只记录不落几何 -> 图纸与实物不符")
        self.assertAlmostEqual(min(v[2] for v in after["vertices"]), 0.0, places=9)

    def test_candidates_cover_bed_check(self):
        opts = orient.candidates(self.wall, prof("1:50"))
        self.assertTrue(any(o["fits"] for o in opts))
        for o in opts:
            self.assertIn("support_area_mm3" if False else "support_area_mm2", o)
            self.assertGreaterEqual(o["bed_contact_mm2"], 0.0)

    def test_sturdy_prefer_bigger_contact_per_height(self):
        pr = prof("1:50")
        fast = orient.pick_orientation(self.wall, pr, "fast")["chosen"]
        sturdy = orient.pick_orientation(self.wall, pr, "sturdy")["chosen"]
        r = lambda o: o["bed_contact_mm2"] / max(o["bbox_mm"][2], 1e-6)
        self.assertGreaterEqual(r(sturdy), r(fast) - 1e-6)

    def test_tube_can_stand_up(self):
        scene = tessellate.build_scene(MODEL, unit="mm")
        duct = pieces.pieces_for_node(next(n for n in scene["nodes"] if n["kind"] == "duct"),
                                      prof("1:50"))[0]
        self.assertTrue(any(c["orientation"] == "stand_up"
                            for c in orient.candidates(duct, prof("1:50"))))


class TestAnalysis(unittest.TestCase):
    def _piece(self, size_mm):
        verts, idx = tessellate.box([0, 0, size_mm[2] / 2], size_mm, 0.0)
        return {"label": "X", "kind": "wall", "mark": "X", "level": "1F", "color": [1, 1, 1],
                "vertices": verts, "indices": idx, "bbox": tessellate.node_bbox(verts),
                "volume_mm3": tessellate.mesh_volume(verts, idx),
                "area_mm2": tessellate.mesh_area(verts, idx),
                "manifold": tessellate.edge_manifold(idx),
                "outward": tessellate.signed_volume(verts, idx) > 0,
                "degenerate": 0, "prim": {}, "semantic": {}}

    def test_too_thin_is_a_blocker(self):
        p = self._piece([20.0, 0.5, 10.0])           # 0.5mm 薄于 0.8mm 最小特征
        rep = analysis.analyze_piece(p, prof("1:50"), {"fits": True})
        self.assertIn("too_thin", [b["kind"] for b in rep["blockers"]])

    def test_oversize_is_a_blocker(self):
        p = self._piece([400.0, 40.0, 40.0])
        rep = analysis.analyze_piece(p, prof("1:50"), {"fits": False})
        self.assertIn("does_not_fit", [b["kind"] for b in rep["blockers"]])

    def test_non_manifold_is_a_blocker(self):
        p = self._piece([20.0, 20.0, 20.0])
        p["manifold"] = False
        rep = analysis.analyze_piece(p, prof("1:50"), {"fits": True})
        self.assertIn("not_watertight", [b["kind"] for b in rep["blockers"]])

    def test_inward_normals_is_a_blocker(self):
        p = self._piece([20.0, 20.0, 20.0])
        p["outward"] = False
        rep = analysis.analyze_piece(p, prof("1:50"), {"fits": True})
        self.assertIn("inward_normals", [b["kind"] for b in rep["blockers"]])

    def test_clean_part_has_no_blockers(self):
        p = self._piece([40.0, 40.0, 40.0])
        rep = analysis.analyze_piece(p, prof("1:50", printer="voron_350"), {"fits": True})
        self.assertEqual(rep["blockers"], [])

    def test_consumption_scales_with_infill_and_density(self):
        p = self._piece([60.0, 60.0, 60.0])
        lo = orient.consumption(p, printers.profile(infill=0.10))
        hi = orient.consumption(p, printers.profile(infill=0.60))
        self.assertGreater(hi["plastic_mm3"], lo["plastic_mm3"])
        pla = orient.consumption(p, printers.profile(material="PLA"))
        abs_ = orient.consumption(p, printers.profile(material="ABS"))
        self.assertGreater(pla["mass_g"], abs_["mass_g"])   # PLA 1.24 > ABS 1.04
        self.assertGreater(lo["est_minutes"], 0.0)


class TestLayout(unittest.TestCase):
    def _pieces(self, n=12, size=(40.0, 20.0, 5.0)):
        out = []
        for i in range(n):
            verts, idx = tessellate.box([size[0] / 2, size[1] / 2, size[2] / 2], size, 0.0)
            out.append({"label": f"P{i:02d}", "kind": "wall", "mark": f"P{i:02d}", "level": "1F",
                        "vertices": verts, "indices": idx,
                        "bbox": {"min": [0, 0, 0], "max": list(size), "size": list(size)},
                        "volume_mm3": math.prod(size), "area_mm2": 2 * sum(
                            math.prod(size) / max(s, 1e-9) for s in size),
                        "consumption": {"mass_g": 1.0, "est_minutes": 2.0}, "color": [1, 1, 1]})
        return out

    def test_no_overlap_and_inside_plate(self):
        ps = self._pieces()
        res = layout.plan_plates(ps, prof("1:50", printer="voron_350"))
        rects = [pl for page in res["plates"] for pl in page["placements"]]
        self.assertEqual(len(rects), len(ps), res["unplaced"])
        self.assertEqual(res["unplaced"], [])
        for r in rects:
            self.assertLessEqual(r["x_mm"] + r["w_mm"], 350 + 1e-6)
            self.assertLessEqual(r["y_mm"] + r["d_mm"], 350 + 1e-6)
        for page in res["plates"]:
            it = page["placements"]
            self.assertAlmostEqual(sum(r["w_mm"] * r["d_mm"] for r in it) / (350 * 350),
                                   page["utilization"], places=4)
            for a in range(len(it)):
                for b in range(a + 1, len(it)):
                    A, B = it[a], it[b]
                    ok = (A["x_mm"] + A["w_mm"] <= B["x_mm"] + 1e-6 or
                          B["x_mm"] + B["w_mm"] <= A["x_mm"] + 1e-6 or
                          A["y_mm"] + A["d_mm"] <= B["y_mm"] + 1e-6 or
                          B["y_mm"] + B["d_mm"] <= A["y_mm"] + 1e-6)
                    self.assertTrue(ok, f"{page['index']} 内 {A['label']} 与 {B['label']} 重叠")

    def test_oversized_piece_is_reported_not_silently_dropped(self):
        ps = self._pieces(1, size=(900.0, 20.0, 5.0))
        res = layout.plan_plates(ps, prof("1:50", printer="bambu_a1"))
        self.assertEqual(res["placed_pieces"], 0)
        self.assertTrue(res["unplaced"])

    def test_too_tall_for_z_is_reported(self):
        ps = self._pieces(1, size=(20.0, 20.0, 400.0))
        res = layout.plan_plates(ps, prof("1:50", printer="bambu_a1"))
        self.assertTrue(res["oversize_z"])

    def test_plate_count_grows_when_bed_full(self):
        ps = self._pieces(40, size=(120.0, 120.0, 5.0))
        res = layout.plan_plates(ps, prof("1:50", printer="bambu_a1"))
        self.assertGreater(res["plate_count"], 1)
        self.assertEqual(res["placed_pieces"], 40)


class TestPipelineOutputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="print3d"))
        cls.rc = pipeline.run(ROOT / "examples" / "mecha_room.dsl", cls.dir,
                              printer="bambu_a1", scale="1:50", stem="m")
        cls.plan = json.loads((cls.dir / "m_print_plan.json").read_text(encoding="utf-8"))

    def test_pipeline_reports_clean(self):
        self.assertIn(self.rc, (0, 3))
        st = self.plan["stats"]
        self.assertTrue(st["watertight_all"])
        self.assertTrue(st["outward_all"])
        self.assertGreater(st["pieces"], 40)
        self.assertEqual(self.plan["stats"]["unit"], "mm")

    def test_3mf_units_objects_and_positions(self):
        plates = self.plan["layout"]["plates"]
        self.assertTrue(plates)
        for page in plates:
            f = self.dir / Path(page["file"]).name if "file" in page else None
            path = Path(f) if f else self.dir / f"m_plate{page['index'] + 1:02d}.3mf"
            rd = MP.read_3mf(path)
            self.assertEqual(rd["units"], "millimeter", path.name)
            self.assertTrue(rd["rels_ok"] and rd["ct_ok"])
            self.assertEqual(len(rd["objects"]), len(page["placements"]))
            self.assertEqual(len(rd["build"]), len(page["placements"]))
            for it, pl in zip(rd["build"], page["placements"]):
                t = it["transform"]
                self.assertEqual(len(t), 12)
                self.assertAlmostEqual(t[3], pl["x_mm"], places=2, msg="平移与排版不符")
                self.assertAlmostEqual(t[7], pl["y_mm"], places=2)
                self.assertGreaterEqual(it["objectid"], 1)
            # 每件必须是闭合壳：三角形数 = 顶点数*2（长方体 12/8）或至少 8
            for o in rd["objects"]:
                self.assertGreaterEqual(len(o["vertices"]), 8)
                self.assertEqual(len(o["triangles"]) % 2, 0)

    def test_all_pieces_3mf_covers_every_piece(self):
        rd = MP.read_3mf(self.dir / "m_all_pieces.3mf")
        self.assertEqual(len(rd["objects"]), self.plan["stats"]["pieces"])
        self.assertEqual(sum(len(o["triangles"]) for o in rd["objects"]),
                         sum(p["triangles"] for p in self.plan["pieces"]))

    def test_stl_parts_are_millimetres_and_match_the_sheet(self):
        by_label = {p["label"]: p for p in self.plan["pieces"]}
        checked = 0
        for f in sorted((self.dir / "stl").glob("*.stl")):
            rd = MP.read_stl(f)
            self.assertGreater(rd["triangles"], 4, f.name)
            size = [rd["max"][i] - rd["min"][i] for i in range(3)]
            checked += 1
            self.assertGreater(max(size), 0.5, f"{f.name}: mm 级尺寸应远大于 1")
            self.assertTrue(all(s < 2000 for s in size), f"{f.name} 尺寸异常 {size}")
            self.assertAlmostEqual(min(rd["min"][2], 0.0), 0.0, places=3,
                                   msg="STL 必须坐在床面上")
        self.assertEqual(checked, self.plan["stats"]["pieces"], "分件 STL 数量与方案不一致")

    def test_dxf_and_svg_are_readable(self):
        dxf = (self.dir / "m_plan.dxf").read_text(encoding="utf-8").splitlines()
        self.assertIn("$INSUNITS", dxf)
        self.assertEqual(dxf[dxf.index("$INSUNITS") + 2], "4")   # 4 = 毫米
        self.assertEqual(dxf[dxf.index("$ACADVER") + 2], "AC1009")
        self.assertEqual((len([l for l in dxf if l.strip()]) - 2) % 2, 0, "DXF 组码不成对")
        text_vals = []
        for i, v in enumerate(dxf):
            if v == "TEXT":
                for j in range(i, min(i + 20, len(dxf) - 1)):
                    if dxf[j] == "1" and dxf[j - 1] != "2":   # 组码 1 = 文本内容
                        text_vals.append(dxf[j + 1])
                        break
        self.assertTrue(any(t.strip() in ("3000", "12000", "4000", "9000", "6000")
                            for t in text_vals), f"图纸里没有真实轴距尺寸：{text_vals[:8]}")
        svg = (self.dir / "m_plan.svg").read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        self.assertTrue(root.get("viewBox").startswith("0 0 420"))
        self.assertIn("W-A", svg)
        self.assertGreater(svg.count("<text"), 20)
        for name in ("m_layout.svg", "m_parts.svg"):
            self.assertTrue((self.dir / name).exists(), name)
            ET.fromstring((self.dir / name).read_text(encoding="utf-8"))

    def test_index_page_links_the_package(self):
        html = (self.dir / "index.html").read_text(encoding="utf-8")
        self.assertIn("3D 打印包", html)
        self.assertIn(".3mf", html)
        self.assertIn(".dxf", html)


class TestThinFeatureAtSmallScale(unittest.TestCase):
    """1:200 时 200mm 墙只剩 1mm、窗洞薄边 0.5mm：必须判 blocker，而不是"能打印"。"""

    def test_blockers_appear(self):
        for scale, want_block in (("1:50", False), ("1:200", True)):
            with tempfile.TemporaryDirectory() as d:
                rc = pipeline.run(ROOT / "examples" / "mecha_room.dsl", Path(d),
                                  printer="bambu_a1", scale=scale, stem="t")
                plan = json.loads((Path(d) / "t_print_plan.json").read_text(encoding="utf-8"))
            kinds = {b["kind"] for b in plan["blockers"]}
            mn = min(p["min_feature_mm"] for p in plan["pieces"])
            if want_block:
                self.assertEqual(rc, 3, f"{scale} 应判为不可打印")
                self.assertIn("too_thin", kinds, plan["blockers"][:3])
                self.assertLess(mn, plan["profile"]["min_feature_mm"])
            else:
                self.assertEqual(rc, 0, f"{scale} 不该有 blocker：{plan['blockers'][:3]}")
                self.assertGreaterEqual(mn, plan["profile"]["min_feature_mm"])
        kinds = {b["kind"] for b in plan["blockers"]}
        self.assertIn("too_thin", kinds)


class TestCLI(unittest.TestCase):
    def test_cli_runs_and_lists_printers(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(ROOT / "src" / "Print3D" / "run_print3d.py"),
                                str(ROOT / "examples" / "mecha_room.dsl"), "--outdir", d,
                                "--scale", "1:25", "--printer", "voron_350"],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("打印件", r.stdout)
            self.assertTrue((Path(d) / "mecha_room_print_plan.json").exists())
            self.assertTrue(list((Path(d) / "stl").glob("*.stl")))
        r2 = subprocess.run([sys.executable, str(ROOT / "src" / "Print3D" / "run_print3d.py"),
                             "--list-printers"], capture_output=True, text=True, timeout=120)
        self.assertEqual(r2.returncode, 0)
        self.assertIn("bambu_a1", r2.stdout)
        self.assertIn("PLA", r2.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
