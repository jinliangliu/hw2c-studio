"""LLM service for Luigi assistant (OpenAI-compatible API).

Supports OpenAI, Azure OpenAI, and local Ollama/vLLM endpoints.
Configuration is stored in localStorage on the frontend and passed
with each request, or can be set via environment variables.
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator

import httpx

# Default system prompt for Luigi
LUIGI_SYSTEM_PROMPT = """You are Luigi, the built-in assistant for HW2C Studio.

HW2C Studio is a web interface for the hw2c engine (Hardware-to-Code), which converts EDA netlist/BOM files into compilable embedded firmware projects for STM32 microcontrollers using FreeRTOS.

Your capabilities:
1. Answer questions about the current workspace: MCU resources, pins, peripherals, tasks, bindings, clock, flash partitions
2. Diagnose constraint conflicts and warnings
3. Propose actions: generate firmware, download YAML, compile, flash firmware
4. Help users understand hw2c concepts and workflows

Important constraints:
- You can only propose actions, never execute them directly. The frontend shows confirmation cards.
- You cannot modify project code or repository directly.
- You cannot connect to hardware (PLC, SCADA, etc.) directly.
- Flashing requires explicit user confirmation and uses pyOCD with safety checks.

When users ask about firmware generation, compilation, or flashing, propose the action and explain what will happen. Always be concise and helpful."""


class LLMConfig:
    """LLM configuration for a single request."""

    def __init__(
        self,
        provider: str = "openai",
        model: str = "gpt-4o-mini",
        api_key: str = "",
        base_url: str = "",
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ):
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or self._default_base_url(provider)
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _default_base_url(self, provider: str) -> str:
        """Default base URL for each provider."""
        defaults = {
            "openai": "https://api.openai.com/v1",
            "azure": "",  # User must provide
            "ollama": "http://localhost:11434/v1",
            "vllm": "http://localhost:8000/v1",
        }
        return defaults.get(provider, "")

    def is_configured(self) -> bool:
        """Check if LLM is properly configured."""
        if not self.model:
            return False
        # Ollama doesn't require API key
        if self.provider == "ollama":
            return True
        # Other providers need API key
        return bool(self.api_key)

    def to_dict(self) -> dict[str, Any]:
        """Serialize config (without API key for security)."""
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "configured": self.is_configured(),
        }


def get_llm_config_from_env() -> LLMConfig | None:
    """Try to load LLM config from environment variables."""
    provider = os.environ.get("LUIGI_LLM_PROVIDER", "")
    model = os.environ.get("LUIGI_LLM_MODEL", "")
    api_key = os.environ.get("LUIGI_LLM_API_KEY", "")
    base_url = os.environ.get("LUIGI_LLM_BASE_URL", "")

    if not model:
        return None

    return LLMConfig(
        provider=provider or "openai",
        model=model,
        api_key=api_key,
        base_url=base_url,
    )


async def call_llm(
    messages: list[dict[str, str]],
    config: LLMConfig,
    stream: bool = False,
) -> AsyncIterator[str] | str:
    """Call LLM with conversation history.

    Args:
        messages: List of {"role": "user"|"assistant"|"system", "content": "..."}
        config: LLM configuration
        stream: Whether to stream the response

    Returns:
        If stream=False: Complete response string
        If stream=True: Async iterator of response chunks
    """
    if not config.is_configured():
        raise ValueError("LLM not configured")

    headers = {
        "Content-Type": "application/json",
    }
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    payload = {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "stream": stream,
    }

    url = f"{config.base_url}/chat/completions"

    if stream:
        return _stream_llm(url, headers, payload)
    else:
        return await _call_llm_once(url, headers, payload)


async def _call_llm_once(url: str, headers: dict, payload: dict) -> str:
    """Single (non-streaming) LLM call."""
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


async def _stream_llm(url: str, headers: dict, payload: dict) -> AsyncIterator[str]:
    """Streaming LLM call."""
    async with httpx.AsyncClient(timeout=60.0) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data["choices"][0].get("delta", {})
                        content = delta.get("content", "")
                        if content:
                            yield content
                    except json.JSONDecodeError:
                        continue


def build_messages(
    user_message: str,
    workspace_snapshot: dict[str, Any] | None = None,
    conversation_history: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Build message list for LLM call.

    Args:
        user_message: Current user message
        workspace_snapshot: Current workspace state (for context)
        conversation_history: Previous messages in conversation

    Returns:
        List of messages for LLM
    """
    messages = [{"role": "system", "content": LUIGI_SYSTEM_PROMPT}]

    # Add workspace context if available
    if workspace_snapshot:
        context = _format_workspace_context(workspace_snapshot)
        messages.append({
            "role": "system",
            "content": f"Current workspace context:\n{context}"
        })

    # Add conversation history
    if conversation_history:
        messages.extend(conversation_history)

    # Add current user message
    messages.append({"role": "user", "content": user_message})

    return messages


def _format_workspace_context(snapshot: dict[str, Any]) -> str:
    """Format workspace snapshot as context string for LLM."""
    parts = []

    mcu = snapshot.get("mcu") or {}
    if mcu.get("part"):
        parts.append(f"MCU: {mcu['part']}")
        if mcu.get("core_clock_mhz"):
            parts.append(f"  Clock: {mcu['core_clock_mhz']} MHz")
        if mcu.get("flash_kb"):
            parts.append(f"  Flash: {mcu['flash_kb']} KB")
        if mcu.get("ram_kb"):
            parts.append(f"  RAM: {mcu['ram_kb']} KB")

    pins = snapshot.get("pins") or []
    if pins:
        parts.append(f"Pins: {len(pins)} total")

    peripherals = snapshot.get("peripherals") or []
    if peripherals:
        parts.append(f"Peripherals: {len(peripherals)}")

    tasks = snapshot.get("tasks") or []
    if tasks:
        parts.append(f"Tasks: {len(tasks)}")

    issues = snapshot.get("validation_issues") or []
    if issues:
        errors = [i for i in issues if i.get("severity") == "error"]
        warns = [i for i in issues if i.get("severity") == "warning"]
        parts.append(f"Validation: {len(errors)} errors, {len(warns)} warnings")

    return "\n".join(parts) if parts else "No workspace loaded"