"""渲染证据与视觉门禁的回归测试。

注意：门禁逻辑必须可单测、不依赖 Blender；真实渲染证据以 examples/render 入库。
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from src.RenderEvidence.visual_gate import THRESHOLDS, analyze_outdir, analyze_png
from src.RenderEvidence import run_render


def _png(directory, mode):
    arr = np.full((700, 1000, 3), 230, dtype=np.uint8)  # 浅灰背景
    if mode == "ok":
        arr[150:550, 300:700] = [180, 180, 180]
    elif mode == "cropped":
        arr[0:700, 300:700] = [180, 180, 180]  # 上下触边
    elif mode == "over":
        arr[150:550, 300:700] = [255, 255, 255]
    p = Path(directory) / "test.png"
    Image.fromarray(arr).save(p)
    return p


class VisualGateTests(unittest.TestCase):
    def test_ok_image_passes(self):
        with tempfile.TemporaryDirectory() as d:
            r = analyze_png(_png(d, "ok"))
            self.assertEqual(r["status"], "PASS")
            self.assertTrue(all(c["status"] == "PASS" for c in r["checks"]))

    def test_empty_image_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = analyze_png(_png(d, "empty"))
            self.assertEqual(r["status"], "FAIL")
            names = [c["name"] for c in r["checks"] if c["status"] == "FAIL"]
            self.assertIn("内容非空", names)

    def test_cropped_image_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = analyze_png(_png(d, "cropped"))
            self.assertEqual(r["status"], "FAIL")
            names = [c["name"] for c in r["checks"] if c["status"] == "FAIL"]
            self.assertIn("内容未被画框裁切", names)

    def test_analyze_outdir_missing_file_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = analyze_outdir(Path(d))
            self.assertEqual(r["status"], "FAIL")
            self.assertEqual(r["passed"], 0)
            self.assertEqual(r["total"], 4)

    def test_thresholds_exposed(self):
        self.assertIn("edge_margin", THRESHOLDS)
        self.assertIn("coverage_min", THRESHOLDS)


class RunRenderTests(unittest.TestCase):
    def test_without_blender_is_not_verified(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_render.run(REPO / "examples/mecha_room.scene.json", Path(d), None)
            self.assertEqual(r["status"], "NOT_VERIFIED")
            self.assertIn("Blender", r["reason"])

    def test_missing_scene_is_not_verified(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_render.run(Path("/no/such/scene.json"), Path(d), None)
            self.assertEqual(r["status"], "NOT_VERIFIED")

    def test_script_mode_help(self):
        # CI 用 python src/.../run_render.py 直接跑，dual-mode 导入必须生效
        r = subprocess.run([sys.executable,
                            str(REPO / "src/RenderEvidence/run_render.py"), "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--outdir", r.stdout)

    def test_render_script_syntax(self):
        # render_scene.py 含 bpy import，不能import，但可以编译检查语法
        src = (REPO / "src/RenderEvidence/render_scene.py").read_text(encoding="utf-8")
        compile(src, "render_scene.py", "exec")


if __name__ == "__main__":
    unittest.main()
