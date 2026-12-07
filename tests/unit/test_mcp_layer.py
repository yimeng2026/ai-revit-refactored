# -*- coding: utf-8 -*-
"""MCP 层：工具注册与"客户端真实代码路径"回归。

两件事必须是可测试的：
 1. create_server() 真的把 query/write/dsl 三组工具注册进 FastMCP；
 2. 客户端字段大小写与 BridgeServer 契约一致（JSON 大小写敏感，PowerShell 不敏感，
    所以 ps1 全绿也可能在这里 400）。做法：把 MockBridge 起在随机端口，
    直接用 src.McpServer 的客户端与工具函数跑一遍。
"""

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.mock_bridge import serve  # noqa: E402

TOKEN = "mcp-test-token"
DSL_MCP = (ROOT / "examples" / "mecha_room.dsl").read_text(encoding="utf-8")


class TestServerWiring(unittest.TestCase):
    def test_create_server_registers_expected_tools(self):
        try:
            from src.McpServer.server import create_server
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"mcp 未安装：{exc}")
        app = create_server()
        names = asyncio.run(_tool_names(app))
        for need in ("ping", "list_walls", "list_levels", "bridge_meta",
                     "place_openings", "compile_and_validate_dsl",
                     "build_3d_model", "describe_3d_nodes", "plan_3d_print"):
            self.assertIn(need, names, f"MCP 工具缺失：{need}")


async def _tool_names(app):
    return [t.name for t in await app.list_tools()]


class TestClientAgainstMockBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd, cls.bridge = serve("127.0.0.1", 0, TOKEN)
        cls.host, cls.port = "127.0.0.1", cls.bridge.http_port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_place_openings_two_phase_via_mcp_tool(self):
        from src.McpServer import revit_api
        from src.McpServer.tools import write_tools

        client = revit_api.RevitApiClient(host=self.host, port=self.port, token=TOKEN)
        holder = lambda: client  # noqa: E731
        captured = {}

        class FakeMcp:
            def tool(self, *_a, **_k):
                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        write_tools.register_write_tools(FakeMcp(), holder)
        tool = captured["fn"]
        items = [{"wallId": 101, "distFromStart": 1000, "sillHeight": 900,
                  "category": "Doors", "typeName": "M0921", "mark": "MCP-T1"}]

        dry = asyncio.run(tool(items=items, dry_run=True))
        self.assertIn("plan_hash=", dry)
        self.assertNotIn("plan_hash=\n", dry, "plan_hash 为空 —— 客户端字段大小写与端侧不一致")
        ph = dry.split("plan_hash=")[1].strip().splitlines()[0].strip()
        self.assertRegex(ph, r"^[0-9a-f]{16}$")
        self.assertEqual(len(self.bridge.model["openings"]), 0, "dry_run 竟然写了模型")

        # 错 hash：write_tools 走 raise_for_status -> 必须抛，且绝不能落库
        with self.assertRaises(Exception) as ctx:
            asyncio.run(tool(items=items, dry_run=False, plan_hash="0" * 16))
        self.assertIn("400", str(ctx.exception))
        self.assertEqual(len(self.bridge.model["openings"]), 0, "被拒的 execute 竟然写了模型")

        done = asyncio.run(tool(items=items, dry_run=False, plan_hash=ph))
        self.assertIn("任务已入队", done)
        import time

        for _ in range(60):
            if self.bridge.model["openings"]:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.bridge.model["openings"]), 1)
        self.assertEqual(self.bridge.model["openings"][0]["mark"], "MCP-T1")

    def test_list_walls_survives_line_arc_without_radius(self):
        from src.McpServer.revit_api import RevitApiClient
        from src.McpServer.tools import query_tools

        client = RevitApiClient(host=self.host, port=self.port, token=TOKEN)
        captured = {}

        class FakeMcp:
            def tool(self, *_a, **_k):
                def deco(fn):
                    captured[fn.__name__] = fn
                    return fn
                return deco

        query_tools.register_query_tools(FakeMcp(), lambda: client)
        text = asyncio.run(captured["list_walls"](offset=0, limit=20))
        self.assertIn("Wall 101", text)
        self.assertIn("line", text)
        self.assertIn("arc", text)            # 弧墙也必须出现在摘要里
        self.assertNotIn("None", text)
        self.assertIn("单位", text)

    def test_ping_tool_reports_online(self):
        from src.McpServer.revit_api import RevitApiClient
        from src.McpServer.tools import query_tools

        captured = {}

        class FakeMcp:
            def tool(self, *_a, **_k):
                def deco(fn):
                    captured[fn.__name__] = fn
                    return fn
                return deco

        query_tools.register_query_tools(FakeMcp(),
                                         lambda: RevitApiClient(host=self.host, port=self.port, token=TOKEN))
        out = asyncio.run(captured["bridge_meta"]())
        self.assertIn("unit_contract", out)


class TestMeshTool(unittest.TestCase):
    """AI 产物 -> 3D 必须能从 MCP 工具面直接调起（模型自己会用的就是这一层）。"""

    def test_build_3d_model_writes_files_and_reports_reconciliation(self):
        import tempfile as _tf

        from src.McpServer.tools import mesh_tools

        captured: Dict[str, Any] = {}

        class FakeMcp:
            def tool(self):
                def deco(fn):
                    captured[fn.__name__] = fn
                    return fn
                return deco

        mesh_tools.register_mesh_tools(FakeMcp())
        dsl = DSL_MCP
        with _tf.TemporaryDirectory() as d:
            out = asyncio.run(captured["build_3d_model"](script=dsl, formats="scene,obj,glb",
                                                          out_dir=d))
            data = json.loads(out)
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["units"], "m")
            self.assertTrue(data["stats"]["watertight_all"])
            self.assertTrue((Path(d) / "model.scene.json").exists())
            self.assertTrue((Path(d) / "model.glb").exists())
            self.assertGreater(data["stats"]["triangles"], 300)
            sc = json.loads((Path(d) / "model.scene.json").read_text(encoding="utf-8"))
            hosts = {n["semantic"].get("host_wall") for n in sc["nodes"] if n["kind"] == "door"}
            self.assertEqual(hosts, {"W-A", "W-C", "W-G"})

    def test_blockers_stop_geometry_output(self):
        from src.McpServer.tools import mesh_tools

        captured: Dict[str, Any] = {}

        class FakeMcp:
            def tool(self):
                def deco(fn):
                    captured[fn.__name__] = fn
                    return fn
                return deco

        mesh_tools.register_mesh_tools(FakeMcp())
        dsl = ('project("x", unit="mm")\nlevel("1F", elevation=0, height=3000)\n'
               'grid_axis("A", x=0)\ngrid_axis("B", x=3000)\ngrid_axis("1", y=0)\n'
               'wall("W", ("A", "1"), ("B", "1"), 200, "未登记材料")\nemit()')
        out = asyncio.run(captured["build_3d_model"](script=dsl))
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertTrue(data["requires_human_decision"])


class TestPrintTool(unittest.TestCase):
    def test_plan_3d_print_emits_mm_and_reports_plates(self):
        from src.McpServer.tools import mesh_tools

        captured: Dict[str, Any] = {}

        class FakeMcp:
            def tool(self):
                def deco(fn):
                    captured[fn.__name__] = fn
                    return fn
                return deco

        mesh_tools.register_mesh_tools(FakeMcp())
        import tempfile
        from pathlib import Path as _P

        with tempfile.TemporaryDirectory() as d:
            out = asyncio.run(captured["plan_3d_print"](script=DSL_MCP, scale="1:50",
                                                       printer="voron_350", out_dir=d))
            data = json.loads(out)
            self.assertTrue(data["ok"], data.get("blockers"))
            self.assertEqual(data["units"], "mm")
            self.assertGreater(data["stats"]["pieces"], 30)
            self.assertTrue(data["stats"]["watertight_all"])
            plate0 = _P(d) / "model_plate01.3mf"
            self.assertTrue(plate0.exists())
            from src.Mesh3D import printing as MP

            rd = MP.read_3mf(plate0)
            self.assertEqual(rd["units"], "millimeter")
            self.assertEqual(rd["metadata"]["PrintScale"], "1:50")
            self.assertTrue(all(abs(t[1]) < 1e-9 for t in
                                [b["transform"] for b in rd["build"]]),
                            "排版旋转应已烘进几何，transform 只留平移")


class TestDslTool(unittest.TestCase):
    def test_compile_and_validate_dsl_returns_plan(self):
        from src.McpServer.tools import dsl_tools

        captured = {}

        class FakeMcp:
            def tool(self):
                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        dsl_tools.register_dsl_tools(FakeMcp())
        dsl = (ROOT / "examples" / "mecha_room.dsl").read_text(encoding="utf-8")
        out = asyncio.run(captured["fn"](script=dsl))
        data = json.loads(out)
        self.assertEqual(data["blocker_count"], 0)
        self.assertGreater(data["issue_count"], 0, "示例应暴露至少一条人工决策项")
        self.assertIn("plan_hash", data["revit_plan"])
        self.assertEqual(data["revit_plan"]["counts"]["openings"], 8)

    def test_malicious_dsl_is_rejected_not_run(self):
        from src.McpServer.tools import dsl_tools

        captured = {}

        class FakeMcp:
            def tool(self):
                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        dsl_tools.register_dsl_tools(FakeMcp())
        marker = Path("/tmp/ai_revit_mcp_escape_marker")
        if marker.exists():
            marker.unlink()
        with self.assertRaises(Exception):
            asyncio.run(captured["fn"](script=f'import os\nos.system("touch {marker}")\nemit()'))
        self.assertFalse(marker.exists(), "DSL 竟然逃逸出宿主进程")


if __name__ == "__main__":
    unittest.main(verbosity=2)
