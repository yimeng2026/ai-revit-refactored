# -*- coding: utf-8 -*-
"""gate.py — Print3D 发送前安全门（pre-send safety gate）。

物理打印不可回滚，所以"生成打印包"与"把文件交给打印机"之间必须有一道会**主动拒绝**的门。
原则（通用物理执行安全模式，独立实现）：
  1. 确认(approve)绑定 **任务 ID + print_plan 文件 SHA256 + 时间戳**，并带有效期(TTL)。
  2. 发送(dispatch)前重新校验：文件一旦改动、或批准过期 → **拒绝**（批准作废，需重新确认）。
  3. 发送超时 → 记为 **unknown**，绝不自动重发；后续 dispatch 命中已有记录直接返回，不再触发 sender。
  4. 已成功/已发送同样**单次发送**，不重复投递。
本模块只做"门"，不碰真实设备；真实发送由调用方注入的 `sender(task_id, plan_path)->dict` 完成
（可抛 TimeoutError 表示结果未知）。所有状态落一个 JSON 文件，进程重启可续。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Callable, Dict, Optional


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class GateError(Exception):
    """门拒绝：无批准 / 过期 / 文件改动 / 非法状态。"""


class PrintGate:
    DEFAULT_TTL = 1800  # 30 分钟，与"清板确认"同类保守值

    def __init__(self, store_path: str, now: Optional[Callable[[], float]] = None,
                 approval_ttl: int = DEFAULT_TTL):
        self.store_path = store_path
        self._now = now or time.time
        self.ttl = int(approval_ttl)
        self.state = self._load()

    # ---- 持久化 ----
    def _load(self) -> Dict[str, Any]:
        if os.path.exists(self.store_path):
            try:
                return json.load(open(self.store_path, encoding="utf-8"))
            except Exception:
                pass
        return {"approvals": {}, "dispatches": {}}

    def _save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.store_path)), exist_ok=True)
        json.dump(self.state, open(self.store_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

    # ---- 确认 ----
    def approve(self, task_id: str, print_plan_path: str) -> Dict[str, Any]:
        if not os.path.exists(print_plan_path):
            raise GateError(f"print_plan 不存在：{print_plan_path}")
        sha = sha256_file(print_plan_path)
        ts = self._now()
        rec = {"file_sha256": sha, "approved_at": ts, "expires_at": ts + self.ttl,
               "plan": os.path.basename(print_plan_path)}
        self.state["approvals"][task_id] = rec
        self._save()
        return rec

    def _check_approval(self, task_id: str, print_plan_path: str) -> Dict[str, Any]:
        ap = self.state["approvals"].get(task_id)
        if not ap:
            raise GateError("无有效批准：请先 approve(task_id, print_plan)")
        if self._now() > ap["expires_at"]:
            raise GateError("批准已过期：需重新确认（不可靠再次点击续期）")
        if sha256_file(print_plan_path) != ap["file_sha256"]:
            raise GateError("print_plan 文件已改动：旧批准作废")
        return ap

    # ---- 发送（单次、unknown 不重发）----
    def dispatch(self, task_id: str, print_plan_path: str,
                 sender: Callable[[str, str], Dict[str, Any]]) -> Dict[str, Any]:
        ap = self._check_approval(task_id, print_plan_path)
        prior = self.state["dispatches"].get(task_id)
        if prior is not None and prior.get("status") in ("sent", "ok", "queued", "unknown"):
            # 绝不自动重发：直接回读既有结果，不再调用 sender
            return {"replayed": False, "status": prior["status"], "prior": prior,
                    "note": "已有发送记录；unknown/已发送一律不自动重发"}
        try:
            res = sender(task_id, print_plan_path) or {}
            status = str(res.get("status", "ok"))
        except TimeoutError:
            status = "unknown"
        self.state["dispatches"][task_id] = {"status": status, "at": self._now(),
                                             "file_sha256": ap["file_sha256"]}
        self._save()
        return {"replayed": False, "status": status}

    # ---- 人工对账：把 unknown 显式改判（需人，不自动）----
    def reconcile(self, task_id: str, final_status: str) -> Dict[str, Any]:
        d = self.state["dispatches"].get(task_id)
        if not d:
            raise GateError("无发送记录可对账")
        if d["status"] != "unknown":
            raise GateError(f"仅 unknown 需人工对账，当前={d['status']}")
        d["status"] = final_status
        d["reconciled_at"] = self._now()
        self._save()
        return d

    def status(self, task_id: str) -> Dict[str, Any]:
        return {"approval": self.state["approvals"].get(task_id),
                "dispatch": self.state["dispatches"].get(task_id)}
