# -*- coding: utf-8 -*-
"""§4 加固台架的自检：沙盒探针 + DSL 生成基准。

这两个工具本身也必须有回归测试，否则它们会在某次重构后悄悄"永远打印 PASS"。
"""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PROBES = ROOT / "tools" / "probes" / "sandbox_probes.py"
BENCH = ROOT / "tools" / "bench" / "bench.py"


class TestSandboxProbes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.probes import sandbox_probes

        cls.mod = sandbox_probes

    def test_probe_set_covers_every_escape_class(self):
        cats = {p["category"] for p in sandbox_probes_PROBES(self.mod)}
        for need in ("import", "dunder", "escape", "call", "semantic", "resource"):
            self.assertIn(need, cats)

    def test_no_leaks_on_fast_probes(self):
        res = self.mod.run_all(with_resource=False)
        self.assertEqual(res["tally"].get("leaked", 0), 0,
                         [r for r in res["rows"] if r["outcome"] == "leaked"])
        self.assertGreaterEqual(res["tally"].get("blocked", 0), 14)

    def test_marker_file_never_created(self):
        marker = Path("/tmp/ai_revit_probe_should_not_exist")
        if marker.exists():
            marker.unlink()
        self.mod.run_all(with_resource=False)
        self.assertFalse(marker.exists(), "沙盒被逃逸，探针写出了文件")

    def test_resource_probes_are_isolated_and_flag_unbounded(self):
        res = self.mod.run_all(with_resource=True)
        rows = [r for r in res["rows"] if r["category"] == "resource"]
        self.assertTrue(rows)
        for r in rows:
            self.assertIn(r["outcome"], ("blocked", "timeout", "unbounded"), r)
        # 已知事实：白名单不限制迭代规模，所以 E 类应报 unbounded（或 timeout）。
        # 若将来加了 AST 规模守卫，这里会红，提醒同步文档。
        self.assertIn("unbounded", res["tally"])

    def test_cli_and_exit_codes(self):
        r = subprocess.run([sys.executable, str(PROBES)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-500:])
        self.assertIn("[probes]", r.stdout)


class TestBenchHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("bench_mod", str(BENCH))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls.mod = mod

    def test_tasks_exist_with_expected_counts(self):
        files = sorted((ROOT / "tools" / "bench" / "tasks").glob("*.task.json"))
        self.assertGreaterEqual(len(files), 3)
        for p in files:
            t = json.loads(p.read_text(encoding="utf-8"))
            self.assertIn("requirement", t)
            self.assertIn("expected", t)

    def test_rules_backend_passes_all_tasks(self):
        files = sorted((ROOT / "tools" / "bench" / "tasks").glob("*.task.json"))
        tasks = [json.loads(p.read_text(encoding="utf-8")) for p in files]
        res = self.mod.run(tasks, "rules")
        self.assertEqual(res["metrics"]["static_ok_rate"], 1.0, res["rows"])
        self.assertEqual(res["metrics"]["compile_ok_rate"], 1.0, res["rows"])
        self.assertEqual(res["metrics"]["pass_rate"], 1.0,
                         [r for r in res["rows"] if not r["scores"]["pass"]])

    def test_grader_rejects_known_bad_dsl(self):
        """评分器自检：坏样本必须判 FAIL，否则上面那些 1.0 没有意义。"""
        for bad in self.mod.BAD_SAMPLES:
            self.assertFalse(self.mod.scores(bad["dsl"], {})["pass"], bad["why"])

    def test_grader_flags_ast_escapes(self):
        self.assertFalse(self.mod.scores('import os\nemit()', {})["static_ok"])

    def test_llm_backend_requires_command(self):
        with self.assertRaises(SystemExit):
            self.mod.run([{"id": "x", "requirement": "1 间房间", "expected": {}}], "llm", None)

    def test_selftest_cli(self):
        r = subprocess.run([sys.executable, str(BENCH), "--selftest"],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("评分器可信", r.stdout)


def sandbox_probes_PROBES(mod):
    return mod.PROBES


if __name__ == "__main__":
    unittest.main(verbosity=2)
