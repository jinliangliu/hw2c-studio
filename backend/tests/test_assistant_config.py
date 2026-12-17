"""Luigi workspace context + apply_workspace_config proposal tests."""

from __future__ import annotations

import json

from routes.assistant import ChatRequest, _proposal_from_tool
from services.llm_service import TOOL_DEFINITIONS, _format_workspace_context

TASK_YAML = "app_tasks:\n  - name: pomodoro_task\n    priority: 2\n"
BIND_YAML = "interrupt: []\n"


def test_workspace_context_carries_concrete_data() -> None:
    snapshot = {
        "mcu": {"part": "STM32G0B1RET6", "core_clock_mhz": 64, "flash_kb": 512, "ram_kb": 144},
        "pins": [
            {"id": "PA8", "function": "GPIO_Output", "label": "LED_LED2", "af": 0},
            {"id": "PB12", "function": "GPIO_Output", "label": "SPI2_NSS", "af": 0},
        ],
        "peripherals": [
            {"name": "zb25vq80asig", "type": "SPI_Flash_Generic", "bus": "SPI2", "chip_select_pin": "PB12"},
        ],
        "tasks": [{"name": "defaultTask", "priority": 1, "stack_size": 512}],
        "validation_issues": [
            {"severity": "error", "message": "pin PA8 assigned twice", "pins": ["PA8"]},
            {"severity": "warning", "message": "unused peripheral"},
        ],
        "yaml_layers": {
            "task": "app_tasks:\n  - name: defaultTask\n",
            "hardware": "mcu:\n  part: STM32G0B1RET6\n",
        },
    }
    ctx = _format_workspace_context(snapshot)
    assert "STM32G0B1RET6" in ctx
    assert "zb25vq80asig" in ctx and "SPI2" in ctx
    assert "PA8 GPIO_Output label=LED_LED2" in ctx
    assert "defaultTask" in ctx
    assert "pin PA8 assigned twice [pins: PA8]" in ctx
    assert "--- task.yaml (current) ---" in ctx
    assert "app_tasks:" in ctx
    assert "do not ask the user" in ctx


def test_apply_workspace_config_tool_is_registered() -> None:
    names = {t["function"]["name"] for t in TOOL_DEFINITIONS}
    assert "apply_workspace_config" in names
    tool = next(t for t in TOOL_DEFINITIONS if t["function"]["name"] == "apply_workspace_config")
    props = tool["function"]["parameters"]["properties"]
    for key in ("task_yaml", "bind_yaml", "hardware_yaml", "components_yaml", "params_yaml", "pubsub_yaml"):
        assert key in props
    assert tool["function"]["parameters"]["required"] == ["summary"]


def test_apply_workspace_config_proposal_valid() -> None:
    proposal = _proposal_from_tool("apply_workspace_config", {
        "summary": "新增番茄时钟任务并绑定按键",
        "task_yaml": TASK_YAML,
        "bind_yaml": BIND_YAML,
        "notes": "按键使用 PD4",
    })
    assert proposal is not None
    assert proposal["action"] == "apply_config"
    assert proposal["params"]["layers"] == {"task": TASK_YAML, "bind": BIND_YAML}
    assert proposal["params"]["notes"] == "按键使用 PD4"
    assert proposal["summary"] == "新增番茄时钟任务并绑定按键"


def test_apply_workspace_config_rejects_bad_inputs() -> None:
    assert _proposal_from_tool("apply_workspace_config", {"summary": "noop"}) is None
    assert _proposal_from_tool("apply_workspace_config", {"task_yaml": TASK_YAML}) is None
    assert _proposal_from_tool("apply_workspace_config", {
        "summary": "bad", "task_yaml": "app_tasks: [unclosed",
    }) is None
    assert _proposal_from_tool("apply_workspace_config", {
        "summary": "list", "task_yaml": "- just\n- a list\n",
    }) is None
    big = "app_tasks: []\n#" + ("x" * (300 * 1024))
    assert _proposal_from_tool("apply_workspace_config", {"summary": "big", "task_yaml": big}) is None


def test_chat_request_accepts_yaml_layers() -> None:
    req = ChatRequest(
        message="hi",
        workspace={"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
    )
    assert req.workspace is not None
    assert req.workspace.model_dump()["yaml_layers"]["task"] == "app_tasks: []\n"


def test_apply_config_accepts_fenced_yaml_and_nested_layers() -> None:
    inner = TASK_YAML.rstrip("\n")
    fenced = "```yaml\n" + inner + "\n```"
    proposal = _proposal_from_tool("apply_workspace_config", {
        "summary": "新增 pomodoro 任务",
        "task_yaml": fenced,
    })
    assert proposal is not None
    assert proposal["params"]["layers"]["task"] == inner

    nested = _proposal_from_tool("apply_workspace_config", {
        "summary": "嵌套写法",
        "layers": {"task_yaml": TASK_YAML, "bind": BIND_YAML},
    })
    assert nested is not None
    assert set(nested["params"]["layers"]) == {"task", "bind"}


def test_apply_config_reports_rejection_reason() -> None:
    from routes.assistant import _apply_config_proposal_ex

    prop, reason = _apply_config_proposal_ex({
        "summary": "坏配置",
        "task_yaml": "app_tasks: [unclosed",
        "bind_yaml": BIND_YAML,
    })
    assert prop is None
    assert "task.yaml" in reason and "YAML" in reason

    prop, reason = _apply_config_proposal_ex({"summary": "空", "task_yaml": ""})
    assert prop is None
    assert "no YAML layer" in reason


def _fake_call_sequence(results):
    calls = []

    async def fake_call(messages, config, stream=False, tools=None, tool_choice=None):
        calls.append({"messages": list(messages), "tool_choice": tool_choice})
        return results[min(len(calls) - 1, len(results) - 1)]

    return fake_call, calls


def _tool_call_payload(arguments_text: str, content: str = ""):
    return {
        "content": content,
        "tool_calls": [{
            "id": "call_1",
            "type": "function",
            "function": {"name": "apply_workspace_config", "arguments": arguments_text},
        }],
    }


def _valid_args() -> str:
    return json.dumps({"summary": "新增番茄时钟任务", "task_yaml": TASK_YAML}, ensure_ascii=False)


def test_chat_retries_truncated_tool_call_with_forced_tool(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from routes import assistant as assistant_route

    # Cut the JSON mid-string, as a max_tokens-truncated tool call would be.
    truncated = _valid_args()[:40]
    good = _tool_call_payload(_valid_args(), content="我根据现有引脚准备了番茄时钟配置。")
    fake, calls = _fake_call_sequence([_tool_call_payload(truncated, "设计说明"), good])
    monkeypatch.setattr(assistant_route, "call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "我要用这个工程硬件作个番茄时钟，你来配置一下",
            "llm_config": {
                "provider": "deepseek", "model": "deepseek-flash",
                "api_key": "test", "base_url": "https://api.deepseek.com",
            },
        })
    body = resp.json()
    assert resp.status_code == 200
    assert body["mode"] == "llm"
    assert body["proposal"]["action"] == "apply_config"
    assert "task" in body["proposal"]["params"]["layers"]
    assert len(calls) == 2
    assert calls[1]["tool_choice"] == {
        "type": "function", "function": {"name": "apply_workspace_config"},
    }
    tool_msgs = [m for m in calls[1]["messages"] if m.get("role") == "tool"]
    assert tool_msgs and tool_msgs[0]["content"].startswith("ERROR:")


def test_chat_forces_tool_call_when_reply_only_announces_card(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from routes import assistant as assistant_route

    fake, calls = _fake_call_sequence([
        "好的，下面是配置改动，会弹出确认卡：",
        _tool_call_payload(_valid_args()),
    ])
    monkeypatch.setattr(assistant_route, "call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "我要用这个工程硬件作个番茄时钟，你来配置一下",
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert len(calls) == 2
    assert calls[1]["tool_choice"]["function"]["name"] == "apply_workspace_config"
