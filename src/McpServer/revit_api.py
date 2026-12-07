"""Async HTTP client for Revit BridgeServer."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import httpx


class RevitApiClient:
    """Loopback/LAN HTTP client communicating with Revit BridgeServer."""

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        token: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.host = host or os.getenv("REVIT_HOST", "127.0.0.1")
        self.port = port or int(os.getenv("REVIT_HTTP_PORT", "9876"))
        self.token = token if token is not None else os.getenv("REVIT_TOKEN", "")
        self.base_url = f"http://{self.host}:{self.port}"
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self._headers(), timeout=self.timeout) as client:
            resp = await client.get(path, params=params)
            resp.raise_for_status()
            return resp.json()

    async def post(self, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self._headers(), timeout=self.timeout) as client:
            resp = await client.post(path, json=payload or {})
            resp.raise_for_status()
            return resp.json()
