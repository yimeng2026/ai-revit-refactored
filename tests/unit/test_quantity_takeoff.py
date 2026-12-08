# -*- coding: utf-8 -*-
"""算量模块回归测试：口径、对账、输出、门禁。"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.QuantityTakeoff.takeoff import build_takeoff, reconcile
from src.SemanticLayer.validator import MATERIALS

REPO = Path(__file__).resolve().parents[2]
SHAPES = REPO / "examples" / "mecha_room.shapes.json"


class TestTakeoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shapes = json.loads(SHAPES.read_text(encoding="utf-8"))
        cls.tk = build_takeoff(cls.shapes)

    def test_quantity_matches_solids_count(self):
        self.assertEqual(len(self.tk["items"]), len(self.shapes["solids"]))

    def test_density_comes_from_single_source(self):
        # 不许在算量模块里另建密度表：墙体重量必须等于体积×validator 密度
        w = next(i for i in self.tk["items"] if i["mark"] == "W-A")
        self.assertEqual(w["density_kg_m3"], MATERIALS["MU10-brick"]["density"])
        self.assertAlmostEqual(w["mass_kg"], w["volume_m3"] * MATERIALS["MU10-brick"]["density"], places=2)

    def test_no_density_means_unknown_not_zero(self):
        for it in self.tk["items"]:
            if it["material"] is None:
                self.assertIsNone(it["mass_kg"])
                self.assertEqual(it["mass_status"], "unknown_density")

    def test_reconciliation_exposes_insulation(self):
        rows = {r["name"]: r for r in self.tk["reconciliation"]["rows"]}
        self.assertIn("MEP 保温层（含保温总量 - 净管体）", rows)
        # 保温层是被显式算出来的量，不是藏进容差
        self.assertGreater(rows["MEP 保温层（含保温总量 - 净管体）"]["takeoff_m3"], 0)
        self.assertEqual(self.tk["reconciliation"]["status"], "PASS")

    def test_group_sum_equals_items_sum(self):
        total = sum(i["volume_m3"] for i in self.tk["items"])
        grouped = sum(g["volume_m3"] for g in self.tk["groups"])
        self.assertAlmostEqual(total, grouped, places=4)

    def test_reconcile_detects_volume_mismatch(self):
        bad = json.loads(json.dumps(self.shapes))
        bad["solids"][0]["volume_mm3"] *= 2
        r = reconcile(bad)
        self.assertEqual(r["status"], "FAIL")
        self.assertTrue(any(x["status"] == "FAIL" and "墙体" in x["name"] for x in r["rows"]))


class TestOutputs(unittest.TestCase):
    def test_cli_produces_readable_bom(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "src.QuantityTakeoff.run_takeoff",
                                "--shapes", str(SHAPES), "--outdir", d],
                               cwd=REPO, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            p = Path(d)
            self.assertTrue((p / "boq.json").exists())
            self.assertTrue((p / "boq.csv").exists())
            self.assertTrue((p / "boq.svg").exists())
            tk = json.loads((p / "boq.json").read_text(encoding="utf-8"))
            self.assertEqual(tk["schema"], "ai-revit.takeoff/1")
            with (p / "boq.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), len(tk["items"]))
            svg = (p / "boq.svg").read_text(encoding="utf-8")
            self.assertIn('width="210.0mm"', svg)
            self.assertIn("工程量清单", svg)

    def test_cli_works_as_plain_script(self):
        """CI 用 `python src/.../run_takeoff.py` 直接跑，没有父包，必须也能导入。"""
        script = REPO / "src" / "QuantityTakeoff" / "run_takeoff.py"
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(script), "--shapes", str(SHAPES),
                                "--outdir", d], cwd=REPO, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])

    def test_dsl_path_is_honest_when_ifc_unavailable(self):
        """从 DSL 现算时没有 IFC 对账，必须标 NOT_VERIFIED 而不是悄悄 PASS。"""
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "src.QuantityTakeoff.run_takeoff",
                                "examples/mecha_room.dsl", "--outdir", d],
                               cwd=REPO, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            tk = json.loads((Path(d) / "boq.json").read_text(encoding="utf-8"))
            rows = {x["name"]: x for x in tk["reconciliation"]["rows"]}
            self.assertEqual(rows["IFC 内核几何对账"]["status"], "NOT_VERIFIED")


if __name__ == "__main__":
    unittest.main()
