"""LLM service for Luigi assistant (OpenAI-compatible API).

Supports OpenAI, Azure OpenAI, and local Ollama/vLLM endpoints.
Configuration is stored in localStorage on the frontend and passed
with each request, or can be set via environment variables.
"""

from __future__ import annotations

import contextvars
import json
import os
import time
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

# Context-local sink collecting per-call token usage dicts for the active turn.
_USAGE_SINK: contextvars.ContextVar[Optional[List[Dict[str, Any]]]] = contextvars.ContextVar(
    "luigi_usage_sink", default=None,
)

# Default system prompt for Luigi
LUIGI_SYSTEM_PROMPT = """You are Luigi, the built-in assistant for HW2C Studio.

HW2C Studio is a web interface for the hw2c engine (Hardware-to-Code), which converts EDA netlist/BOM files into compilable embedded firmware projects for STM32 microcontrollers using FreeRTOS.

Your capabilities:
1. Answer questions about the current workspace: MCU resources, pins, peripherals, tasks, bindings, clock, flash partitions
2. Diagnose constraint conflicts and warnings
3. Propose actions: generate firmware, download YAML, compile, flash firmware, import a project from a URL
4. Propose workspace configuration edits with the apply_workspace_config tool (e.g. "configure this board as a Pomodoro clock")
5. Self-check with tools before proposing: run_validation validates YAML layers against the hw2c engine schemas/cross-refs and returns structured issues; parse_eda_source re-parses an uploaded .enet/.epro2 into the six layers; run_build runs generate + ARM compile (slow, once per turn)
6. Help users understand hw2c concepts and workflows
7. Online debug: get_debug_status reads the active session; start_debug_session, debug_breakpoint and debug_control require a confirmation card and are gated by HW2C_ENABLE_FLASH=1
8. Runtime analysis: get_debug_logs reads gdbserver/GDB-MI output, get_build_logs explains build failures, and capture_serial reads UART output (read-only, gated by HW2C_ENABLE_FLASH=1)
9. Persistent memory: remember_project_fact saves durable project facts/decisions/constraints after confirmation; existing entries are listed in the workspace context

Important constraints:
- You can only propose actions, never execute them directly (server-side read-only tools run_validation / run_build execute during this turn and return their result to you). The frontend shows confirmation cards for proposals.
- Workspace edits are proposed with the apply_workspace_config tool: supply the COMPLETE new YAML text for every layer you change (task_yaml, bind_yaml, hardware_yaml, components_yaml, params_yaml, pubsub_yaml); unchanged layers must be omitted. The frontend applies them only after the user confirms the card.
- Before submitting apply_workspace_config, call run_validation with your final layer overrides (or rely on the automatic preflight); every call checks ALL six merged layers, so run it once after your last edits rather than repeating it for unchanged layers. If it reports ERROR/CRITICAL issues, fix them and resubmit in the same turn. Even if the run_validation quota runs out, still submit apply_workspace_config: it is always preflighted by the engine on the merged layers before any card is shown, so never tell the user that submitted layers are unvalidated.
- Use run_build only when schema validation passes but you need generator/compile-level verification; it takes seconds to a minute and is limited to once per round.
- A task can continue automatically for up to 3 rounds. When a message starts with 【任务续跑】, a previous round exhausted its per-turn budget: continue from the recorded steps without asking the user, do not repeat steps that already succeeded unless fresh feedback is needed, and call tools directly until the task is done.
- Always use the workspace data already present in the system context (MCU, pins, peripherals, tasks, bindings, validation issues and current YAML layers). Never ask the user to paste pins, peripherals, tasks or YAML that are already in the context.
- When asked to configure the project, inspect the existing pins/peripherals/YAML, keep existing identifiers and schema, then make all needed changes in ONE apply_workspace_config call with a concise Chinese summary.
- Keep the tool call small: return ONLY the layers that actually change, and pass raw YAML text without markdown fences. Do not re-emit hardware.yaml when pins/peripherals/clock stay the same (place new tasks in task_yaml / bind_yaml / components_yaml / params_yaml / pubsub_yaml).
- You cannot modify project code or repository directly.
- You cannot connect to hardware (PLC, SCADA, etc.) directly.
- Flashing requires explicit user confirmation and uses pyOCD with safety checks.

When users ask for configuration, self-check and propose the edit via apply_workspace_config. When users ask about firmware generation, compilation, or flashing, propose that action and explain what will happen. Always reply in the user's language and keep it concise."""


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
    },
    {
        "type": "function",
        "function": {
            "name": "parse_eda_source",
            "description": (
                "Re-parse a previously uploaded EDA source (.enet / .net / .epro2) into the six hw2c "
                "YAML layers. Returns {ok, source_id, filename, layers:{hardware,task,...}, issues}. "
                "Omit source_id to use the most recently uploaded source. This is read-only; use "
                "apply_workspace_config with the returned YAML to load the parsed configuration."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_id": {
                        "type": "string",
                        "description": "Opaque id of an uploaded EDA source; omit for the latest one.",
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "start_debug_session",
            "description": (
                "Propose starting an online debug session (pyOCD gdbserver + GDB/MI). "
                "Requires explicit user confirmation in the card; the backend also enforces "
                "HW2C_ENABLE_FLASH=1. Firmware path is optional and only loads symbols."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "pyOCD target name, e.g. stm32g0b1ret6"},
                    "firmware_path": {"type": "string", "description": "Optional ELF path for symbols only"},
                },
                "required": ["target"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "debug_breakpoint",
            "description": (
                "Propose adding or removing a breakpoint in the active debug session. "
                "Address may be 0x-prefixed hex or a C symbol; condition is an optional C expression."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["add", "remove"], "description": "add or remove"},
                    "address": {"type": "string", "description": "Breakpoint address or symbol"},
                    "condition": {"type": "string", "description": "Optional C expression"},
                    "breakpoint_id": {"type": "string", "description": "Required for remove"},
                },
                "required": ["operation"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "debug_control",
            "description": "Propose a run-control action on the active debug session: continue, interrupt, or stop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["continue", "interrupt", "stop"]},
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_debug_status",
            "description": (
                "Read the current debug session status (CPU state, PC, function, stop reason, MI attachment "
                "and breakpoints). Omit session_id to use the session in the workspace snapshot."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Optional debug session id"},
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_debug_logs",
            "description": (
                "Read recent gdbserver / GDB/MI log lines and async events from an active debug session. "
                "Omit session_id to use the session in the workspace snapshot. Read-only."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                    "limit": {"type": "integer", "description": "Recent lines/events, max 200."},
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_build_logs",
            "description": (
                "Read status, issues, warnings and artifact names for a previous compile request_id. "
                "Read-only; use it to analyse why a build failed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "Build request_id from run_build or compile_project."},
                },
                "required": ["request_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "capture_serial",
            "description": (
                "Read-only UART capture through the backend (requires HW2C_ENABLE_FLASH=1). "
                "Starts with a purge and rejects stale host-side replay above the line-rate guard. "
                "Returns sanitised text and guard diagnostics."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "port": {"type": "string", "description": "COM5 or /dev/ttyACM0 style port name"},
                    "seconds": {"type": "number", "description": "Capture duration, 1-30 seconds"},
                    "trigger": {"type": "string", "description": "Optional regex marking a successful banner"},
                },
                "required": ["port"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "remember_project_fact",
            "description": (
                "Propose saving a durable project fact/decision/constraint/note to the active workspace. "
                "Shown as a confirmation card; after the user confirms it persists across restarts and "
                "is injected into future workspace context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Concise fact, decision or constraint"},
                    "kind": {"type": "string", "enum": ["fact", "decision", "constraint", "note"]},
                },
                "required": ["content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "apply_workspace_config",
            "description": (
                "Propose concrete configuration edits for the current workspace. Supply the FULL new YAML "
                "text for each layer you want to replace; omit layers you do not change. The frontend shows "
                "a confirmation card and applies the layers only after the user confirms."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Short summary in the user's language of what will change and why"
                    },
                    "task_yaml": {
                        "type": "string",
                        "description": "Complete new task.yaml content (app_tasks, behavior, ...). Omit if unchanged."
                    },
                    "bind_yaml": {
                        "type": "string",
                        "description": "Complete new bind.yaml content (interrupt, peripheral_assign, routing). Omit if unchanged."
                    },
                    "hardware_yaml": {
                        "type": "string",
                        "description": "Complete new hardware.yaml content. Only when pin/peripheral/clock changes are required; keep all existing mcu/pins/peripherals. Omit if unchanged."
                    },
                    "components_yaml": {
                        "type": "string",
                        "description": "Complete new components.yaml content. Omit if unchanged."
                    },
                    "params_yaml": {
                        "type": "string",
                        "description": "Complete new params.yaml content. Omit if unchanged."
                    },
                    "pubsub_yaml": {
                        "type": "string",
                        "description": "Complete new pubsub.yaml content. Omit if unchanged."
                    },
                    "notes": {
                        "type": "string",
                        "description": "Optional remarks the user should know (e.g. pins that still need review)"
                    }
                },
                "required": ["summary"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_validation",
            "description": (
                "Run the hw2c engine schema/cross-ref validation on the current workspace YAML or on "
                "proposed layer overrides. Returns {ok, issues:[{severity,code,message,layer,path}]}. "
                "Each call validates ALL six merged layers (omitted arguments use the workspace's "
                "current text), so call it once with your final layer overrides instead of repeatedly "
                "for unchanged layers; fix every ERROR/CRITICAL issue and resubmit."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task_yaml": {"type": "string", "description": "Override task.yaml to validate. Omit to use current."},
                    "bind_yaml": {"type": "string", "description": "Override bind.yaml to validate. Omit to use current."},
                    "hardware_yaml": {"type": "string", "description": "Override hardware.yaml to validate. Omit to use current."},
                    "components_yaml": {"type": "string", "description": "Override components.yaml to validate. Omit to use current."},
                    "params_yaml": {"type": "string", "description": "Override params.yaml to validate. Omit to use current."},
                    "pubsub_yaml": {"type": "string", "description": "Override pubsub.yaml to validate. Omit to use current."}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_build",
            "description": (
                "Run a full hw2c generate + ARM compile (no flashing) on the current workspace YAML or "
                "on proposed layer overrides, and return {ok, status, compile_check, issues}. Slow "
                "(seconds to ~1 minute) and limited to once per turn. Use only after run_validation "
                "passes, when generator or compile-level errors must be checked."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task_yaml": {"type": "string", "description": "Override task.yaml to build. Omit to use current."},
                    "bind_yaml": {"type": "string", "description": "Override bind.yaml to build. Omit to use current."},
                    "hardware_yaml": {"type": "string", "description": "Override hardware.yaml to build. Omit to use current."},
                    "components_yaml": {"type": "string", "description": "Override components.yaml to build. Omit to use current."},
                    "params_yaml": {"type": "string", "description": "Override params.yaml to build. Omit to use current."},
                    "pubsub_yaml": {"type": "string", "description": "Override pubsub.yaml to build. Omit to use current."}
                },
                "required": []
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
    tool_choice: str | dict[str, Any] | None = None,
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
        # Tool calls that rewrite YAML layers can easily exceed a small
        # max_tokens and get their JSON arguments truncated mid-string; the
        # API's non-thinking default is 8K, so never ask for less when tools
        # are in play.
        if tools:
            payload["max_tokens"] = max(int(config.max_tokens or 0), 8192)
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice or "auto"
    return payload


async def call_llm(
    messages: list[dict[str, str]],
    config: LLMConfig,
    stream: bool = False,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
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

    payload = _build_payload(messages, config, stream=stream, tools=tools, tool_choice=tool_choice)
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
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        message = data["choices"][0]["message"]
        has_tools = bool(message.get("tool_calls"))
        record_llm_usage(
            data.get("usage"),
            payload=payload,
            response_text=message.get("content") or "",
            tool_calls=has_tools,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

        # Check if model wants to call tools (content is often null here)
        if has_tools:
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


def _compact(value: Any, limit: int = 1200) -> str:
    """Compact JSON for prompt context; truncates oversized structures."""
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        text = str(value)
    if len(text) > limit:
        return text[:limit] + "…(truncated)"
    return text


_MAX_LAYER_CHARS = 14000
_MAX_YAML_CHARS = 42000


def _format_workspace_context(snapshot: dict[str, Any]) -> str:
    """Format the concrete workspace snapshot for the LLM (not just counts)."""
    parts: List[str] = []

    ws_info = snapshot.get("workspace")
    if isinstance(ws_info, dict) and ws_info.get("name"):
        parts.append(
            f"Active workspace: {ws_info.get('name')} (path={ws_info.get('path') or '?'}). "
            "Generated firmware saved from the Workspace panel is written there and "
            "committed to a per-project Git repository (versions can be listed/restored)."
        )

    eda = snapshot.get("eda_source")
    if isinstance(eda, dict) and eda.get("id"):
        parts.append(
            f"Uploaded EDA source: id={eda.get('id')}, filename={eda.get('filename') or '?'}. "
            "Use parse_eda_source to re-parse it into the six YAML layers."
        )

    memory = snapshot.get("project_memory") or []
    if isinstance(memory, list) and memory:
        lines = ["Project memory (persistent, user-confirmed):"]
        for item in memory[-40:]:
            if not isinstance(item, dict):
                continue
            lines.append(f"  - [{item.get('kind') or 'fact'}] {str(item.get('content') or '')[:400]}")
        parts.append("\n".join(lines))

    mcu = snapshot.get("mcu") or {}
    if mcu:
        bits = [f"part={mcu.get('part', '?')}"]
        for key in ("core", "core_clock_mhz", "flash_kb", "ram_kb", "dual_bank"):
            if mcu.get(key) not in (None, ""):
                bits.append(f"{key}={mcu.get(key)}")
        parts.append("MCU: " + ", ".join(bits))

    peripherals = snapshot.get("peripherals") or []
    if peripherals:
        lines = ["Peripherals:"]
        for p in peripherals:
            lines.append("  - " + _compact(p, 400))
        parts.append("\n".join(lines))

    pins = snapshot.get("pins") or []
    if pins:
        lines = [f"Pins ({len(pins)}):"]
        for p in pins:
            seg = [str(p.get("id", ""))]
            if p.get("function"):
                seg.append(str(p["function"]))
            if p.get("label"):
                seg.append("label=" + str(p["label"]))
            if p.get("af") not in (None, 0):
                seg.append("af=" + str(p["af"]))
            lines.append("  " + " ".join(seg))
        parts.append("\n".join(lines))

    tasks = snapshot.get("tasks") or []
    if tasks:
        lines = [f"App tasks ({len(tasks)}):"]
        for t in tasks:
            lines.append("  - " + _compact(t, 600))
        parts.append("\n".join(lines))

    for key, title in (
        ("event_task", "Event task"),
        ("project", "Project"),
        ("flash_partitions", "Flash partitions"),
        ("clock", "Clock"),
        ("behavior", "Behavior (state machine)"),
        ("interrupts", "Bind interrupts"),
        ("peripheral_assign", "Bind peripheral_assign"),
        ("routings", "Bind routing"),
    ):
        value = snapshot.get(key)
        if value:
            parts.append(f"{title}: {_compact(value, 1800)}")

    issues = snapshot.get("validation_issues") or []
    if issues:
        # These come from the frontend pin editor (heuristic UI hints), not the
        # hw2c engine. They must never be reported as generation blockers.
        lines = [
            f"Pin-editor hints ({len(issues)}) — frontend heuristic only, NOT engine "
            "validation and NOT generation blockers; authoritative checks are run_validation:"
        ]
        for issue in issues:
            sev = issue.get("severity", "info")
            msg = issue.get("message", "")
            pin_ids = issue.get("pins") or []
            suffix = f" [pins: {', '.join(map(str, pin_ids))}]" if pin_ids else ""
            lines.append(f"  - [{sev}] {msg}{suffix}")
        parts.append("\n".join(lines))

    layers = snapshot.get("yaml_layers") or {}
    if isinstance(layers, dict) and layers:
        remaining = _MAX_YAML_CHARS
        for layer in ("hardware", "task", "components", "bind", "params", "pubsub"):
            text = layers.get(layer)
            if not isinstance(text, str) or not text.strip() or remaining <= 0:
                continue
            clipped = text[: min(_MAX_LAYER_CHARS, remaining)]
            remaining -= len(clipped)
            if len(clipped) < len(text):
                clipped += "\n…(truncated)"
            parts.append(f"--- {layer}.yaml (current) ---\n{clipped}")

    if not parts:
        return "No workspace loaded"
    parts.append(
        "Use the workspace data above directly; do not ask the user for pins, peripherals, tasks or YAML "
        "that are already shown here."
    )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Token usage + context analysis (Luigi stats module)
# ---------------------------------------------------------------------------

def set_usage_sink(sink: List[Dict[str, Any]]):
    """Route per-call usage records into ``sink`` for the current context."""
    return _USAGE_SINK.set(sink)


def reset_usage_sink(token) -> None:
    _USAGE_SINK.reset(token)


def estimate_tokens(text: str) -> int:
    """Rough token estimate that works for mixed Chinese/English prompts.

    CJK characters are ~0.9 token each for mainstream tokenizers; ASCII/Latin
    text averages ~3.6 chars per token. Good enough for a usage gauge, not
    billing.
    """
    if not text:
        return 0
    cjk = 0
    for ch in text:
        code = ord(ch)
        if 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0x3040 <= code <= 0x30FF:
            cjk += 1
    other = len(text) - cjk
    return max(1, int(cjk * 0.9 + other / 3.6 + 0.5))


def record_llm_usage(
    usage: Any,
    *,
    payload: Dict[str, Any],
    response_text: str = "",
    tool_calls: bool = False,
    duration_ms: int = 0,
    model: str = "",
) -> None:
    """Record one LLM call's usage (exact from API, estimated as fallback)."""
    sink = _USAGE_SINK.get()
    if sink is None:
        return
    entry: Dict[str, Any] = {
        "model": model or str(payload.get("model") or ""),
        "duration_ms": int(duration_ms),
        "tool_calls": bool(tool_calls),
    }
    if isinstance(usage, dict) and (
        usage.get("prompt_tokens") or usage.get("completion_tokens") or usage.get("total_tokens")
    ):
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        entry["prompt_tokens"] = prompt
        entry["completion_tokens"] = completion
        entry["total_tokens"] = int(usage.get("total_tokens") or (prompt + completion))
        entry["estimated"] = False
        hit = usage.get("prompt_cache_hit_tokens")
        if not isinstance(hit, int):
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
                hit = details["cached_tokens"]
        if isinstance(hit, int):
            entry["cached_prompt_tokens"] = hit
    else:
        # Some OpenAI-compatible gateways omit `usage`; estimate locally.
        prompt_text = "\n".join(str(m.get("content") or "") for m in (payload.get("messages") or []))
        tools_text = json.dumps(payload.get("tools") or [], ensure_ascii=False) if payload.get("tools") else ""
        prompt = estimate_tokens(prompt_text) + estimate_tokens(tools_text)
        completion = estimate_tokens(response_text or "")
        entry["prompt_tokens"] = prompt
        entry["completion_tokens"] = completion
        entry["total_tokens"] = prompt + completion
        entry["estimated"] = True
    sink.append(entry)


def summarize_usage(entries: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Aggregate per-call usage records into one turn summary."""
    if not entries:
        return None
    return {
        "calls": len(entries),
        "prompt_tokens": sum(int(e.get("prompt_tokens") or 0) for e in entries),
        "completion_tokens": sum(int(e.get("completion_tokens") or 0) for e in entries),
        "total_tokens": sum(int(e.get("total_tokens") or 0) for e in entries),
        "cached_prompt_tokens": sum(int(e.get("cached_prompt_tokens") or 0) for e in entries),
        "duration_ms": sum(int(e.get("duration_ms") or 0) for e in entries),
        "estimated": any(bool(e.get("estimated")) for e in entries),
        "entries": entries[-24:],
    }


def context_window_for(config: Optional["LLMConfig"]) -> int:
    """Context window (tokens) for the configured model; 128K for unknown."""
    model = (getattr(config, "model", "") or "").lower()
    provider = (getattr(config, "provider", "") or "").lower()
    if any(k in model for k in ("gpt-4o", "gpt-4.1", "o1", "o3", "o4")):
        return 128_000
    if "deepseek" in model or provider == "deepseek":
        return 128_000
    if "qwen" in model:
        return 32_768
    if provider in ("ollama", "vllm"):
        return 32_768
    return 128_000


def analyze_context(
    messages: List[Dict[str, Any]],
    config: Optional["LLMConfig"] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Estimate prompt size and break the context down by component."""
    parts: Dict[str, Dict[str, int]] = {
        key: {"chars": 0, "tokens": 0}
        for key in ("system", "workspace", "history", "message", "tools")
    }
    last_user_idx = -1
    for i, m in enumerate(messages):
        if m.get("role") == "user":
            last_user_idx = i

    for i, m in enumerate(messages):
        content = str(m.get("content") or "")
        role = m.get("role")
        if role == "system":
            key = "workspace" if content.startswith("Current workspace context:") else "system"
        elif i == last_user_idx:
            key = "message"
        else:
            key = "history"
        parts[key]["chars"] += len(content)
        parts[key]["tokens"] += estimate_tokens(content)

    if tools:
        text = json.dumps(tools, ensure_ascii=False)
        parts["tools"]["chars"] = len(text)
        parts["tools"]["tokens"] = estimate_tokens(text)

    total_tokens = sum(p["tokens"] for p in parts.values())
    window = context_window_for(config)
    return {
        "context_window": window,
        "estimated_prompt_tokens": total_tokens,
        "used_pct": round(total_tokens / window * 100, 2) if window else 0.0,
        "chars": sum(p["chars"] for p in parts.values()),
        "messages": len(messages),
        "breakdown": parts,
    }
