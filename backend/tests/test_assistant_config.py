"""Luigi workspace context + apply_workspace_config proposal tests."""

from __future__ import annotations

from routes.assistant import ChatRequest, _proposal_from_tool
from services.llm_service import TOOL_DEFINITIONS, _format_workspace_context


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
            "task": "app_tasks:/n  - name: defaultTask\n",
            "hardware": "mcu:/n  part: STM32G0B1RET6\n",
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
        "task_yaml": "app_tasks:/n  - name: timer\n",
        "bind_yaml": "interrupt: []\n",
        "notes": "按键使用 PD4",
    })
    assert proposal is not None
    assert proposal["action"] == "apply_config"
    assert proposal["params"]["layers"] == {
        "task": "app_tasks:/n  - name: timer\n",
        "bind": "interrupt: []\n",
    }
    assert proposal["params"]["notes"] == "按键使用 PD4"
    assert proposal["summary"] == "新增番茄时钟任务并绑定按键"


def test_apply_workspace_config_rejects_bad_inputs() -> None:
    # No layers
    assert _proposal_from_tool("apply_workspace_config", {"summary": "noop"}) is None
    # Missing summary
    assert _proposal_from_tool("apply_workspace_config", {"task_yaml": "app_tasks: []"}) is None
    # Invalid YAML
    assert _proposal_from_tool("apply_workspace_config", {
        "summary": "bad", "task_yaml": "app_tasks: [unclosed",
    }) is None
    # YAML that is not a mapping
    assert _proposal_from_tool("apply_workspace_config", {
        "summary": "list", "task_yaml": "- just\n- a list\n",
    }) is None
    # Oversized layer
    big = "app_tasks: []\n#" + ("x" * (300 * 1024))
    assert _proposal_from_tool("apply_workspace_config", {"summary": "big", "task_yaml": big}) is None


def test_chat_request_accepts_yaml_layers() -> None:
    req = ChatRequest(
        message="hi",
        workspace={"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
    )
    assert req.workspace is not None
    assert req.workspace.model_dump()["yaml_layers"]["task"] == "app_tasks: []\n"
