# -*- coding: utf-8 -*-
"""验收套件自身的回归测试（tools/verify_revit/ + tools/mock_bridge/）。

覆盖三件最容易悄悄坏掉的事：
 1. tools/verify_revit/Verify-RevitBridge.ps1 请求的端点，mock 必须都实现；
    否则脚本报 FAIL 会被误读成"Revit 有问题"，而实际是 mock 覆盖面不足。
 2. ps1 里不能残留 PowerShell 5.1 不认的 -SkipHttpErrorCheck（那是假 PASS 的源头）。
 3. tools/mock_bridge/selftest.py 端到端必须全 PASS（它自己起 mock、真发 HTTP）。
"""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PS1 = ROOT / "tools" / "verify_revit" / "Verify-RevitBridge.ps1"
SELFTEST = ROOT / "tools" / "mock_bridge" / "selftest.py"
MCP_SMOKE = ROOT / "tools" / "verify_revit" / "mcp_smoke.py"


class TestVerifyKitFiles(unittest.TestCase):
    def setUp(self):
        raw = PS1.read_text(encoding="utf-8")
        # <# ... #> 块注释与 # 行注释都不算"代码"，剥离后再断言，避免把说明文字当缺陷
        self.ps1 = "\n".join(l for l in re.sub(r"<#.*?#>", "", raw, flags=re.S).splitlines()
                              if not l.strip().startswith("#"))

    def test_no_skiphttperrorcheck_left(self):
        self.assertNotIn("SkipHttpErrorCheck", self.ps1,
                         "5.1 会把未知参数抛进 catch -> 401/400 步骤假 PASS")

    def test_unit_assertion_is_not_hardcoded_true(self):
        # 旧版把单位步骤的条件写成 ($true -and ...)，等于永不失败
        self.assertNotIn("($true -and", self.ps1.replace(" ", ""))

    def test_catches_do_not_report_success(self):
        for m in re.finditer(r"catch\w*\s*\{([^}]*)\}", self.ps1):
            body = m.group(1)
            if "Step" in body:
                self.assertIn("$false", body, f"catch 里判成 PASS：{body.strip()[:80]}")

    def test_rejects_missing_token_early(self):
        self.assertIn("exit 2", self.ps1)
        self.assertRegex(self.ps1, r"token 就绪")

    def test_declares_commit_destructive_gate(self):
        self.assertIn('$Commit', self.ps1)
        self.assertIn("-Commit", self.ps1)

    def test_reads_units_self_description(self):
        for token in ("unit_contract", "canonical_unit", "length_m", "units.fields"):
            self.assertIn(token, self.ps1, f"ps1 不再核对 {token}")


class TestMockCoversScript(unittest.TestCase):
    def test_every_endpoint_the_script_calls_exists_in_the_mock(self):
        sys.path.insert(0, str(ROOT))
        from tools.mock_bridge.selftest import ps1_endpoints
        from tools.mock_bridge.server import MockBridge

        eps = set(ps1_endpoints())
        self.assertTrue(eps, "没能从 ps1 里解析出端点，说明脚本结构变了")
        bridge = MockBridge(token="t")
        for e in sorted(eps):
            path = "/" + e.strip("/")
            if path.startswith("/task"):
                # /task/{id}：404 只在"未知端点"时才算缺陷；"任务不存在"是正确语义
                code, body = bridge.handle("GET", "/task/none", {},
                                           {"authorization": "Bearer t"}, b"")
                self.assertNotIn("未知端点", str(body), f"mock 不认 {path} 这条路由")
                continue
            if path in ("/place_openings/plan", "/place_openings/execute"):
                code, body = bridge.handle("POST", path, {}, {"authorization": "Bearer t"},
                                           b'{"items":[]}')
            else:
                code, body = bridge.handle("GET", path, {}, {"authorization": "Bearer t"}, b"")
            self.assertNotIn("未知端点", str(body), f"mock 未实现脚本要用到的 {path}")
        self.assertIn("list_walls", " ".join(eps))
        self.assertIn("meta", " ".join(eps))


class TestSelftestEndToEnd(unittest.TestCase):
    def test_selftest_against_builtin_mock_all_pass(self):
        r = subprocess.run([sys.executable, str(SELFTEST), "--json"],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["allpass"], [s for s in data["steps"] if not s["ok"]])
        self.assertEqual(data["mode"], "mock")
        names = {s["step"] for s in data["steps"]}
        for need in ("/ping 在线", "缺 token -> 401", "错误 token -> 401",
                     "/place_openings/plan 返回 plan_hash", "单位=米（读侧 length_m）",
                     "旧 hash 配新 items 被拒(400)", "服务端 hash == Python 参考实现"):
            self.assertIn(need, names)
        self.assertGreaterEqual(len(data["steps"]), 15)

    def test_selftest_commit_mode_reaches_terminal_state(self):
        r = subprocess.run([sys.executable, str(SELFTEST), "--json", "--commit"],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        data = json.loads(r.stdout)
        self.assertTrue(data["allpass"], [s for s in data["steps"] if not s["ok"]])
        self.assertIn("-commit execute 受理(202)", {s["step"] for s in data["steps"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
