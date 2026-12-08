# -*- coding: utf-8 -*-
"""test_print_cost.py — 成本报告确定性单测（不跑重管线，直接喂合成 plan）。"""
import unittest
from src.Print3D import cost


PLAN = {"stats": {"mass_g": 1000.0, "est_minutes": 600.0, "pieces": 10},
        "profile": {"material": "PLA", "tech": "fdm"}}


class TestCost(unittest.TestCase):
    def test_default_pricing_arithmetic(self) -> None:
        r = cost.compute_cost(PLAN)
        b = r["breakdown_cny"]
        self.assertEqual(r["currency"], "CNY")
        self.assertEqual(b["material"], 120.0)          # 1kg * 120
        self.assertEqual(b["energy"], 1.2)              # 10h * 0.2kW * 0.6
        self.assertEqual(b["machine"], 20.0)            # 10h * 2.0/h
        self.assertEqual(b["labor"], 400.0)             # 10h * 40/h
        self.assertAlmostEqual(b["subtotal"], 584.5, places=1)
        self.assertAlmostEqual(b["total"], 759.84, places=2)
        self.assertEqual(r["per_piece_cny"], 75.98)
        self.assertTrue(r["disclaimer"])

    def test_custom_pricing_override_changes_total(self) -> None:
        hi = {"material_price_cny_per_kg": {"PLA": 500.0}, "markup_pct": 0.0,
              "labor_cny_per_h": 0.0, "failure_rate_pct": 0.0}
        r = cost.compute_cost(PLAN, pricing=hi)
        b = r["breakdown_cny"]
        self.assertEqual(b["material"], 500.0)
        self.assertEqual(b["labor"], 0.0)
        self.assertEqual(b["markup"], 0.0)
        # total = material 500 + energy 1.2 + machine 20 = 521.2, no failure/markup
        self.assertAlmostEqual(b["total"], 521.2, places=1)

    def test_empty_plan_safe(self) -> None:
        r = cost.compute_cost({"stats": {}, "profile": {}})
        self.assertEqual(r["breakdown_cny"]["total"], 0.0)
        self.assertIsNone(r["per_piece_cny"])

    def test_resin_tech_power(self) -> None:
        r = cost.compute_cost({"stats": {"mass_g": 200, "est_minutes": 120, "pieces": 4},
                               "profile": {"material": "Resin", "tech": "resin"}})
        # hours=2, power resin=0.1kW -> energy=2*0.1*0.6=0.12
        self.assertEqual(r["breakdown_cny"]["energy"], 0.12)
        self.assertEqual(r["breakdown_cny"]["machine"], 3.0)  # 2h*1.5


if __name__ == "__main__":
    unittest.main(verbosity=2)
