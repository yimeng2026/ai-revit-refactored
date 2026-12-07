"""PBH2 plan_hash: language-neutral canonicalization of a placement plan.

See docs/PLAN-HASH-CONTRACT.md. This module is the executable spec on the Python side;
contracts/plan_hash_golden.json is the shared truth vector file used by both the Python
tests and the C# xunit test.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

SPEC_VERSION = "PBH2"

#: 与 C# PlanHash.MaxMagnitude 一致：超出即拒绝，避免 1e+20 之类的科学计数法差异进入摘要。
MAX_MAGNITUDE = 1e15

DEFAULTS: Dict[str, Any] = {
    "WallId": 0,
    "LinkInstanceId": 0,
    "DistFromStart": 0.0,
    "SillHeight": 0.0,
    "Category": "Windows",
    "TypeName": "",
    "Mark": "",
    "FlipFacing": False,
    "FlipHand": False,
}

_ALIASES = {k.lower(): k for k in DEFAULTS}


_PLAN_HASH_RE = re.compile(r"^[0-9a-f]{16}$")


def _num(value: Any) -> str:
    """Shortest round-trip decimal, integral values without a decimal point."""
    f = float(value)
    if math.isnan(f) or math.isinf(f):
        raise ValueError("plan_hash 不接受 NaN/Infinity 数值")
    if abs(f) >= MAX_MAGNITUDE:
        raise ValueError(f"plan_hash 数值绝对值必须小于 {MAX_MAGNITUDE:g}")
    if f == 0.0:
        return "0"  # 同时消掉 -0.0（C# 侧同处理）
    if f.is_integer():
        return str(int(f))
    return repr(f)


def _str(value: Any) -> str:
    s = "" if value is None else str(value)
    return f"{len(s.encode('utf-8'))}:{s}"


def _bool(value: Any) -> str:
    if isinstance(value, str):
        return "1" if value.strip().lower() in ("1", "true") else "0"
    return "1" if bool(value) else "0"


def normalize_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Map case-insensitive client keys onto the canonical field set with defaults."""
    out = dict(DEFAULTS)
    for key, value in item.items():
        canon = _ALIASES.get(str(key).lower())
        if canon is None:
            continue  # unknown keys never participate in the hash
        if value is None:
            continue  # explicit null == absent -> keep the type default
        out[canon] = value
    return out


def canonical_blob(items: Iterable[Mapping[str, Any]]) -> str:
    blobs: List[str] = []
    for raw in items or []:
        it = normalize_item(raw)
        blobs.append(
            "w"
            + str(int(it["WallId"]))
            + ";l"
            + str(int(it["LinkInstanceId"]))
            + ";d"
            + _num(it["DistFromStart"])
            + ";s"
            + _num(it["SillHeight"])
            + ";c"
            + _str(it["Category"])
            + ";t"
            + _str(it["TypeName"])
            + ";m"
            + _str(it["Mark"])
            + ";ff"
            + _bool(it["FlipFacing"])
            + ";fh"
            + _bool(it["FlipHand"])
        )
    return SPEC_VERSION + "|" + ";".join(blobs) + "|"


def plan_hash(items: Sequence[Mapping[str, Any]]) -> str:
    """16 lowercase hex characters, computed over the PBH2 canonical string."""
    digest = hashlib.sha256(canonical_blob(items).encode("utf-8")).hexdigest()
    return digest[:16].lower()


def is_plan_hash(value: Any) -> bool:
    """True only for the exact 16-lowercase-hex shape the manual (sec 2.2) requires."""
    return isinstance(value, str) and bool(_PLAN_HASH_RE.match(value))


GOLDEN_PATH = Path(__file__).resolve().parents[2] / "contracts" / "plan_hash_golden.json"


def load_golden(path: Path | str | None = None) -> Dict[str, Any]:
    with open(path or GOLDEN_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def verify_golden(path: Path | str | None = None) -> List[Dict[str, Any]]:
    """Return one row per golden case: {name, expected, actual, ok}."""
    golden = load_golden(path)
    rows = []
    for case in golden["cases"]:
        actual = plan_hash(case["items"])
        rows.append(
            {
                "name": case["name"],
                "expected": case["plan_hash"],
                "actual": actual,
                "ok": actual == case["plan_hash"],
                "canonical": canonical_blob(case["items"]),
            }
        )
    return rows
