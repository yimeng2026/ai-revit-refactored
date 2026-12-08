# -*- coding: utf-8 -*-
"""test_print_gate.py — Print3D 发送前安全门回归测试。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from src.Print3D.gate import PrintGate, GateError, sha256_file


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t
    def now(self):
        return self.t
    def advance(self, dt):
        self.t += dt


class TestPrintGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plan = Path(self.tmp.name) / "mecha_room_print_plan.json"
        self.plan.write_text(json.dumps({"schema": "ai-revit.printplan/1", "stats": {"pieces": 47}}),
                             encoding="utf-8")
        self.clock = Clock()
        self.gate = PrintGate(str(Path(self.tmp.name) / "gate.json"), now=self.clock.now,
                              approval_ttl=1800)
        self.calls = []

    def _sender_ok(self, task_id, path):
        self.calls.append(task_id)
        return {"status": "ok"}

    def _sender_timeout(self, task_id, path):
        self.calls.append(task_id)
        raise TimeoutError("printer ack timeout")

    def tearDown(self):
        self.tmp.cleanup()

    def test_happy_path_sends_once(self):
        self.gate.approve("T1", str(self.plan))
        r = self.gate.dispatch("T1", str(self.plan), self._sender_ok)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(self.calls), 1)

    def test_file_change_invalidates_approval(self):
        self.gate.approve("T1", str(self.plan))
        self.plan.write_text(json.dumps({"schema": "ai-revit.printplan/1", "stats": {"pieces": 99}}),
                             encoding="utf-8")  # 改动一字节也算
        with self.assertRaises(GateError):
            self.gate.dispatch("T1", str(self.plan), self._sender_ok)
        self.assertEqual(self.calls, [], "改动后绝不应触发发送")

    def test_expiry_invalidates_approval(self):
        self.gate.approve("T1", str(self.plan))
        self.clock.advance(1801)  # 超过 TTL
        with self.assertRaises(GateError):
            self.gate.dispatch("T1", str(self.plan), self._sender_ok)

    def test_timeout_records_unknown_and_never_replays(self):
        self.gate.approve("T1", str(self.plan))
        r = self.gate.dispatch("T1", str(self.plan), self._sender_timeout)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(len(self.calls), 1)
        # 再次 dispatch：不得自动重发，sender 不再被调用
        r2 = self.gate.dispatch("T1", str(self.plan), self._sender_ok)
        self.assertFalse(r2["replayed"])
        self.assertEqual(r2["status"], "unknown")
        self.assertEqual(len(self.calls), 1, "unknown 结果绝不自动重发")

    def test_successful_send_is_single_shot(self):
        self.gate.approve("T1", str(self.plan))
        self.gate.dispatch("T1", str(self.plan), self._sender_ok)
        self.gate.dispatch("T1", str(self.plan), self._sender_ok)
        self.assertEqual(len(self.calls), 1, "已成功也不重复投递")

    def test_reconcile_requires_human_and_only_for_unknown(self):
        self.gate.approve("T1", str(self.plan))
        self.gate.dispatch("T1", str(self.plan), self._sender_timeout)
        d = self.gate.reconcile("T1", "failed")
        self.assertEqual(d["status"], "failed")
        # 非 unknown 不能再对账
        with self.assertRaises(GateError):
            self.gate.reconcile("T1", "ok")

    def test_approve_missing_plan_raises(self):
        with self.assertRaises(GateError):
            self.gate.approve("T9", str(Path(self.tmp.name) / "nope.json"))

    def test_state_persists_across_restart(self):
        self.gate.approve("T1", str(self.plan))
        self.gate.dispatch("T1", str(self.plan), self._sender_timeout)
        # 新实例读同一 store：unknown 记录仍在，不重发
        g2 = PrintGate(str(Path(self.tmp.name) / "gate.json"), now=self.clock.now, approval_ttl=1800)
        calls2 = []
        def sender(task_id, path):
            calls2.append(task_id); return {"status": "ok"}
        r = g2.dispatch("T1", str(self.plan), sender)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(calls2, [], "重启后仍不得自动重发 unknown")


if __name__ == "__main__":
    unittest.main(verbosity=2)
