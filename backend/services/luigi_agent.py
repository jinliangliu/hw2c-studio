"""LLM agent loop for Luigi: tool calling, engine self-check, iterative repair.

The loop talks to an OpenAI-compatible model (DeepSeek / OpenAI / ...) and
handles two kinds of tool calls:

* **Server-side read-only tools** executed inside the turn and returned to the
  model as ``role=tool`` messages:
    - ``run_validation``: hw2c engine schema + cross-ref validation
      (``services.validate_service.validate_config``) on the current workspace
      YAML or proposed layer overrides;
    - ``parse_eda_source``: re-parse an uploaded EDA source into six YAML layers;
    - ``run_build``: full hw2c generate + ARM compile in a temp dir through the
      async build service (no flashing, budget 1 per turn).
* **Proposal tools** that produce a confirmation card for the frontend
  (``generate_firmware``, ``download_yaml``, ``compile_project``,
  ``flash_firmware``, ``import_from_url``, ``apply_workspace_config``).
  ``apply_workspace_config`` is additionally validated against the engine
  schemas on the merged layers BEFORE the card is shown; introduced errors are
  fed back to the model and it is forced to repair (bounded budget). Issues
  that already existed in untouched layers do not block the edit.

Every rejection is logged (``[luigi] ...``) and retried with a forced tool call
so a confirmation card can never be silently dropped.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from services import eda_source_store, flash_service, generate_service, parse_service, remote_import, validate_service
from services.flash_service import FlashError
from routes import debug as debug_routes
from services.llm_service import LLMConfig, TOOL_DEFINITIONS, build_messages, call_llm
from services.remote_import import RemoteImportError

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------

_MAX_STEPS = 8            # LLM calls per user message (covers tool loops + repairs)
_VALIDATION_BUDGET = 6    # explicit run_validation calls per turn
_PARSE_BUDGET = 2         # EDA re-parse calls per turn
_DEBUG_STATUS_BUDGET = 3  # read-only debug status calls per turn
_LOG_TOOL_BUDGET = 3      # log/status readers per turn
_BUILD_BUDGET = 1         # run_build calls per turn (slow: generate + compile)
_REPAIR_BUDGET = 2        # forced apply_workspace_config repairs per turn
_BUILD_TIMEOUT_S = 150
# A task is resumable across HTTP rounds: each round gets a fresh set of the
# per-turn budgets above; the frontend auto-continues while status == "continue"
# until the task finishes, awaits confirmation, or hits max_rounds.
_TASK_MAX_ROUNDS = 3
_TASK_MAX_STEPS_KEPT = 24

_FORCED_APPLY = {"type": "function", "function": {"name": "apply_workspace_config"}}
_SERVER_TOOLS = ("run_validation", "run_build", "parse_eda_source", "get_debug_status",
                 "get_debug_logs", "get_build_logs", "capture_serial")
_PENDING_CARD_HINTS = ("确认卡", "提交的配置改动", "配置改动如下", "下面是配置")
_MAX_LAYER_BYTES = 256 * 1024
# Replies that tell the user some layers were not validated. When the final
# apply_workspace_config passes the merged-layer engine preflight, that caveat
# is stale and must be corrected before showing the card.
_UNVALIDATED_CAVEAT = re.compile(
    r"未(?:重新)?(?:跑|跑过|经)?校验|未经校验|尚未校验|未验证|"
    r"校验(?:次数|额度|调用次数|配额).{0,8}(?:用尽|用完|已用|耗尽)"
)
_PREFLIGHT_CLEARED_NOTE = (
    "\n\n（说明：提交前引擎已对合并后的全部六层配置完成预检并通过，"
    "包括对话中提到的尚未单独校验的层。）"
)

_LAYER_ALIASES: Dict[str, str] = {
    "hardware_yaml": "hardware", "hardware": "hardware",
    "task_yaml": "task", "task": "task",
    "components_yaml": "components", "components": "components",
    "bind_yaml": "bind", "bind": "bind",
    "params_yaml": "params", "params": "params",
    "pubsub_yaml": "pubsub", "pubsub": "pubsub",
}

_LLM_TOOL_PROPOSALS: Dict[str, Tuple[str, str]] = {
    "generate_firmware": ("generate_firmware", "生成固件 ZIP"),
    "download_yaml": ("download_yaml", "下载 hardware.yaml"),
    "compile_project": ("compile_project", "编译项目"),
    "flash_firmware": ("flash_firmware", "烧录固件到目标板"),
}

# Human-readable labels for the progress timeline shown in the chat panel.
_TOOL_LABELS: Dict[str, str] = {
    "run_validation": "引擎校验",
    "run_build": "生成与编译检查",
    "parse_eda_source": "解析 EDA 工程",
    "get_debug_status": "读取调试状态",
    "start_debug_session": "启动调试会话",
    "debug_breakpoint": "设置调试断点",
    "debug_control": "调试运行控制",
    "get_debug_logs": "读取调试日志",
    "get_build_logs": "读取构建日志",
    "capture_serial": "抓取串口日志",
    "remember_project_fact": "保存项目记忆",
    "apply_workspace_config": "提交配置改动",
    "generate_firmware": "生成固件",
    "download_yaml": "下载 YAML",
    "compile_project": "编译项目",
    "flash_firmware": "烧录固件",
    "import_from_url": "导入外部工程",
}


# ---------------------------------------------------------------------------
# Task state + progress events (resumable agent loop)
# ---------------------------------------------------------------------------

def new_task(goal: str) -> Dict[str, Any]:
    """Fresh task record returned to the frontend alongside the reply."""
    return {
        "id": uuid.uuid4().hex[:12],
        "goal": str(goal or "")[:600],
        "round": 1,
        "max_rounds": _TASK_MAX_ROUNDS,
        "status": "running",  # running | continue | awaiting_confirmation | done | blocked
        "steps": [],
        "next_hint": "",
    }


def _continuation_prompt(task: Dict[str, Any]) -> str:
    """User-role message used to resume a task in a new HTTP round."""
    steps = task.get("steps") or []
    lines = []
    for i, s in enumerate(steps[-12:]):
        mark = "✓" if s.get("status") == "ok" else "✗"
        summary = str(s.get("summary") or "")[:180]
        lines.append(f"{i + 1}. {mark} {s.get('label') or s.get('tool')}: {summary}")
    hint = str(task.get("next_hint") or "继续完成原始任务。")[:600]
    return (
        "【任务续跑】上一轮执行预算已用完，请从中断处继续，不要重复已成功的步骤，"
        "也不要向用户提问或让用户重新提供信息。\n"
        f"原始目标：{task.get('goal') or ''}\n"
        "已完成步骤：\n" + ("\n".join(lines) if lines else "（尚无）") + "\n"
        f"当前阻塞/下一步：{hint}\n"
        "请直接调用所需工具推进任务；如果任务确实已经完成，请用原始目标的语言给出简短总结。"
    )


async def _emit(emit: Optional[Callable[[Dict[str, Any]], Any]], event: Dict[str, Any]) -> None:
    """Send a progress event; progress plumbing must never break the turn."""
    if emit is None:
        return
    try:
        result = emit(event)
        if inspect.isawaitable(result):
            await result
    except Exception:  # noqa: BLE001
        pass


def _append_step(
    task: Optional[Dict[str, Any]], *, tool: str, status: str, summary: str = "",
    duration_ms: Optional[int] = None,
) -> Dict[str, Any]:
    step: Dict[str, Any] = {
        "tool": tool,
        "label": _TOOL_LABELS.get(tool, tool),
        "status": status,
        "summary": str(summary or "")[:300],
    }
    if duration_ms is not None:
        step["duration_ms"] = int(duration_ms)
    if task is not None:
        steps = task.setdefault("steps", [])
        steps.append(step)
        if len(steps) > _TASK_MAX_STEPS_KEPT:
            task["steps"] = steps[-_TASK_MAX_STEPS_KEPT:]
    return step


async def _record_step(
    task: Optional[Dict[str, Any]],
    emit: Optional[Callable[[Dict[str, Any]], Any]],
    *,
    tool: str,
    status: str,
    summary: str = "",
    duration_ms: Optional[int] = None,
) -> None:
    step = _append_step(
        task, tool=tool, status=status, summary=summary, duration_ms=duration_ms,
    )
    await _emit(emit, {"type": "step", "step": dict(step)})


def _validation_summary(res: Dict[str, Any]) -> str:
    issues = res.get("issues") or []
    if res.get("ok"):
        return f"通过（检查 {len(res.get('checked_layers') or [])} 层）"
    errors = [i for i in issues if i.get("severity") in ("ERROR", "CRITICAL")]
    first = (errors or issues or [None])[0]
    if not first:
        return "未通过"
    msg = str(first.get("message") or first.get("code") or "")[:150]
    total = len(errors) or len(issues)
    return f"未通过：{total} 个问题 · {msg}"


def _build_summary(res: Dict[str, Any]) -> str:
    if res.get("ok"):
        return f"成功（compile_check={res.get('compile_check') or 'skipped'}）"
    issues = res.get("issues") or []
    first = str((issues[0] or {}).get("message") or "")[:150] if issues else ""
    base = f"失败（status={res.get('status')}, compile_check={res.get('compile_check')}）"
    return f"{base} · {first}" if first else base


def _parse_summary(res: Dict[str, Any]) -> str:
    if not res.get("ok"):
        return f"解析失败 · {str(res.get('error') or '')[:150]}"
    layers = res.get("layers") or {}
    issues = res.get("issues") or []
    warnings = sum(1 for i in issues if i.get("severity") in ("WARNING", "INFO"))
    return f"解析 {res.get('filename') or 'EDA 源'} · {len(layers)} 层 · {warnings} 个告警"


# ---------------------------------------------------------------------------
# Import proposal helpers (also used by the URL flow in routes/assistant.py)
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


# ---------------------------------------------------------------------------
# Layer argument parsing / apply_workspace_config proposal validation
# ---------------------------------------------------------------------------

def strip_code_fence(text: str) -> str:
    """Drop a wrapping ```yaml ... ``` fence LLMs like to add around YAML."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return text
    lines = stripped.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def collect_layers(arguments: Dict[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """Collect and validate layer YAML from tool arguments (never partial)."""
    raw: Dict[str, Any] = {}
    nested = arguments.get("layers") or arguments.get("yaml_layers")
    if isinstance(nested, dict):
        for key, value in nested.items():
            raw[str(key)] = value
    for key in _LAYER_ALIASES:
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            raw.setdefault(key, value)

    layers: Dict[str, str] = {}
    errors: List[str] = []
    for key, value in raw.items():
        layer = _LAYER_ALIASES.get(str(key))
        if layer is None:
            continue
        if not isinstance(value, str):
            errors.append(f"{key} is not a string")
            continue
        text = strip_code_fence(value)
        if not text:
            continue
        if len(text.encode("utf-8")) > _MAX_LAYER_BYTES:
            errors.append(f"{layer}.yaml exceeds the 256 KB limit")
            continue
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            first = str(exc).splitlines()[0][:140]
            errors.append(f"{layer}.yaml is not valid YAML ({first})")
            continue
        if not isinstance(doc, dict):
            errors.append(f"{layer}.yaml must be a YAML mapping")
            continue
        layers[layer] = text
    return layers, errors


def apply_config_proposal_ex(
    arguments: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Validate an apply_workspace_config tool call; returns (proposal, error)."""
    summary = str(arguments.get("summary") or "").strip()[:500]
    notes = str(arguments.get("notes") or "").strip()[:800]
    if not summary:
        return None, "summary is required"
    layers, errors = collect_layers(arguments)
    if errors:
        return None, "; ".join(errors)
    if not layers:
        return None, (
            "no YAML layer was provided (task_yaml / bind_yaml / hardware_yaml / "
            "components_yaml / params_yaml / pubsub_yaml)"
        )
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
            "engine_checked": False,
        },
    }, ""


def apply_config_proposal(arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    proposal, _ = apply_config_proposal_ex(arguments)
    return proposal


def proposal_from_tool(
    function_name: str, arguments: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Map an LLM tool call to the frontend proposal vocabulary."""
    if function_name == "apply_workspace_config":
        return apply_config_proposal(arguments)

    if function_name == "import_from_url":
        url = str(arguments.get("url", "")).strip()
        try:
            url = remote_import.validate_url(url)
        except RemoteImportError:
            return None
        return _import_proposal(url)

    if function_name == "start_debug_session":
        target = str(arguments.get("target") or "").strip()
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$", target):
            return None
        return {
            "action": "debug_start",
            "label": "启动调试会话",
            "summary": f"启动 pyOCD gdbserver 并附着 GDB/MI（目标 {target}）。需在确认卡中确认。",
            "params": {"target": target, "firmware_path": str(arguments.get("firmware_path") or "")},
        }

    if function_name == "debug_breakpoint":
        operation = str(arguments.get("operation") or "").strip()
        if operation not in ("add", "remove"):
            return None
        address = str(arguments.get("address") or "").strip()
        bp_id = str(arguments.get("breakpoint_id") or "").strip()
        if operation == "add":
            if not re.match(r"^(0[xX][0-9a-fA-F]{1,16}|[A-Za-z_][A-Za-z0-9_]{0,127})$", address):
                return None
            return {
                "action": "debug_breakpoint",
                "label": "添加调试断点",
                "summary": f"在地址/符号 {address} 设置断点，条件：{str(arguments.get('condition') or '无')}。",
                "params": {"operation": "add", "address": address,
                           "condition": str(arguments.get("condition") or "")},
            }
        if not bp_id:
            return None
        return {
            "action": "debug_breakpoint",
            "label": "删除调试断点",
            "summary": f"删除断点 {bp_id}。",
            "params": {"operation": "remove", "breakpoint_id": bp_id},
        }

    if function_name == "debug_control":
        action = str(arguments.get("action") or "").strip()
        if action not in ("continue", "interrupt", "stop"):
            return None
        labels = {"continue": "继续运行", "interrupt": "暂停目标", "stop": "停止调试会话"}
        return {
            "action": "debug_control",
            "label": labels[action],
            "summary": f"对当前调试会话执行「{labels[action]}」，需在确认卡中确认。",
            "params": {"action": action},
        }

    if function_name == "remember_project_fact":
        content = str(arguments.get("content") or "").strip()
        if not content or len(content) > 1200:
            return None
        kind = str(arguments.get("kind") or "fact")
        if kind not in ("fact", "decision", "constraint", "note"):
            return None
        return {
            "action": "remember_project_fact",
            "label": "保存项目记忆",
            "summary": f"将以下内容保存到当前工作区的项目记忆（{kind}）：{content[:200]}",
            "params": {"content": content, "kind": kind},
        }

    mapped = _LLM_TOOL_PROPOSALS.get(function_name)
    if not mapped:
        return None
    action, label = mapped
    return {
        "action": action,
        "label": label,
        "summary": f"Luigi 提议执行「{label}」，请在确认卡中确认后执行。",
    }


# ---------------------------------------------------------------------------
# Engine helpers
# ---------------------------------------------------------------------------

def merge_layers(base: Dict[str, Any], overrides: Dict[str, str]) -> Dict[str, str]:
    """Current workspace layers overwritten by proposed/override layers."""
    merged = {
        key: value for key, value in (base or {}).items()
        if key in ("hardware", "task", "components", "bind", "params", "pubsub")
        and isinstance(value, str) and value.strip()
    }
    merged.update(overrides)
    return merged


def format_engine_issues(issues: List[dict], limit: int = 12) -> str:
    lines: List[str] = []
    for issue in issues[:limit]:
        loc = f"{issue.get('layer') or '?'}:{issue.get('code') or '?'}"
        path = issue.get("path")
        if path:
            loc += f":{path}"
        msg = str(issue.get("message") or "")[:200]
        lines.append(f"- [{issue.get('severity', 'ERROR')}] {loc} {msg}")
    if len(issues) > limit:
        lines.append(f"- ... {len(issues) - limit} more issues")
    return "\n".join(lines)


def _issue(severity: str, code: str, message: str, layer: str = "", path: str = "") -> dict:
    return {"severity": severity, "code": code, "message": str(message)[:200],
            "layer": layer, "path": path}


def parse_eda_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Re-parse an uploaded EDA source read-only; the model decides what to apply."""
    source_id = str(arguments.get("source_id") or "").strip()
    if not source_id:
        sources = eda_source_store.list_sources()
        if not sources:
            return {"ok": False, "error": "no uploaded EDA source; upload a .enet/.epro2 file first"}
        source_id = str(sources[0].get("id") or "")
    try:
        data, filename, bom_bytes = eda_source_store.read(source_id)
    except KeyError:
        return {"ok": False, "error": f"EDA source {source_id} not found"}
    parsed = parse_service.parse_eda_bytes(data, filename, bom_bytes)
    errors = [i for i in (parsed.get("issues") or [])
              if i.get("severity") in ("ERROR", "CRITICAL")]
    layers = {
        name: parsed.get(f"{name}_yaml") or ""
        for name in ("hardware", "task", "components", "bind", "params", "pubsub")
        if parsed.get(f"{name}_yaml")
    }
    return {
        "ok": not errors,
        "source_id": source_id,
        "filename": filename,
        "layers": layers,
        "issues": (parsed.get("issues") or [])[:12],
        "note": "Apply the returned YAML via apply_workspace_config if the user wants it in the workspace.",
    }


def _debug_summary(res: Dict[str, Any]) -> str:
    if not res.get("ok"):
        return f"读取失败 · {str(res.get('error') or '')[:140]}"
    return (
        f"{res.get('target') or '?'} · CPU={res.get('cpu_state') or 'unknown'} · "
        f"PC={res.get('program_counter') or '—'} · 断点 {len(res.get('breakpoints') or [])}"
    )


def _log_summary(res: Dict[str, Any]) -> str:
    if not res.get("ok"):
        return f"读取失败 · {str(res.get('error') or '')[:140]}"
    if "logs" in res:
        return f"调试日志 {len(res.get('logs') or [])} 行 · 事件 {len(res.get('events') or [])} 条"
    if "text" in res:
        return f"串口 {res.get('bytes') or 0} B · 回放告警 {res.get('rate_guard_trips') or 0}"
    return f"构建 {res.get('status') or '?'} · {len(res.get('issues') or [])} 个问题"


async def debug_status_tool(arguments: Dict[str, Any], workspace: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only debug status; never starts, stops or mutates a session."""
    session_id = str(arguments.get("session_id") or "").strip()
    if not session_id:
        debug = workspace.get("debug") if isinstance(workspace.get("debug"), dict) else {}
        session_id = str(debug.get("session_id") or "")
    if not session_id:
        return {"ok": False, "error": "no active debug session in the workspace"}
    try:
        data = await debug_routes.get_debug_status(session_id)
    except Exception as exc:  # noqa: BLE001 - HTTPException detail is intentionally sanitised
        detail = getattr(exc, "detail", str(exc))
        return {"ok": False, "error": str(detail)[:200]}
    return {"ok": True, **data}


def get_debug_logs_tool(arguments: Dict[str, Any], workspace: Dict[str, Any]) -> Dict[str, Any]:
    session_id = str(arguments.get("session_id") or "").strip()
    if not session_id:
        debug = workspace.get("debug") if isinstance(workspace.get("debug"), dict) else {}
        session_id = str(debug.get("session_id") or "")
    if not session_id:
        return {"ok": False, "error": "no active debug session in the workspace"}
    try:
        limit = int(arguments.get("limit") or 80)
    except (TypeError, ValueError):
        limit = 80
    result = debug_routes.get_session_logs(session_id, limit)
    return {"ok": bool(result.get("ok")), **result}


async def get_build_logs_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    request_id = str(arguments.get("request_id") or "").strip()
    if not request_id:
        return {"ok": False, "error": "request_id is required"}
    try:
        data = await asyncio.to_thread(generate_service.get_status, request_id)
    except generate_service.BuildError as exc:
        return {"ok": False, "error": str(getattr(exc, "message", exc))[:200],
                "code": str(getattr(exc, "code", "E_BUILD"))}
    artifacts = data.get("artifact_manifest") or []
    return {
        "ok": data.get("status") == "succeeded",
        "status": data.get("status"),
        "compile_check": data.get("compile_check"),
        "issues": (data.get("issues") or [])[:10],
        "warnings": (data.get("warnings") or [])[:10],
        "artifacts": [str(a.get("name")) for a in artifacts if isinstance(a, dict)][:20],
    }


def capture_serial_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    port = str(arguments.get("port") or "").strip()
    if not port:
        return {"ok": False, "error": "serial port is required"}
    try:
        seconds = float(arguments.get("seconds") or 3)
    except (TypeError, ValueError):
        return {"ok": False, "error": "seconds must be a number"}
    trigger = str(arguments.get("trigger") or "")
    try:
        return flash_service.capture_serial(port, seconds, trigger)
    except FlashError as exc:
        return {"ok": False, "error": flash_service.safe_message(str(getattr(exc, "message", exc)))[:200],
                "code": str(getattr(exc, "code", "E_SERIAL"))}
    except Exception as exc:  # noqa: BLE001 - never leak a traceback to the model
        return {"ok": False, "error": flash_service.safe_message(f"{type(exc).__name__}: {exc}")[:200]}


def run_validation_tool(base_layers: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute the run_validation tool (schema + cross-ref checks)."""
    overrides, errors = collect_layers(arguments)
    if errors:
        return {
            "ok": False,
            "issues": [_issue("ERROR", "E_ARGS", err) for err in errors],
        }
    merged = merge_layers(base_layers, overrides)
    if not merged:
        return {
            "ok": False,
            "issues": [_issue("ERROR", "E_NO_LAYERS", "workspace has no YAML layers; upload a netlist first")],
        }
    try:
        result = validate_service.validate_config(merged)
    except Exception as exc:  # noqa: BLE001 - engine import/runtime failures become issues
        return {
            "ok": False,
            "issues": [_issue("ERROR", "E_ENGINE", f"validation failed: {type(exc).__name__}: {exc}")],
        }
    return {
        "ok": bool(result.get("ok")),
        "issues": (result.get("issues") or [])[:15],
        "checked_layers": sorted(merged),
        "overridden_layers": sorted(overrides),
    }


async def run_build_tool(base_layers: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute the run_build tool (generate + ARM compile in a temp dir)."""
    overrides, errors = collect_layers(arguments)
    if errors:
        return {"ok": False, "status": "rejected", "compile_check": "skipped",
                "issues": [_issue("ERROR", "E_ARGS", err) for err in errors]}
    merged = merge_layers(base_layers, overrides)
    if "hardware" not in merged:
        return {"ok": False, "status": "rejected", "compile_check": "skipped",
                "issues": [_issue("ERROR", "E_NO_HARDWARE", "hardware layer is empty; upload a netlist first")]}
    try:
        submitted = await asyncio.to_thread(
            generate_service.submit_build, merged, "luigi_check",
        )
    except generate_service.BuildError as exc:
        return {"ok": False, "status": "rejected", "compile_check": "skipped",
                "issues": [_issue("ERROR", exc.code, exc.message)]}

    request_id = submitted["request_id"]
    deadline = time.monotonic() + _BUILD_TIMEOUT_S
    status: Dict[str, Any] = {"status": "queued", "compile_check": "skipped", "issues": []}
    while time.monotonic() < deadline:
        await asyncio.sleep(1.5)
        try:
            status = await asyncio.to_thread(generate_service.get_status, request_id)
        except generate_service.BuildError as exc:
            return {"ok": False, "status": "error", "compile_check": "skipped",
                    "issues": [_issue("ERROR", exc.code, exc.message)]}
        if status.get("status") in ("succeeded", "failed", "cancelled"):
            break

    finished = status.get("status") in ("succeeded", "failed", "cancelled")
    ok = status.get("status") == "succeeded" and status.get("compile_check") != "failed"
    return {
        "ok": ok,
        "status": status.get("status"),
        "compile_check": status.get("compile_check", "skipped"),
        "issues": (status.get("issues") or [])[:10],
        "warnings": (status.get("warnings") or [])[:5],
        "note": (
            "Build ran in a temporary directory; nothing was flashed or saved to the workspace."
            if finished else "Build did not finish within the tool time limit."
        ),
    }


def _preflight_apply_config(
    layers: Dict[str, str], base_layers: Dict[str, Any], state: Dict[str, Any]
) -> Tuple[List[dict], List[str]]:
    """Engine self-check for a proposed apply_workspace_config edit.

    Returns (blocking_issues, notes). Blocking issues are CRITICAL/ERROR issues
    in changed layers or newly introduced ones; pre-existing errors in untouched
    layers do not block but are reported as notes.
    """
    merged = merge_layers(base_layers, layers)
    try:
        result = validate_service.validate_config(merged)
    except Exception as exc:  # noqa: BLE001 - never block edits when engine is unavailable
        return [], [f"引擎预检不可用（{type(exc).__name__}），已跳过自动校验"]

    issues = list(result.get("issues") or [])
    baseline_issues: Optional[List[dict]] = state.get("baseline_issues")
    if baseline_issues is None:
        base = merge_layers(base_layers, {})
        if base:
            try:
                baseline_issues = list(validate_service.validate_config(base).get("issues") or [])
            except Exception:  # noqa: BLE001
                baseline_issues = []
        else:
            baseline_issues = []
        state["baseline_issues"] = baseline_issues
    baseline_keys = {
        (i.get("layer"), i.get("code"), i.get("message")) for i in baseline_issues
    }

    changed = set(layers.keys())
    blocking: List[dict] = []
    preexisting: List[dict] = []
    warnings: List[dict] = []
    for issue in issues:
        if issue.get("severity") not in ("CRITICAL", "ERROR"):
            warnings.append(issue)
            continue
        key = (issue.get("layer"), issue.get("code"), issue.get("message"))
        if issue.get("layer") in changed or key not in baseline_keys:
            blocking.append(issue)
        else:
            preexisting.append(issue)

    notes: List[str] = []
    if preexisting:
        notes.append(f"引擎预检：未改动的层仍有 {len(preexisting)} 条既有错误（未阻止本次提交）")
    if warnings:
        notes.append(f"引擎预检：{len(warnings)} 条告警")
    return blocking, notes


# ---------------------------------------------------------------------------
# Tool-call plumbing
# ---------------------------------------------------------------------------

def _parse_call(index: int, call: dict) -> Dict[str, Any]:
    fn = str((call.get("function") or {}).get("name") or "")
    raw = (call.get("function") or {}).get("arguments")
    args: Optional[Dict[str, Any]] = None
    err = ""
    if isinstance(raw, dict):
        args = dict(raw)
    elif raw in (None, ""):
        args = {}
    elif isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                args = parsed
            else:
                err = "arguments JSON is not an object"
        except ValueError as exc:
            err = f"arguments are not valid JSON (possibly truncated): {exc}"
    else:
        err = "arguments have an unsupported type"
    return {
        "index": index,
        "id": str(call.get("id") or f"call_{index}"),
        "fn": fn,
        "args": args,
        "err": err,
    }


def _json_tool_result(payload: Dict[str, Any], limit: int = 6000) -> str:
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) > limit:
        return text[:limit] + "…(truncated)"
    return text


def _tool_batch_messages(
    calls: List[dict], outputs: Dict[str, str], assistant_content: str
) -> List[dict]:
    """Assistant tool_calls message + one tool message per call (API pairing rule)."""
    msgs: List[dict] = [{
        "role": "assistant",
        "content": assistant_content,
        "tool_calls": calls,
    }]
    for index, call in enumerate(calls):
        cid = str(call.get("id") or f"call_{index}")
        msgs.append({
            "role": "tool",
            "tool_call_id": cid,
            "content": outputs.get(cid, "skipped: one tool call is processed per step"),
        })
    return msgs


def _skipped_outputs(parsed: List[Dict[str, Any]], chosen_id: str, chosen_text: str) -> Dict[str, str]:
    return {
        p["id"]: (chosen_text if p["id"] == chosen_id else "skipped: another tool call in this batch is being handled")
        for p in parsed
    }


# ---------------------------------------------------------------------------
# Agent turn
# ---------------------------------------------------------------------------

async def run_llm_turn(
    user_message: str,
    workspace: Dict[str, Any],
    conversation_history: Optional[List[Dict[str, str]]],
    config: LLMConfig,
    *,
    task: Optional[Dict[str, Any]] = None,
    emit: Optional[Callable[[Dict[str, Any]], Any]] = None,
    continuation: bool = False,
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Run one agent round with tool calling + engine self-check.

    ``task`` is mutated in place: completed tool steps are appended to
    ``task["steps"]`` and ``task["_need_more"]`` is set when the round ended
    because a budget ran out while work remained (the route turns that into
    status ``continue``/``blocked``).  ``emit`` receives progress dicts
    (``{"type": "status"|"step", ...}``) for streaming to the UI.

    Returns (reply, proposal) where proposal is a frontend confirmation card
    dict or None.
    """
    if task is None:
        task = new_task(user_message)
    task.setdefault("steps", [])
    task.pop("_need_more", None)
    task["next_hint"] = ""

    def _need_more(hint: str) -> None:
        task["_need_more"] = True
        task["next_hint"] = str(hint or "")[:800]

    llm_message = _continuation_prompt(task) if continuation else user_message
    messages = build_messages(
        user_message=llm_message,
        workspace_snapshot=workspace,
        conversation_history=conversation_history,
    )
    base_layers = workspace.get("yaml_layers") if isinstance(workspace.get("yaml_layers"), dict) else {}
    state: Dict[str, Any] = {
        "workspace": workspace,
        "validation_left": _VALIDATION_BUDGET,
        "parse_left": _PARSE_BUDGET,
        "debug_status_left": _DEBUG_STATUS_BUDGET,
        "log_left": _LOG_TOOL_BUDGET,
        "build_left": _BUILD_BUDGET,
        "repair_left": _REPAIR_BUDGET,
        "baseline_issues": None,
        "last_error": "",
    }
    forced_choice: Optional[Any] = None
    nudged = False

    for step_idx in range(_MAX_STEPS):
        await _emit(emit, {
            "type": "status",
            "text": f"正在思考（第 {step_idx + 1} 步）…",
        })
        result = await call_llm(
            messages,
            config,
            stream=False,
            tools=TOOL_DEFINITIONS,
            tool_choice=forced_choice,
        )
        forced_choice = None

        if isinstance(result, dict) and result.get("tool_calls"):
            calls = [c for c in (result.get("tool_calls") or []) if isinstance(c, dict)]
            content = str(result.get("content") or "")
            if not calls:
                return content or "这个请求没能转成可执行动作，请补充说明。", None
            parsed = [_parse_call(i, call) for i, call in enumerate(calls)]

            # --- Server-side read-only tools: execute and continue the loop ---
            if all(p["fn"] in _SERVER_TOOLS for p in parsed):
                outputs: Dict[str, str] = {}
                for p in parsed:
                    if p["args"] is None:
                        outputs[p["id"]] = _json_tool_result({
                            "ok": False, "error": p["err"] or "invalid arguments",
                        })
                        continue
                    t0 = time.monotonic()
                    if p["fn"] == "run_validation":
                        if state["validation_left"] <= 0:
                            outputs[p["id"]] = _json_tool_result({
                                "ok": False,
                                "error": "run_validation budget exhausted for this turn; "
                                         "apply_workspace_config is still engine-preflighted on "
                                         "all merged layers — submit your proposal or answer the "
                                         "user instead of asking for more validation",
                            })
                            state["last_error"] = "run_validation 本轮次数已用完，需要继续校验"
                            continue
                        state["validation_left"] -= 1
                        await _emit(emit, {"type": "status", "text": "正在校验六层 YAML（引擎约束）…"})
                        res = await asyncio.to_thread(
                            run_validation_tool, base_layers, p["args"],
                        )
                        summary = _validation_summary(res)
                        if not res.get("ok"):
                            state["last_error"] = summary
                        await _record_step(
                            task, emit,
                            tool="run_validation",
                            status="ok" if res.get("ok") else "error",
                            summary=summary,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                        )
                        outputs[p["id"]] = _json_tool_result(res)
                    elif p["fn"] == "parse_eda_source":
                        if state["parse_left"] <= 0:
                            outputs[p["id"]] = _json_tool_result({
                                "ok": False,
                                "error": "parse_eda_source budget exhausted for this turn; "
                                         "use the already returned layers or answer the user",
                            })
                            state["last_error"] = "EDA 解析本轮次数已用完"
                            continue
                        state["parse_left"] -= 1
                        await _emit(emit, {"type": "status", "text": "正在解析上传的 EDA 工程…"})
                        res = await asyncio.to_thread(parse_eda_tool, p["args"])
                        summary = _parse_summary(res)
                        if not res.get("ok"):
                            state["last_error"] = summary
                        await _record_step(
                            task, emit,
                            tool="parse_eda_source",
                            status="ok" if res.get("ok") else "error",
                            summary=summary,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                        )
                        outputs[p["id"]] = _json_tool_result(res)
                    elif p["fn"] in ("get_debug_logs", "get_build_logs", "capture_serial"):
                        if state["log_left"] <= 0:
                            outputs[p["id"]] = _json_tool_result({
                                "ok": False, "error": "log tool budget exhausted for this turn",
                            })
                            continue
                        state["log_left"] -= 1
                        await _emit(emit, {"type": "status", "text": "正在读取运行日志…"})
                        if p["fn"] == "get_debug_logs":
                            res = await asyncio.to_thread(
                                get_debug_logs_tool, p["args"], state["workspace"],
                            )
                        elif p["fn"] == "get_build_logs":
                            res = await get_build_logs_tool(p["args"])
                        else:
                            res = await asyncio.to_thread(capture_serial_tool, p["args"])
                        summary = _log_summary(res)
                        if not res.get("ok"):
                            state["last_error"] = summary
                        await _record_step(
                            task, emit,
                            tool=p["fn"],
                            status="ok" if res.get("ok") else "error",
                            summary=summary,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                        )
                        outputs[p["id"]] = _json_tool_result(res)
                    elif p["fn"] == "get_debug_status":
                        if state["debug_status_left"] <= 0:
                            outputs[p["id"]] = _json_tool_result({
                                "ok": False,
                                "error": "get_debug_status budget exhausted for this turn",
                            })
                            continue
                        state["debug_status_left"] -= 1
                        await _emit(emit, {"type": "status", "text": "正在读取调试会话状态…"})
                        res = await debug_status_tool(p["args"], state["workspace"])
                        summary = _debug_summary(res)
                        if not res.get("ok"):
                            state["last_error"] = summary
                        await _record_step(
                            task, emit,
                            tool="get_debug_status",
                            status="ok" if res.get("ok") else "error",
                            summary=summary,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                        )
                        outputs[p["id"]] = _json_tool_result(res)
                    else:  # run_build
                        if state["build_left"] <= 0:
                            outputs[p["id"]] = _json_tool_result({
                                "ok": False,
                                "error": "run_build budget exhausted for this turn; "
                                         "use run_validation or apply_workspace_config instead",
                            })
                            state["last_error"] = "run_build 本轮次数已用完，需要继续构建验证"
                            continue
                        state["build_left"] -= 1
                        await _emit(emit, {
                            "type": "status",
                            "text": "正在生成固件并做 ARM 编译检查（约需数十秒）…",
                        })
                        res = await run_build_tool(base_layers, p["args"])
                        summary = _build_summary(res)
                        if not res.get("ok"):
                            state["last_error"] = summary
                        await _record_step(
                            task, emit,
                            tool="run_build",
                            status="ok" if res.get("ok") else "error",
                            summary=summary,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                        )
                        outputs[p["id"]] = _json_tool_result(res)
                print(
                    f"[luigi] server tools executed: {[p['fn'] for p in parsed]}",
                    flush=True,
                )
                messages = messages + _tool_batch_messages(calls, outputs, content)
                continue

            # --- Proposal tools (one per batch; the rest are marked skipped) ---
            entry = next((p for p in parsed if p["fn"] not in _SERVER_TOOLS), parsed[0])
            fn = entry["fn"]
            arguments = entry["args"]
            proposal = (
                proposal_from_tool(fn, arguments) if arguments is not None else None
            )

            if proposal is not None and proposal["action"] == "apply_config":
                t0 = time.monotonic()
                await _emit(emit, {"type": "status", "text": "正在做引擎预检…"})
                blocking, notes = _preflight_apply_config(
                    proposal["params"]["layers"], base_layers, state,
                )
                if blocking:
                    reason = format_engine_issues(blocking)
                    print(
                        f"[luigi] apply_workspace_config blocked by engine validation "
                        f"({len(blocking)} issue(s)): {reason[:300]}",
                        flush=True,
                    )
                    await _record_step(
                        task, emit,
                        tool="apply_workspace_config",
                        status="error",
                        summary=f"引擎预检未通过：{reason.splitlines()[0][:180] if reason else f'{len(blocking)} 个问题'}",
                        duration_ms=int((time.monotonic() - t0) * 1000),
                    )
                    if state["repair_left"] > 0:
                        state["repair_left"] -= 1
                        await _emit(emit, {
                            "type": "status",
                            "text": f"引擎预检未通过，正在修正配置（剩余 {state['repair_left']} 次修复）…",
                        })
                        outputs = _skipped_outputs(parsed, entry["id"], (
                            "ERROR: the hw2c engine rejected the proposed YAML. Fix these issues, "
                            "run_validation again if needed, then call apply_workspace_config with "
                            "the corrected complete YAML for the changed layers:\n" + reason
                        ))
                        messages = messages + _tool_batch_messages(calls, outputs, content)
                        forced_choice = _FORCED_APPLY
                        continue
                    _need_more(f"配置仍被引擎校验拒绝，需要继续修复：\n{reason}")
                    return (
                        "我按引擎校验结果修正了配置，但仍存在这些错误，未生成确认卡：\n" + reason,
                        None,
                    )
                await _record_step(
                    task, emit,
                    tool="apply_workspace_config",
                    status="ok",
                    summary="引擎预检通过，已生成确认卡等待用户确认",
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
                if notes:
                    existing = proposal["params"].get("notes") or ""
                    proposal["params"]["notes"] = "；".join(
                        ([existing] if existing else []) + notes
                    )
                proposal["params"]["engine_checked"] = True
                reply = content or f"我可以{proposal['label']}，请在确认卡中确认后执行。"
                if _UNVALIDATED_CAVEAT.search(reply):
                    reply = reply.rstrip() + _PREFLIGHT_CLEARED_NOTE
                return reply, proposal

            if proposal is not None:
                reply = content or f"我可以{proposal['label']}，请在确认卡中确认后执行。"
                return reply, proposal

            # Rejected tool call
            if arguments is None:
                reason = entry["err"] or "arguments could not be parsed"
            elif fn == "apply_workspace_config":
                _, reason = apply_config_proposal_ex(arguments)
            else:
                reason = f"tool {fn or 'unknown'} did not produce a valid proposal"
            print(f"[luigi] {fn or 'tool'} rejected: {reason[:300]}", flush=True)

            if fn == "apply_workspace_config" and state["repair_left"] > 0:
                state["repair_left"] -= 1
                await _record_step(
                    task, emit,
                    tool="apply_workspace_config",
                    status="error",
                    summary=f"工具调用无效：{reason[:180]}",
                )
                await _emit(emit, {
                    "type": "status",
                    "text": f"提交内容无效，正在重新生成配置（剩余 {state['repair_left']} 次修复）…",
                })
                outputs = _skipped_outputs(parsed, entry["id"], (
                    f"ERROR: {reason}. Call apply_workspace_config again with a concise, valid "
                    "call: summary plus complete, markdown-fence-free YAML strings for ONLY the "
                    "layers that change (task_yaml / bind_yaml / components_yaml / params_yaml / "
                    "pubsub_yaml; omit hardware_yaml unless pins, peripherals or clock must change)."
                ))
                messages = messages + _tool_batch_messages(calls, outputs, content)
                forced_choice = _FORCED_APPLY
                continue
            if fn == "apply_workspace_config":
                _need_more(f"apply_workspace_config 提交多次失败：{reason}")
            return content or "这个请求没能转成可执行动作，请补充说明。", None

        # --- Plain text response ---
        text = result if isinstance(result, str) else str(result)
        if not nudged and any(hint in text for hint in _PENDING_CARD_HINTS):
            nudged = True
            print(
                "[luigi] model announced a config card without calling "
                "apply_workspace_config; forcing a tool call",
                flush=True,
            )
            messages = messages + [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": (
                        "请直接调用 apply_workspace_config 工具提交刚才描述的配置改动"
                        "（完整 YAML，只包含改动的层，不要 markdown 代码围栏）；"
                        "提交前可先调用 run_validation 自检，有错误先修正。"
                    ),
                },
            ]
            forced_choice = _FORCED_APPLY
            continue
        return text, None

    # Step budget exhausted before the model produced a final answer.
    _need_more(state["last_error"] or "本轮 6 步思考预算已用完，任务尚未完成，请从中断处继续。")
    return "这个请求没能转成可执行动作，请补充说明。", None
