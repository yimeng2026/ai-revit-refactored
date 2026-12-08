# -*- coding: utf-8 -*-
"""验收工具自身的回归测试：防止「生成成功」被误报为「验收通过」。"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.acceptance.audit_repository import audit as audit_repo
from tools.acceptance.verify_artifacts import verify as verify_artifacts

REPO = Path(__file__).resolve().parents[2]


class TestAuditRepository(unittest.TestCase):
    def test_repo_audit_passes(self):
        r = audit_repo()
        self.assertEqual(r["status"], "PASS", r["results"])
        self.assertTrue(r["head"])
        self.assertEqual(r["fail"], 0)

    def test_expect_sha_detected(self):
        # CI 用 actions/checkout 默认浅克隆（depth=1），历史里只有 HEAD 一个提交，
        # 6059cab 不在其中是正常现象，不能因此判 FAIL。先看本地历史是否包含它。
        history = subprocess.run(["git", "rev-list", "--all"], cwd=REPO,
                                 capture_output=True, text=True).stdout
        if "6059cab" not in history:
            self.skipTest("浅克隆：历史提交 6059cab 不在本地对象库中")
        r = audit_repo(expect_sha="6059cab")
        row = next(x for x in r["results"] if "6059cab" in x["name"])
        self.assertEqual(row["status"], "PASS")


class TestVerifyArtifacts(unittest.TestCase):
    def test_missing_plan_returns_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = verify_artifacts(Path(d))
            self.assertEqual(r["status"], "ERROR")
            self.assertEqual(r["pass"], 0)

    def test_freshly_generated_package_passes(self):
        """实时生成打印包再读回——不能用仓库里可能过期的样例产物。"""
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            gen = subprocess.run(
                [sys.executable, "-m", "src.Print3D.run_print3d",
                 "--outdir", str(out), "--scale", "1:50"],
                cwd=REPO, capture_output=True, text=True, timeout=300)
            self.assertEqual(gen.returncode, 0, gen.stderr[-800:])
            r = verify_artifacts(out)
            self.assertEqual(r["status"], "PASS",
                             [x for x in r["results"] if x["status"] != "PASS"])


if __name__ == "__main__":
    unittest.main()
