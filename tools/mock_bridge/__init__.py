"""Contract-faithful mock of the Revit BridgeServer (stdlib only).

镜像 src/BridgeServer/Api/BridgeServer.cs 的对外契约，用于在没有 Revit / 没有 Windows 的机器上
跑通并回归验证 tools/verify_revit/ 里的验收脚本。它**不是** Revit，不能替代阶段一真机验收；
未实现的端点见 server.MockBridge.meta()["notImplemented"]。
"""

from .server import MockBridge, sample_model, serve

__all__ = ["MockBridge", "sample_model", "serve"]
