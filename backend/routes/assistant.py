"""POST /api/assistant/chat — Luigi assistant conversation endpoint.

Luigi is an AI assistant (ported from the personal-agent-platform
"构建助手" design). It supports two modes:

1. Rule-driven mode (default): regex-based intent detection, fast and offline
2. LLM mode (optional): OpenAI-compatible API for natural conversation

It reads the workspace snapshot the frontend sends, answers configuration
questions, and proposes actions that require explicit user confirmation in
the frontend before execution.
"""

import json
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Any, Dict, Optional, List

from services.assistant_service import handle_message
from services.llm_service import LLMConfig, call_llm, build_messages, TOOL_DEFINITIONS
from services import llm_config_store

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class WorkspaceSnapshot(BaseModel):
    """Read-only snapshot of the current Studio workspace, sent by the frontend."""
    mcu: Optional[Dict[str, Any]] = None
    pins: List[Dict[str, Any]] = Field(default_factory=list)
    peripherals: List[Dict[str, Any]] = Field(default_factory=list)
    tasks: List[Dict[str, Any]] = Field(default_factory=list)
    event_task: Optional[Dict[str, Any]] = None
    project: Optional[Dict[str, Any]] = None
    interrupts: List[Dict[str, Any]] = Field(default_factory=list)
    routings: List[Dict[str, Any]] = Field(default_factory=list)
    peripheral_assign: List[Dict[str, Any]] = Field(default_factory=list)
    clock: Optional[Dict[str, Any]] = None
    flash_partitions: List[Dict[str, Any]] = Field(default_factory=list)
    behavior: Optional[Dict[str, Any]] = None
    validation_issues: List[Dict[str, Any]] = Field(default_factory=list)
    has_yaml: bool = False


class ChatRequest(BaseModel):
    message: str
    workspace: Optional[WorkspaceSnapshot] = None
    # LLM configuration (optional, enables LLM mode)
    llm_config: Optional[Dict[str, Any]] = None
    conversation_history: Optional[List[Dict[str, str]]] = None


class ChatResponse(BaseModel):
    reply: str
    proposal: Optional[Dict[str, Any]] = None
    out_of_scope: Optional[str] = None
    mode: str = "rule"  # "rule" or "llm"


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    workspace = req.workspace.model_dump() if req.workspace else {}

    # Config precedence: explicit request config > server-stored config.
    config: Optional[LLMConfig] = None
    if req.llm_config:
        config = LLMConfig(
            provider=req.llm_config.get("provider", "openai"),
            model=req.llm_config.get("model", ""),
            api_key=req.llm_config.get("api_key", ""),
            base_url=req.llm_config.get("base_url", ""),
            temperature=req.llm_config.get("temperature", 0.7),
            max_tokens=req.llm_config.get("max_tokens", 2048),
        )
    else:
        stored = llm_config_store.effective_config()
        if stored is not None:
            config = LLMConfig(
                provider=stored.provider,
                model=stored.model,
                api_key=stored.api_key,
                base_url=stored.base_url,
                temperature=stored.temperature,
                max_tokens=stored.max_tokens,
            )

    # Try LLM mode if configured
    if config is not None and config.is_configured():
        try:
            messages = build_messages(
                user_message=req.message,
                workspace_snapshot=workspace,
                conversation_history=req.conversation_history,
            )
            # Call LLM with tools enabled
            result = await call_llm(messages, config, stream=False, tools=TOOL_DEFINITIONS)

            # Check if model wants to call tools
            if isinstance(result, dict) and "tool_calls" in result:
                # Convert tool calls to proposals
                tool_calls = result["tool_calls"]
                if tool_calls:
                    # For now, only handle the first tool call
                    first_call = tool_calls[0]
                    function_name = first_call["function"]["name"]
                    arguments = json.loads(first_call["function"]["arguments"]) if first_call["function"]["arguments"] else {}

                    # Build proposal based on tool
                    proposal = None
                    if function_name == "generate_firmware":
                        proposal = {
                            "type": "action",
                            "action": "generate",
                            "message": "I'll generate the firmware project from your current workspace configuration."
                        }
                    elif function_name == "download_yaml":
                        proposal = {
                            "type": "action",
                            "action": "download",
                            "message": "I'll download your workspace YAML configuration files."
                        }
                    elif function_name == "compile_project":
                        proposal = {
                            "type": "action",
                            "action": "compile",
                            "message": "I'll compile your firmware project using the hw2c build pipeline.",
                            "params": arguments
                        }
                    elif function_name == "flash_firmware":
                        proposal = {
                            "type": "action",
                            "action": "flash",
                            "message": "I'll flash the compiled firmware to your target MCU. This requires explicit confirmation.",
                            "params": arguments
                        }

                    reply = result.get("content", "") or f"I'm proposing to {function_name.replace('_', ' ')}."

                    return ChatResponse(
                        reply=reply,
                        proposal=proposal,
                        out_of_scope=None,
                        mode="llm",
                    )

            # Regular text response
            return ChatResponse(
                reply=result if isinstance(result, str) else str(result),
                proposal=None,
                out_of_scope=None,
                mode="llm",
            )
        except Exception as e:
            # Fall back to rule mode on LLM error
            print(f"LLM error, falling back to rule mode: {e}")

    # Rule-driven mode (default)
    result = handle_message(req.message, workspace)
    return ChatResponse(**result, mode="rule")


# ---------------------------------------------------------------------------
# Server-side config (memory only; api_key is write-only, never returned)
# ---------------------------------------------------------------------------

class ConfigUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None  # write-only
    base_url: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


@router.get("/config")
async def get_llm_config() -> Dict[str, Any]:
    """Public view of the server-side LLM config (never includes the key)."""
    return llm_config_store.get_config()


@router.put("/config")
async def update_llm_config(req: ConfigUpdateRequest) -> Dict[str, Any]:
    """Update the in-memory server config. Cleared on backend restart."""
    return llm_config_store.update_config(req.model_dump(exclude_none=True))


@router.delete("/config")
async def clear_llm_config() -> Dict[str, Any]:
    """Drop the in-memory config (env-seeded values are restored)."""
    return llm_config_store.clear_config()