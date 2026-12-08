# -*- coding: utf-8 -*-
"""1:1 加工清单回归测试：体积守恒、与网格同源、尺寸真实性、输出。"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.Fabrication.cutlist import build_cutlist
from src.Mesh3D.tessellate import _wall_nodes

REPO = Path(__file__).resolve().parents[2]
SHAPES = REPO / "examples" / "mecha_room.shapes.json"


class TestCutlist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shapes = json.loads(SHAPES.read_text(encoding="utf-8"))
        cls.cl = build_cutlist(cls.shapes)

    def test_volume_conservation_for_every_wall(self):
        for w in self.cl["by_wall"]:
            self.assertEqual(w["status"], "PASS", w)
            self.assertLess(w["rel_diff"], 1e-6)

    def test_piece_count_matches_mesh_decomposition(self):
        # 加工清单必须与网格切段同源：块数 == _wall_nodes 的节点数
        total_mesh = 0
        for w in self.shapes["walls"]:
            total_mesh += len(_wall_nodes(w, []))
        self.assertEqual(self.cl["reconciliation"]["total_pieces"], total_mesh)

    def test_cut_dimensions_are_real_mm(self):
        for p in self.cl["pieces"]:
            for k in ("cut_length_mm", "cut_thickness_mm", "cut_height_mm"):
                self.assertGreater(p[k], 0, p)
            # 净料体积 == 三轴尺寸乘积
            self.assertAlmostEqual(p["cut_length_mm"] * p["cut_thickness_mm"] * p["cut_height_mm"],
                                   p["volume_mm3"], places=1)

    def test_openings_carried_through(self):
        by_wall = {w["wall"]: w for w in self.cl["by_wall"]}
        wa = by_wall["W-A"]
        self.assertEqual(len(wa["openings"]), 1)
        self.assertEqual(wa["openings"][0]["mark"], "D-01")
        self.assertEqual(wa["openings"][0]["width_mm"], 1000.0)

    def test_detects_wall_volume_mismatch(self):
        bad = json.loads(json.dumps(self.shapes))
        bad["walls"][0]["volume_mm3"] *= 3
        r = build_cutlist(bad)
        self.assertEqual(r["reconciliation"]["status"], "FAIL")
        self.assertEqual(r["by_wall"][0]["status"], "FAIL")


class TestOutputs(unittest.TestCase):
    def test_cli_works_as_plain_script(self):
        """直接跑文件（CI 模式）也必须能导入，不能只在 -m 包模式下工作。"""
        script = REPO / "src" / "Fabrication" / "run_fabrication.py"
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(script), "--shapes", str(SHAPES),
                                "--outdir", d], cwd=REPO, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])

    def test_cli_produces_cutlist(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "src.Fabrication.run_fabrication",
                                "--shapes", str(SHAPES), "--outdir", d],
                               cwd=REPO, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            p = Path(d)
            cl = json.loads((p / "cutlist.json").read_text(encoding="utf-8"))
            self.assertEqual(cl["schema"], "ai-revit.cutlist/1")
            self.assertEqual(cl["scale"], "1:1（真实尺寸，非缩尺模型）")
            with (p / "cutlist.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), len(cl["pieces"]))
            svg = (p / "cutlist.svg").read_text(encoding="utf-8")
            self.assertIn('width="210.0mm"', svg)
            self.assertIn("加工清单", svg)


if __name__ == "__main__":
    unittest.main()
