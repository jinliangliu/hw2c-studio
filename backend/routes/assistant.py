"""POST /api/assistant/chat — Luigi assistant conversation endpoint.

Luigi is an AI assistant (ported from the personal-agent-platform
"构建助手" design). It supports two modes:

1. Rule-driven mode (default): regex-based intent detection, fast and offline
2. LLM mode (optional): OpenAI-compatible API with tool calling, engine
   self-check and iterative repair (see ``services.luigi_agent``)

It reads the workspace snapshot the frontend sends (including current six-layer
YAML), answers configuration questions, and proposes actions that require
explicit user confirmation in the frontend before execution.

External access: when a message contains an http(s) link, Luigi probes it
(``services.remote_import.probe_url``). If the link points at an hw2c project
file, the reply carries an ``import_url`` proposal; the download only happens
when the user confirms the card and the frontend calls ``POST /api/import/url``.
"""

import asyncio
import copy
import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Any, Callable, Dict, Optional, List

from services.assistant_service import handle_message
from services.llm_service import (
    TOOL_DEFINITIONS,
    LLMConfig,
    analyze_context,
    build_messages,
    reset_usage_sink,
    set_usage_sink,
    summarize_usage,
)
from services import llm_config_store, remote_import
from services.remote_import import RemoteImportError
from services.luigi_agent import (
    _TASK_MAX_ROUNDS,
    _format_size,
    _import_proposal,
    apply_config_proposal,
    apply_config_proposal_ex,
    collect_layers,
    new_task,
    proposal_from_tool,
    run_llm_turn,
    strip_code_fence,
)

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

# Backward-compatible aliases used by tests / older imports.
_proposal_from_tool = proposal_from_tool
_apply_config_proposal_ex = apply_config_proposal_ex
_apply_config_proposal = apply_config_proposal
_collect_layers = collect_layers
_strip_code_fence = strip_code_fence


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
    # Current six-layer YAML text, used by the LLM to propose edits.
    yaml_layers: Dict[str, str] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    message: str
    workspace: Optional[WorkspaceSnapshot] = None
    # LLM configuration (optional, enables LLM mode)
    llm_config: Optional[Dict[str, Any]] = None
    conversation_history: Optional[List[Dict[str, str]]] = None
    # Resumable task state: the client sends back the previous response's
    # `task` with continue_task=True to let the agent continue from a hard stop.
    task: Optional[Dict[str, Any]] = None
    continue_task: bool = False


class ChatResponse(BaseModel):
    reply: str
    proposal: Optional[Dict[str, Any]] = None
    out_of_scope: Optional[str] = None
    mode: str = "rule"  # "rule" or "llm"
    task: Optional[Dict[str, Any]] = None
    # Token accounting (exact from the provider, estimated as fallback) and
    # context-size analysis for the request that produced this reply.
    usage: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None


async def _handle_url_message(url: str) -> ChatResponse:
    """Probe a user-supplied link and ask for import confirmation when it is a project."""
    try:
        probe = await asyncio.to_thread(remote_import.probe_url, url)
    except RemoteImportError as exc:
        return ChatResponse(
            reply=(
                f"我尝试访问了这个链接，但没能取到内容：{exc.message}。"
                "请确认链接指向公网可访问的 .zip 或 .yaml 工程文件。"
            ),
            proposal=None,
            out_of_scope=None,
            mode="rule",
        )

    kind = probe.get("kind", "unknown")
    filename = probe.get("filename") or ""
    if kind == "unknown":
        ct = probe.get("content_type") or "未知内容类型"
        return ChatResponse(
            reply=(
                f"链接可以访问（{ct}），但没有发现可导入的 hw2c 工程文件。"
                "支持：包含 hardware.yaml 等六层 YAML 的 .zip，或单个 hardware.yaml / task.yaml。"
            ),
            proposal=None,
            out_of_scope=None,
            mode="rule",
        )

    what = "工程压缩包" if kind == "zip" else "工程 YAML"
    return ChatResponse(
        reply=(
            f"我访问了这个链接：发现{what} {filename or '(未命名)'}{_format_size(probe.get('size'))}。"
            "是否把它导入到当前工作区？确认后才下载到临时目录并导入。"
        ),
        proposal=_import_proposal(probe.get("url") or url, filename, kind, probe.get("size")),
        out_of_scope=None,
        mode="rule",
    )


async def _run_chat(
    req: ChatRequest,
    emit: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> ChatResponse:
    """Build a chat response (shared by /chat and /chat/stream)."""
    workspace = req.workspace.model_dump() if req.workspace else {}

    # External access: a link in the message is probed first; if it is a project
    # file Luigi asks for confirmation, the download only runs after the user
    # confirms (POST /api/import/url).
    urls = remote_import.extract_urls(req.message)
    if urls:
        return await _handle_url_message(urls[0])

    # Config precedence: explicit request config > server-stored config.
    config: Optional[LLMConfig] = None
    if req.llm_config:
        config = LLMConfig(
            provider=req.llm_config.get("provider", "openai"),
            model=req.llm_config.get("model", ""),
            api_key=req.llm_config.get("api_key", ""),
            base_url=req.llm_config.get("base_url", ""),
            temperature=req.llm_config.get("temperature", 0.7),
            max_tokens=req.llm_config.get("max_tokens", 4096),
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
            continuation = False
            if req.continue_task and isinstance(req.task, dict) and req.task.get("id"):
                task = copy.deepcopy(req.task)
                max_rounds = int(task.get("max_rounds") or _TASK_MAX_ROUNDS)
                max_rounds = max(1, min(max_rounds, _TASK_MAX_ROUNDS))
                task["max_rounds"] = max_rounds
                task["round"] = int(task.get("round") or 1)
                task["steps"] = list(task.get("steps") or [])[-24:]
                if task["round"] >= max_rounds:
                    task["status"] = "blocked"
                    return ChatResponse(
                        reply=(
                            f"这个任务的自动续跑已达上限（{task['round']}/{max_rounds} 轮）。"
                            "可以展开执行过程查看进度，或让我继续处理剩余问题。"
                        ),
                        proposal=None,
                        out_of_scope=None,
                        mode="llm",
                        task=task,
                    )
                task["round"] += 1
                continuation = True
                llm_message = str(task.get("goal") or req.message)
            else:
                task = new_task(req.message)
                llm_message = req.message

            task["status"] = "running"
            task["next_hint"] = ""
            task.setdefault("steps", [])
            sink: List[Dict[str, Any]] = []
            usage_token = set_usage_sink(sink)
            try:
                reply, proposal = await run_llm_turn(
                    user_message=llm_message,
                    workspace=workspace,
                    conversation_history=req.conversation_history,
                    config=config,
                    task=task,
                    emit=emit,
                    continuation=continuation,
                )
            finally:
                reset_usage_sink(usage_token)
            usage = summarize_usage(sink)
            context = analyze_context(
                build_messages(
                    user_message=llm_message,
                    workspace_snapshot=workspace,
                    conversation_history=req.conversation_history,
                ),
                config,
                TOOL_DEFINITIONS,
            )
            need_more = bool(task.pop("_need_more", False))
            if need_more:
                can_continue = int(task.get("round") or 1) < int(task.get("max_rounds") or _TASK_MAX_ROUNDS)
                task["status"] = "continue" if can_continue else "blocked"
                if not can_continue and task.get("next_hint"):
                    reply = (
                        f"{reply}\n\n自动续跑已达上限（{task.get('round')}/{task.get('max_rounds')} 轮），"
                        f"任务仍未完成。剩余问题：{str(task['next_hint'])[:400]}"
                    ).strip()
            elif proposal is not None:
                task["status"] = "awaiting_confirmation"
            else:
                task["status"] = "done"
            return ChatResponse(
                reply=reply,
                proposal=proposal,
                out_of_scope=None,
                mode="llm",
                task=task,
                usage=usage,
                context=context,
            )
        except Exception as e:
            # Fall back to rule mode on LLM error
            print(f"LLM error, falling back to rule mode: {e}")

    # Rule-driven mode (default)
    result = handle_message(req.message, workspace)
    return ChatResponse(**result, mode="rule")


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    return await _run_chat(req)


def _sse(event: str, payload: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    """Same contract as /chat, streamed as Server-Sent Events.

    Emits ``progress`` events (agent status line + completed tool steps), then
    one ``final`` event carrying the ChatResponse body, or ``error`` on a
    transport failure.  Non-streaming clients keep using /chat.
    """
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: Dict[str, Any]) -> None:
        await queue.put(("progress", event))

    async def runner() -> None:
        try:
            result = await _run_chat(req, emit=emit)
            await queue.put(("final", result.model_dump()))
        except Exception as exc:  # noqa: BLE001 - surface as SSE error event
            await queue.put(("error", {"message": f"{type(exc).__name__}: {exc}"[:300]}))
        finally:
            await queue.put(None)

    worker = asyncio.create_task(runner())

    async def event_stream():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                name, payload = item
                yield _sse(name, payload)
        finally:
            if not worker.done():
                worker.cancel()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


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
