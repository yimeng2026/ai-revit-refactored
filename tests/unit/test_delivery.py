"""交付包生成的回归测试。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tools.delivery.build_package import build
from tools.delivery.render_index import build_index


class DeliveryTests(unittest.TestCase):
    def test_build_manifest_has_real_statuses(self):
        with tempfile.TemporaryDirectory() as d:
            m = build(Path(d))
        self.assertEqual(m["schema"], "ai-revit.delivery/1")
        # 不写死文件数：total_files 必须等于各组中真实 OK 的文件计数（随分组增减自适应）
        real_ok = sum(1 for g in m["groups"] for f in g["files"] if f["status"] == "OK")
        self.assertEqual(m["total_files"], real_ok)
        self.assertGreaterEqual(len(m["groups"]), 9)  # 至少 9 组（含无头验证/IFC渲染/成本报告）
        for key in ("工程量清单对账", "加工清单体积守恒", "渲染视觉门禁", "打印件可制造性"):
            self.assertEqual(m["checks"][key], "PASS", f"{key} 应从真实产物读出 PASS")
        # 三张新卡片的验收项必须存在且非 MISSING（从真实文件读取）
        self.assertIn(m["checks"].get("无头C#验证"), ("PASS", "PARTIAL"))
        self.assertEqual(m["checks"].get("IFC几何渲染"), "OK")
        self.assertEqual(m["checks"].get("成本报告"), "OK")

    def test_build_copies_all_files_with_sha256(self):
        with tempfile.TemporaryDirectory() as d:
            m = build(Path(d))
            root = Path(d)
            copied = 0
            for g in m["groups"]:
                for f in g["files"]:
                    p = root / g["dir"] / f["name"]
                    self.assertTrue(p.exists(), f"缺文件 {p}")
                    self.assertEqual(len(f["sha256"]), 64, "SHA256 应为 64 十六进制")
                    copied += 1
            self.assertEqual(copied, m["total_files"])
            self.assertTrue((root / "index.html").exists())
            self.assertTrue((root / "README.md").exists())

    def test_index_links_all_resolve(self):
        import re
        with tempfile.TemporaryDirectory() as d:
            m = build(Path(d))
            root = Path(d)
            html = (root / "index.html").read_text(encoding="utf-8")
            links = set(re.findall(r'href="([^"#]+)"', html))
            self.assertGreater(len(links), 20)
            for link in links:
                self.assertTrue((root / link).exists(), f"首页断链: {link}")
            self.assertIn("能力边界", html)

    def test_render_index_standalone(self):
        with tempfile.TemporaryDirectory() as d:
            m = build(Path(d))
            out = Path(d) / "again.html"
            out.write_text(build_index(Path(d) / "MANIFEST.json"), encoding="utf-8")
            self.assertIn("甲方交付包", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
