"""FastMCP server supporting stdio (default for Claude/Cursor) and SSE/HTTP (Docker)."""

from __future__ import annotations

import argparse
import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import yaml
from dotenv import load_dotenv

# mcp 2.x 把 FastMCP 改名成 MCPServer（requirements 里是 mcp>=1.0.0，两条都得能跑）。
try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as FastMCP
except ModuleNotFoundError:  # mcp 1.x
    try:
        from mcp.server.fastmcp import FastMCP
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise ModuleNotFoundError(
            f"{exc}\n本仓库需要 mcp 1.x（mcp.server.fastmcp）或 mcp 2.x（mcp.server.mcpserver）。"
            " 试 python -m pip install 'mcp>=1.0'。") from None

from .revit_api import RevitApiClient
from .tools.dsl_tools import register_dsl_tools
from .tools.mesh_tools import register_mesh_tools
from .tools.query_tools import register_query_tools
from .tools.write_tools import register_write_tools

load_dotenv()

_client: RevitApiClient | None = None


def load_config(path: str | None = None) -> dict:
    cfg_path = path or os.getenv("MCP_CONFIG_PATH", "/app/config/mcp_config.yaml")
    if os.path.exists(cfg_path):
        raw = os.path.expandvars(open(cfg_path, encoding="utf-8").read())
        return yaml.safe_load(raw) or {}
    return {
        "server": {"name": "AI Revit MCP Server"},
        "revit": {
            "host": os.getenv("REVIT_HOST", "127.0.0.1"),
            "http_port": int(os.getenv("REVIT_HTTP_PORT", "9876")),
            "token": os.getenv("REVIT_TOKEN", ""),
        },
        "logging": {"level": os.getenv("LOG_LEVEL", "INFO")},
    }


def get_client() -> RevitApiClient:
    global _client
    if _client is None:
        cfg = load_config()
        r = cfg.get("revit", {})
        _client = RevitApiClient(
            host=r.get("host"),
            port=int(r.get("http_port", 9876)),
            token=r.get("token", ""),
        )
    return _client


@asynccontextmanager
async def lifespan(_app: FastMCP) -> AsyncIterator[None]:
    get_client()
    yield


def create_server() -> FastMCP:
    cfg = load_config()
    lvl_name = str(cfg.get("logging", {}).get("level", "INFO")).upper()
    logging.basicConfig(
        level=getattr(logging, lvl_name, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    mcp = FastMCP(cfg.get("server", {}).get("name", "AI Revit MCP Server"), lifespan=lifespan)
    register_query_tools(mcp, get_client)
    register_write_tools(mcp, get_client)
    register_dsl_tools(mcp)
    register_mesh_tools(mcp)
    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Revit MCP Server")
    parser.add_argument("--transport", choices=["stdio", "sse", "streamable-http"], default="stdio")
    args = parser.parse_args()
    mcp = create_server()
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
