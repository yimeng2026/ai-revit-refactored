# -*- coding: utf-8 -*-
"""PBH2 plan_hash 契约测试 + C#/Python 双实现一致性的静态防线。

沙箱里没有 dotnet，因此对 C# 实现做**文本级**比对（字段顺序、前后缀、默认值），
真正的逐字节比对由 Windows 上的 tests/unit/TestPlanHash.cs 用同一份 golden 向量完成。
"""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.Contract import planhash  # noqa: E402
from src.Contract.planhash import canonical_blob, plan_hash  # noqa: E402

CS_PLANHASH = ROOT / "src" / "BridgeServer" / "Core" / "PlanHash.cs"


def item(**kw):
    base = {
        "WallId": 101,
        "LinkInstanceId": 0,
        "DistFromStart": 1000,
        "SillHeight": 900,
        "Category": "Doors",
        "TypeName": "M0921",
        "Mark": "D-01",
        "FlipFacing": False,
        "FlipHand": False,
    }
    base.update(kw)
    return base


class TestGoldenVectors(unittest.TestCase):
    def test_every_vector_matches(self):
        rows = planhash.verify_golden()
        self.assertGreaterEqual(len(rows), 8, "golden 向量数量不应退化")
        bad = [r["name"] for r in rows if not r["ok"]]
        self.assertEqual(bad, [], f"以下向量与实现不一致: {bad}")

    def test_shape_is_16_lowercase_hex(self):
        for case in planhash.load_golden()["cases"]:
            self.assertRegex(case["plan_hash"], r"^[0-9a-f]{16}$")
            self.assertTrue(planhash.is_plan_hash(case["plan_hash"]))
        self.assertFalse(planhash.is_plan_hash("A1B2C3D4E5F60718"))
        self.assertFalse(planhash.is_plan_hash("0" * 15))
        self.assertFalse(planhash.is_plan_hash(None))

    def test_golden_json_is_utf8_clean(self):
        raw = json.loads((ROOT / "contracts" / "plan_hash_golden.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["canonicalization"], "PBH2")
        self.assertIn("unicode_mark", [c["name"] for c in raw["cases"]])


class TestCanonicalization(unittest.TestCase):
    def test_stable_across_key_casing(self):
        self.assertEqual(
            canonical_blob([item()]),
            canonical_blob([{"wallId": 101, "linkInstanceId": 0, "distFromStart": 1000,
                             "sillHeight": 900, "category": "Doors", "typeName": "M0921",
                             "mark": "D-01", "flipFacing": False, "flipHand": False}]),
        )

    def test_unknown_keys_and_nulls_do_not_move_hash(self):
        a = plan_hash([item()])
        b = plan_hash([dict(item(), someVendorField="x", note=None)])
        self.assertEqual(a, b)

    def test_item_order_is_significant(self):
        self.assertNotEqual(plan_hash([item(Mark="A"), item(Mark="B")]),
                            plan_hash([item(Mark="B"), item(Mark="A")]))

    def test_integral_and_fractional_numbers(self):
        self.assertIn(";d1000;s900;", canonical_blob([item()]))
        self.assertIn(";d1000.5;s0;", canonical_blob([item(DistFromStart=1000.5, SillHeight=0.0)]))
        self.assertIn(";d-250;", canonical_blob([item(DistFromStart=-250)]))

    def test_negative_zero_is_plain_zero(self):
        self.assertIn(";d0;s0;", canonical_blob([item(DistFromStart=-0.0, SillHeight=-0.0)]))

    def test_strings_use_byte_length_not_char_count(self):
        blob = canonical_blob([item(Mark="洞口-甲")])
        self.assertIn(";m10:洞口-甲;", blob)

    def test_separator_inside_strings_is_disambiguated(self):
        evil = [item(Mark="a;b|c;d", TypeName="x;y")]
        ordinary = [item(Mark="a", TypeName="x")]
        self.assertNotEqual(plan_hash(evil), plan_hash(ordinary))
        self.assertEqual(plan_hash(evil), plan_hash([dict(evil[0])]))

    def test_empty_plan_hash_is_defined(self):
        self.assertEqual(canonical_blob([]), "PBH2||")
        self.assertTrue(planhash.is_plan_hash(plan_hash([])))

    def test_rejects_non_finite_and_huge_numbers(self):
        for bad in (float("inf"), float("nan"), 1e16):
            with self.assertRaises(ValueError, msg=repr(bad)):
                plan_hash([item(DistFromStart=bad)])


class TestCSharpMirror(unittest.TestCase):
    """无 dotnet 时的防线：C# 侧字段顺序/前后缀若漂移，这里立刻红。"""

    def setUp(self):
        self.src = CS_PLANHASH.read_text(encoding="utf-8")

    def test_field_tag_order(self):
        body = self.src.split("public static string Canonical")[1]
        tags = re.findall(r'Append\("(;?)([a-z]{1,2})"\)', body)
        tags = [t[1] for t in tags]
        # 首个 Append('|') 不算；只取字母标记，且按 canonical 规范顺序
        order = [t for t in tags if t in ("w", "l", "d", "s", "c", "t", "m", "ff", "fh")]
        self.assertEqual(order, ["w", "l", "d", "s", "c", "t", "m", "ff", "fh"])

    def test_prefix_and_hash_shape(self):
        self.assertIn('CanonicalPrefix = "PBH2"', self.src)
        self.assertIn('digest[i].ToString("x2"', self.src)
        self.assertIn("i < 8", self.src)

    def test_separators_match(self):
        self.assertIn('sb.Append(\'|\')', self.src)
        self.assertIn('sb.Append(\';\')', self.src)
        py = (ROOT / "src" / "Contract" / "planhash.py").read_text(encoding="utf-8")
        self.assertIn('";".join(blobs)', py)

    def test_no_legacy_serialize_hash_left(self):
        api = (ROOT / "src" / "BridgeServer" / "Api" / "BridgeServer.cs").read_text(encoding="utf-8")
        self.assertNotIn("private static string ComputePlanHash", api)
        self.assertIn("PlanHash.Compute(req.Items)", api)


if __name__ == "__main__":
    unittest.main(verbosity=2)
