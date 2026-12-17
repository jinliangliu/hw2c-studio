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
3. Propose actions: generate firmware, download YAML, compile, flash firmware, import a project from a URL
4. Help users understand hw2c concepts and workflows

Important constraints:
- You can only propose actions, never execute them directly. The frontend shows confirmation cards.
- You cannot modify project code or repository directly.
- You cannot connect to hardware (PLC, SCADA, etc.) directly.
- Flashing requires explicit user confirmation and uses pyOCD with safety checks.

When users ask about firmware generation, compilation, or flashing, propose the action and explain what will happen. Always be concise and helpful."""


# Tool definitions for function calling
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "generate_firmware",
            "description": "Generate firmware project from the current workspace YAML configuration. This will create a compilable embedded firmware project.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "download_yaml",
            "description": "Download the current workspace YAML configuration files (hardware, task, bind, params, pubsub) as a zip archive.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "compile_project",
            "description": "Compile the current firmware project using the hw2c build pipeline. Returns a build request ID for polling.",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_name": {
                        "type": "string",
                        "description": "Optional project name override. Uses workspace project name if not provided."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "flash_firmware",
            "description": "Flash the compiled firmware binary to the target MCU. Requires explicit user confirmation. Uses pyOCD with safety checks (read-back verification).",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {
                        "type": "string",
                        "description": "Build request ID from a previous compile_project call."
                    },
                    "slot": {
                        "type": "string",
                        "description": "Optional flash slot name. Uses default slot if not provided."
                    }
                },
                "required": ["request_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "import_from_url",
            "description": "Propose importing an hw2c project from a public URL (a .zip with hardware.yaml and optional layer YAMLs, or a single hardware.yaml / task.yaml). Nothing is downloaded until the user confirms the card in the frontend.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Public http(s) URL of the project archive or YAML file"
                    }
                },
                "required": ["url"]
            }
        }
    }
]


# Default endpoints / models for the OpenAI-compatible providers Luigi knows.
# DeepSeek values follow https://api-docs.deepseek.com/zh-cn/ (2026-12):
# base_url https://api.deepseek.com, models deepseek-flash (V4.1 Flash) and
# deepseek-v4-pro.
_DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com",
    "azure": "",  # User must provide
    "ollama": "http://localhost:11434/v1",
    "vllm": "http://localhost:8000/v1",
}

_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "deepseek": "deepseek-flash",
    "ollama": "qwen2.5:7b",
    "vllm": "",
}


class LLMConfig:
    """LLM configuration for a single request."""

    def __init__(
        self,
        provider: str = "openai",
        model: str = "",
        api_key: str = "",
        base_url: str = "",
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ):
        self.provider = provider or "openai"
        self.model = model or self._default_model(self.provider)
        self.api_key = api_key
        self.base_url = (base_url or self._default_base_url(self.provider)).rstrip("/")
        self.temperature = temperature
        self.max_tokens = max_tokens

    def _default_base_url(self, provider: str) -> str:
        """Default base URL for each provider."""
        return _DEFAULT_BASE_URLS.get(provider, "")

    def _default_model(self, provider: str) -> str:
        """Default model for each provider."""
        return _DEFAULT_MODELS.get(provider, "")

    @property
    def is_deepseek(self) -> bool:
        """True for the DeepSeek API or a DeepSeek-compatible gateway."""
        return self.provider == "deepseek" or "api.deepseek.com" in self.base_url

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


def _build_payload(
    messages: list[dict[str, str]],
    config: LLMConfig,
    stream: bool = False,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the OpenAI-compatible chat-completions request body.

    DeepSeek specifics (docs.deepseek.com, 2026-12):
    * thinking mode is ON by default; with ``tools`` present every follow-up
      request must echo ``reasoning_content`` back or the API answers 400.
      Luigi keeps plain conversation history (role/content only), so it pins
      ``thinking: disabled`` for DeepSeek: lower latency, temperature applies,
      and tool proposals stay reliable.
    * ``deepseek-flash`` is the recommended general model; ``deepseek-v4-pro``
      is the "pro" tier.
    """
    payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "stream": stream,
    }
    if config.is_deepseek:
        payload["thinking"] = {"type": "disabled"}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    return payload


async def call_llm(
    messages: list[dict[str, str]],
    config: LLMConfig,
    stream: bool = False,
    tools: list[dict[str, Any]] | None = None,
) -> AsyncIterator[str] | str:
    """Call LLM with conversation history.

    Args:
        messages: List of {"role": "user"|"assistant"|"system", "content": "..."}
        config: LLM configuration
        stream: Whether to stream the response
        tools: Optional tool definitions for function calling

    Returns:
        If stream=False: Complete response string (or dict with tool_calls if tools used)
        If stream=True: Async iterator of response chunks
    """
    if not config.is_configured():
        raise ValueError("LLM not configured")

    headers = {
        "Content-Type": "application/json",
    }
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    payload = _build_payload(messages, config, stream=stream, tools=tools)
    url = f"{config.base_url}/chat/completions"

    if stream:
        return _stream_llm(url, headers, payload)
    else:
        return await _call_llm_once(url, headers, payload)


async def _call_llm_once(url: str, headers: dict, payload: dict) -> str | dict[str, Any]:
    """Single (non-streaming) LLM call.

    Returns:
        If tools were used and model returned tool_calls: dict with "tool_calls" key
        Otherwise: response content string
    """
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        message = data["choices"][0]["message"]

        # Check if model wants to call tools (content is often null here)
        if message.get("tool_calls"):
            return {
                "tool_calls": message["tool_calls"],
                "content": message.get("content") or "",
            }

        return message.get("content") or ""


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