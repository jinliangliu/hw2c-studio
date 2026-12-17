"""POST /api/assistant/chat — Luigi assistant conversation endpoint.

Luigi is an AI assistant (ported from the personal-agent-platform
"构建助手" design). It supports two modes:

1. Rule-driven mode (default): regex-based intent detection, fast and offline
2. LLM mode (optional): OpenAI-compatible API for natural conversation

It reads the workspace snapshot the frontend sends, answers configuration
questions, and proposes actions that require explicit user confirmation in
the frontend before execution.

External access: when a message contains an http(s) link, Luigi probes it
(``services.remote_import.probe_url``). If the link points at an hw2c project
file, the reply carries an ``import_url`` proposal; the download only happens
when the user confirms the card and the frontend calls ``POST /api/import/url``.
"""

import asyncio
import json

import yaml
from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Any, Dict, Optional, List

from services.assistant_service import handle_message
from services.llm_service import LLMConfig, call_llm, build_messages, TOOL_DEFINITIONS
from services import llm_config_store, remote_import
from services.remote_import import RemoteImportError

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
    # Current six-layer YAML text, used by the LLM to propose edits.
    yaml_layers: Dict[str, str] = Field(default_factory=dict)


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


# ---------------------------------------------------------------------------
# Proposal builders (shared by the URL flow and the LLM tool-call flow)
# ---------------------------------------------------------------------------

def _format_size(size: Optional[int]) -> str:
    if not size:
        return ""
    if size < 1024:
        return f"（{size} B）"
    if size < 1024 * 1024:
        return f"（{size / 1024:.1f} KB）"
    return f"（{size / (1024 * 1024):.1f} MB）"


def _import_proposal(
    url: str, filename: str = "", kind: str = "zip", size: Optional[int] = None
) -> Dict[str, Any]:
    what = {"zip": "工程压缩包", "yaml": "工程 YAML"}.get(kind, "工程文件")
    name = f" {filename}" if filename else ""
    return {
        "action": "import_url",
        "label": "导入外网工程",
        "summary": (
            f"将把{what}{name}{_format_size(size)} 下载到后端临时目录，"
            "读取其中的 YAML 层并覆盖当前工作区同名层（缺失层保持现状），导入后清理临时目录。"
        ),
        "params": {"url": url},
    }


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


_LLM_TOOL_PROPOSALS: Dict[str, tuple[str, str]] = {
    "generate_firmware": ("generate_firmware", "生成固件 ZIP"),
    "download_yaml": ("download_yaml", "下载 hardware.yaml"),
    "compile_project": ("compile_project", "编译项目"),
    "flash_firmware": ("flash_firmware", "烧录固件到目标板"),
}


# Tool argument name → workspace layer key (frontend applies these names).
_CONFIG_TOOL_LAYERS: Dict[str, str] = {
    "hardware_yaml": "hardware",
    "task_yaml": "task",
    "components_yaml": "components",
    "bind_yaml": "bind",
    "params_yaml": "params",
    "pubsub_yaml": "pubsub",
}
_MAX_LAYER_BYTES = 256 * 1024


def _apply_config_proposal(arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate an apply_workspace_config tool call into a confirmation card.

    Every supplied layer must parse to a YAML mapping; anything malformed
    rejects the whole proposal so the workspace is never half-applied.
    """
    summary = str(arguments.get("summary") or "").strip()[:500]
    notes = str(arguments.get("notes") or "").strip()[:800]
    layers: Dict[str, str] = {}
    for tool_key, layer in _CONFIG_TOOL_LAYERS.items():
        value = arguments.get(tool_key)
        if not isinstance(value, str) or not value.strip():
            continue
        if len(value.encode("utf-8")) > _MAX_LAYER_BYTES:
            return None
        try:
            doc = yaml.safe_load(value)
        except yaml.YAMLError:
            return None
        if not isinstance(doc, dict):
            return None
        layers[layer] = value
    if not layers or not summary:
        return None
    layers_text = " / ".join(f"{name}.yaml" for name in layers)
    return {
        "action": "apply_config",
        "label": "应用工作区配置",
        "summary": summary,
        "params": {
            "summary": summary,
            "layers": layers,
            "layers_text": layers_text,
            "notes": notes,
        },
    }


def _proposal_from_tool(
    function_name: str, arguments: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Map an LLM tool call to the frontend proposal vocabulary."""
    if function_name == "apply_workspace_config":
        return _apply_config_proposal(arguments)

    if function_name == "import_from_url":
        url = str(arguments.get("url", "")).strip()
        try:
            url = remote_import.validate_url(url)
        except RemoteImportError:
            return None
        return _import_proposal(url)

    mapped = _LLM_TOOL_PROPOSALS.get(function_name)
    if not mapped:
        return None
    action, label = mapped
    return {
        "action": action,
        "label": label,
        "summary": f"Luigi 提议执行「{label}」，请在确认卡中确认后执行。",
    }


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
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
            messages = build_messages(
                user_message=req.message,
                workspace_snapshot=workspace,
                conversation_history=req.conversation_history,
            )
            # Call LLM with tools enabled
            result = await call_llm(messages, config, stream=False, tools=TOOL_DEFINITIONS)

            # Check if model wants to call tools
            if isinstance(result, dict) and "tool_calls" in result:
                tool_calls = result.get("tool_calls") or []
                if tool_calls:
                    first_call = tool_calls[0]
                    function_name = first_call["function"]["name"]
                    raw_args = first_call["function"].get("arguments") or "{}"
                    try:
                        arguments = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except (TypeError, ValueError):
                        arguments = {}

                    proposal = _proposal_from_tool(function_name, arguments)
                    reply = result.get("content") or (
                        f"我可以{proposal['label']}，请在确认卡中确认后执行。"
                        if proposal
                        else "这个请求没能转成可执行动作，请补充说明。"
                    )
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