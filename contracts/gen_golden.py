# -*- coding: utf-8 -*-
"""Regenerate contracts/plan_hash_golden.json from the case list below.

The vectors are produced by the Python reference implementation (src/Contract/planhash.py)
and consumed by BOTH test suites: tests/unit/test_contract_plan_hash.py (Python) and
tests/unit/TestPlanHash.cs (C#, runs on Windows). That is what makes them cross-language
truth vectors rather than a tautology -- re-run this only after a deliberate spec change.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.Contract.planhash import canonical_blob, plan_hash  # noqa: E402

FULL_A = {
    "WallId": 101, "LinkInstanceId": 0, "DistFromStart": 1000.0, "SillHeight": 900.0,
    "Category": "Doors", "TypeName": "M0921", "Mark": "D-01",
    "FlipFacing": False, "FlipHand": False,
}
FULL_B = {
    "WallId": 205, "LinkInstanceId": 0, "DistFromStart": 1500.5, "SillHeight": 0.0,
    "Category": "Windows", "TypeName": "C1518", "Mark": "W-07",
    "FlipFacing": True, "FlipHand": False,
}

CASES = [
    ("empty_plan", []),
    ("single_door", [FULL_A]),
    ("two_items_order_matters", [FULL_A, FULL_B]),
    ("same_items_reversed_order", [FULL_B, FULL_A]),
    ("non_integral_numbers", [{"WallId": 3, "DistFromStart": 0.1, "SillHeight": 1200.75,
                              "Category": "Windows", "TypeName": "", "Mark": "W-"}]),
    ("negative_offsets", [{"WallId": 9, "DistFromStart": -250.0, "SillHeight": 0.0,
                           "Category": "Doors", "TypeName": "D", "Mark": "NEG"}]),
    ("unicode_mark", [{"WallId": 12, "DistFromStart": 3000, "SillHeight": 1000,
                       "Category": "Windows", "TypeName": "窗-推拉", "Mark": "洞口-甲"}]),
    ("separator_injection", [{"WallId": 1, "DistFromStart": 0, "SillHeight": 0,
                              "Category": "Doors", "TypeName": "x;y", "Mark": "a;b|c;d"}]),
    ("defaults_applied_partial", [
        {"WallId": 101, "DistFromStart": 1000, "SillHeight": 900,
         "Category": "Doors", "TypeName": "M0921", "Mark": "D-01"}]),
    ("flipped_hand_and_facing", [dict(FULL_A, FlipFacing=True, FlipHand=True)]),
    ("batch_of_20", [dict(FULL_A, WallId=100 + i, Mark=f"D-{i:02d}",
                          DistFromStart=1000.0 * i) for i in range(20)]),
]


def main() -> int:
    out = {
        "spec_version": 2,
        "canonicalization": "PBH2",
        "algorithm": "sha256(first 16 hex chars, lowercase) of utf8(canonical)",
        "spec": "docs/PLAN-HASH-CONTRACT.md",
        "notes": [
            "items order is significant (execution order); no sorting is applied",
            "keys are matched case-insensitively; absent or null keys take the documented default",
            "'defaults_applied_partial' must hash identically to its fully expanded twin",
        ],
        "cases": [],
    }
    for name, items in CASES:
        out["cases"].append(
            {"name": name, "items": items, "plan_hash": plan_hash(items),
             "canonical_preview": canonical_blob(items)[:120]}
        )
    twin_a = plan_hash([FULL_A])
    partial = [c for c in out["cases"] if c["name"] == "defaults_applied_partial"][0]
    assert partial["plan_hash"] == twin_a, "default-filling changed the hash"
    assert plan_hash([FULL_A, FULL_B]) != plan_hash([FULL_B, FULL_A]), "ordering lost"
    text = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    path = ROOT / "contracts" / "plan_hash_golden.json"
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path} ({len(out['cases'])} cases)")
    for c in out["cases"]:
        print(f"  {c['name']:<28} {c['plan_hash']}  {c['canonical_preview'][:72]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
