"""POST /api/assistant/chat — Luigi assistant conversation endpoint.

Luigi is an AI assistant (ported from the personal-agent-platform
"构建助手" design). It supports two modes:

1. Rule-driven mode (default): regex-based intent detection, fast and offline
2. LLM mode (optional): OpenAI-compatible API for natural conversation

It reads the workspace snapshot the frontend sends, answers configuration
questions, and proposes actions that require explicit user confirmation in
the frontend before execution.
"""

from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Any, Dict, Optional, List

from services.assistant_service import handle_message
from services.llm_service import LLMConfig, call_llm, build_messages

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

    # Try LLM mode if configured
    if req.llm_config:
        try:
            config = LLMConfig(
                provider=req.llm_config.get("provider", "openai"),
                model=req.llm_config.get("model", ""),
                api_key=req.llm_config.get("api_key", ""),
                base_url=req.llm_config.get("base_url", ""),
                temperature=req.llm_config.get("temperature", 0.7),
                max_tokens=req.llm_config.get("max_tokens", 2048),
            )

            if config.is_configured():
                messages = build_messages(
                    user_message=req.message,
                    workspace_snapshot=workspace,
                    conversation_history=req.conversation_history,
                )
                reply = await call_llm(messages, config, stream=False)
                return ChatResponse(
                    reply=reply,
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