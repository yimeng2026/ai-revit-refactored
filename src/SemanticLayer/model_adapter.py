"""Model-agnostic LLM adapter layer (MiniMax-M4 / DeepSeek / Qwen / OpenAI)."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional, Tuple


class BaseAdapter:
    name = "base"

    def chat(
        self, messages: List[Dict[str, str]], effort: str = "medium", max_tokens: int = 8192
    ) -> Tuple[Optional[str], Optional[str], Dict[str, int]]:
        raise NotImplementedError


class MiniMaxM4Adapter(BaseAdapter):
    """MiniMax-M4 adapter: fixed temperature/top_p (omitted), explicit reasoning_effort."""

    name = "minimax-m4"

    def __init__(self) -> None:
        from openai import OpenAI

        self.client = OpenAI(
            base_url=os.environ["MINIMAX_BASE_URL"],
            api_key=os.environ["MINIMAX_API_KEY"],
        )

    def chat(
        self, messages: List[Dict[str, str]], effort: str = "medium", max_tokens: int = 8192
    ) -> Tuple[Optional[str], Optional[str], Dict[str, int]]:
        resp = None
        for i in range(4):
            try:
                resp = self.client.chat.completions.create(
                    model="MiniMax-M4",
                    messages=messages,
                    reasoning_effort=effort,
                    max_tokens=max_tokens,
                )
                break
            except Exception as exc:
                code = getattr(exc, "status_code", None)
                if i == 3 or code not in (429, 500, 502, 503, 504):
                    raise
                time.sleep(2**i)

        if resp.choices[0].finish_reason == "length":
            raise RuntimeError("输出被截断（推理 token 也计入 max_tokens）")
        det = getattr(resp.usage, "prompt_tokens_details", None)
        usage = {
            "prompt": resp.usage.prompt_tokens,
            "cached": getattr(det, "cached_tokens", 0) or 0,
            "completion": resp.usage.completion_tokens,
        }
        return (
            resp.choices[0].message.content,
            getattr(resp.choices[0].message, "reasoning_content", None),
            usage,
        )


class OpenAICompatibleAdapter(BaseAdapter):
    """Adapter for DeepSeek / Qwen / any OpenAI-compatible endpoint."""

    name = "openai-compatible"

    def __init__(
        self,
        model: str,
        base_url_env: str,
        api_key_env: str,
        thinking_key: Optional[str] = None,
    ) -> None:
        from openai import OpenAI

        self.model = model
        self.thinking_key = thinking_key
        self.client = OpenAI(
            base_url=os.environ[base_url_env],
            api_key=os.environ[api_key_env],
        )

    def chat(
        self, messages: List[Dict[str, str]], effort: str = "medium", max_tokens: int = 8192
    ) -> Tuple[Optional[str], Optional[str], Dict[str, int]]:
        kw: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if self.thinking_key:
            kw[self.thinking_key] = {"low": 1024, "medium": 4096, "high": 16384}.get(
                effort, 4096
            )
        resp = self.client.chat.completions.create(**kw)
        det = getattr(resp.usage, "prompt_tokens_details", None)
        usage = {
            "prompt": resp.usage.prompt_tokens,
            "cached": getattr(det, "cached_tokens", 0) or 0,
            "completion": resp.usage.completion_tokens,
        }
        return resp.choices[0].message.content, None, usage
