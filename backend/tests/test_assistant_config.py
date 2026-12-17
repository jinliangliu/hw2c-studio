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
    
    # Cut the JSON mid-string, as a max_tokens-truncated tool call would be.
    truncated = _valid_args()[:40]
    good = _tool_call_payload(_valid_args(), content="我根据现有引脚准备了番茄时钟配置。")
    fake, calls = _fake_call_sequence([_tool_call_payload(truncated, "设计说明"), good])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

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
    
    fake, calls = _fake_call_sequence([
        "好的，下面是配置改动，会弹出确认卡：",
        _tool_call_payload(_valid_args()),
    ])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "我要用这个工程硬件作个番茄时钟，你来配置一下",
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert len(calls) == 2
    assert calls[1]["tool_choice"]["function"]["name"] == "apply_workspace_config"


# ---------------------------------------------------------------------------
# Engine self-check: run_validation, preflight repair loop, run_build
# ---------------------------------------------------------------------------

def test_agent_tools_include_validation_and_build() -> None:
    names = {t["function"]["name"] for t in TOOL_DEFINITIONS}
    assert {"run_validation", "run_build"} <= names


def test_run_validation_tool_reports_engine_issues() -> None:
    from services.luigi_agent import run_validation_tool

    base = {"task": "app_tasks:/n  - name: a\n".replace("\\n", "\n")}
    bad = "app_tasks: bad\n".replace("\\n", "\n")
    res = run_validation_tool(base, {"task_yaml": bad})
    assert res["ok"] is False
    assert any(i["code"] == "E_SCHEMA" and i["layer"] == "task" for i in res["issues"])
    assert res["overridden_layers"] == ["task"]

    ok = run_validation_tool({"task": "app_tasks: []\n".replace("\\n", "\n")}, {})
    assert ok["ok"] is True and ok["issues"] == []

    empty = run_validation_tool({}, {})
    assert empty["ok"] is False and empty["issues"][0]["code"] == "E_NO_LAYERS"


def test_preflight_blocks_changed_layer_errors_and_ignores_preexisting() -> None:
    from services.luigi_agent import _preflight_apply_config

    base = {
        "hardware": "mcu: {part: BAD}\n",
        "task": "app_tasks: []\n",
    }
    state = {"baseline_issues": None}
    blocking, notes = _preflight_apply_config({"task": "app_tasks: []\n"}, base, state)
    assert blocking == []
    assert any("既有错误" in n for n in notes)

    blocking, _ = _preflight_apply_config({"task": "app_tasks: bad\n"}, base, state)
    assert blocking and any(i["layer"] == "task" and i["code"] == "E_SCHEMA" for i in blocking)


def test_chat_runs_run_validation_tool_then_proposes(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    validation_call = {
        "content": "",
        "tool_calls": [{
            "id": "call_v",
            "type": "function",
            "function": {
                "name": "run_validation",
                "arguments": json.dumps({"task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
            },
        }],
    }
    valid_apply = _tool_call_payload(
        json.dumps({"summary": "清空任务", "task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
        content="我先用引擎校验，再提交配置。",
    )
    fake, calls = _fake_call_sequence([validation_call, valid_apply])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "把任务清空",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert body["proposal"]["params"]["engine_checked"] is True
    assert len(calls) == 2
    tool_msgs = [m for m in calls[1]["messages"] if m.get("role") == "tool"]
    assert tool_msgs
    assert '"ok": true' in tool_msgs[0]["content"]


def test_chat_auto_repairs_config_rejected_by_engine(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    bad = _tool_call_payload(
        json.dumps({"summary": "改任务", "task_yaml": "app_tasks: bad\n"}, ensure_ascii=False),
        content="我改了任务。",
    )
    good = _tool_call_payload(
        json.dumps({"summary": "改任务", "task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
        content="已根据引擎校验修正。",
    )
    fake, calls = _fake_call_sequence([bad, good])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "改任务配置",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert body["proposal"]["params"]["layers"]["task"] == "app_tasks: []\n"
    assert len(calls) == 2
    assert calls[1]["tool_choice"] == {
        "type": "function", "function": {"name": "apply_workspace_config"},
    }
    tool_msgs = [m for m in calls[1]["messages"] if m.get("role") == "tool"]
    assert tool_msgs and "engine rejected" in tool_msgs[0]["content"]


def test_chat_gives_up_after_repair_budget_without_card(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    bad = _tool_call_payload(
        json.dumps({"summary": "改任务", "task_yaml": "app_tasks: bad\n"}, ensure_ascii=False),
        content="我改了任务。",
    )
    fake, calls = _fake_call_sequence([bad, bad, bad, bad])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "改任务配置",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["mode"] == "llm"
    assert body["proposal"] is None
    assert "仍存在这些错误" in body["reply"]
    assert len(calls) == 3  # initial + _REPAIR_BUDGET (2)


def test_chat_run_build_tool_budget(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from services import generate_service
    from services import luigi_agent

    submitted = []
    monkeypatch.setattr(generate_service, "submit_build", lambda layers, project_name="firmware": (
        submitted.append((layers, project_name)) or {"request_id": "abc123def456", "status": "queued"}
    ))
    monkeypatch.setattr(generate_service, "get_status", lambda rid: {
        "request_id": rid, "status": "succeeded", "compile_check": "passed",
        "issues": [], "warnings": [],
    })
    async def no_sleep(_seconds):
        return None
    monkeypatch.setattr(luigi_agent.asyncio, "sleep", no_sleep)

    build_call = {
        "content": "",
        "tool_calls": [{
            "id": "call_b",
            "type": "function",
            "function": {"name": "run_build", "arguments": "{}"},
        }],
    }
    build_call2 = {
        "content": "",
        "tool_calls": [{
            "id": "call_b2",
            "type": "function",
            "function": {"name": "run_build", "arguments": "{}"},
        }],
    }
    fake, calls = _fake_call_sequence([build_call, build_call2, "构建通过。"])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "帮我验证一下编译能不能过",
            "workspace": {
                "has_yaml": True,
                "yaml_layers": {"hardware": "mcu:/n  part: STM32G0B1RET6\n"},
            },
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["mode"] == "llm"
    assert body["proposal"] is None
    assert body["reply"] == "构建通过。"
    assert len(submitted) == 1
    tool_outputs = [
        m["content"] for m in calls[2]["messages"] if m.get("role") == "tool"
    ]
    assert any('"compile_check": "passed"' in t for t in tool_outputs)
    assert any("budget exhausted" in t for t in tool_outputs)


# ---------------------------------------------------------------------------
# Streaming progress + resumable task loop
# ---------------------------------------------------------------------------

def _parse_sse(raw: str):
    events = []
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        name, data_lines = "message", []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        events.append((name, json.loads("\n".join(data_lines))))
    return events


def test_chat_stream_emits_progress_and_final(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    validation_call = {
        "content": "",
        "tool_calls": [{
            "id": "call_v",
            "type": "function",
            "function": {
                "name": "run_validation",
                "arguments": json.dumps({"task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
            },
        }],
    }
    valid_apply = _tool_call_payload(
        json.dumps({"summary": "清空任务", "task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
        content="我先用引擎校验，再提交配置。",
    )
    fake, _calls = _fake_call_sequence([validation_call, valid_apply])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        with client.stream("POST", "/api/assistant/chat/stream", json={
            "message": "把任务清空",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        }) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            raw = "".join(resp.iter_text())

    events = _parse_sse(raw)
    names = [n for n, _ in events]
    assert "progress" in names
    assert names[-1] == "final"
    statuses = [
        d["text"] for n, d in events
        if n == "progress" and d.get("type") == "status"
    ]
    assert any("校验" in s for s in statuses)
    steps = [
        d["step"] for n, d in events
        if n == "progress" and d.get("type") == "step"
    ]
    assert [s["tool"] for s in steps] == ["run_validation", "apply_workspace_config"]
    assert steps[0]["status"] == "ok" and steps[0]["duration_ms"] >= 0
    final = events[-1][1]
    assert final["mode"] == "llm"
    assert final["proposal"]["action"] == "apply_config"
    assert final["task"]["status"] == "awaiting_confirmation"
    assert final["task"]["round"] == 1 and final["task"]["max_rounds"] == 3
    assert [s["tool"] for s in final["task"]["steps"]] == [
        "run_validation", "apply_workspace_config",
    ]


def test_task_auto_continues_in_next_round_after_repair_budget(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    bad = _tool_call_payload(
        json.dumps({"summary": "改任务", "task_yaml": "app_tasks: bad\n"}, ensure_ascii=False),
        content="我改了任务。",
    )
    good = _tool_call_payload(
        json.dumps({"summary": "改任务", "task_yaml": "app_tasks: []\n"}, ensure_ascii=False),
        content="已修正，提交配置。",
    )
    # Round 1: bad, bad, bad (2 repairs consumed, then give up → continue)
    # Round 2: good proposal
    fake, calls = _fake_call_sequence([bad, bad, bad, good])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)
    workspace = {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}}
    llm = {"provider": "deepseek", "api_key": "test"}

    with TestClient(app) as client:
        r1 = client.post("/api/assistant/chat", json={
            "message": "改任务配置", "workspace": workspace, "llm_config": llm,
        })
        body1 = r1.json()
        assert body1["mode"] == "llm"
        assert body1["proposal"] is None
        assert body1["task"]["status"] == "continue"
        assert body1["task"]["round"] == 1
        assert len(body1["task"]["steps"]) == 3
        assert all(s["status"] == "error" for s in body1["task"]["steps"])
        assert "仍存在这些错误" in body1["reply"]
        assert len(calls) == 3

        r2 = client.post("/api/assistant/chat", json={
            "message": "改任务配置",
            "workspace": workspace,
            "llm_config": llm,
            "task": body1["task"],
            "continue_task": True,
        })
        body2 = r2.json()
        assert body2["proposal"]["action"] == "apply_config"
        assert body2["task"]["status"] == "awaiting_confirmation"
        assert body2["task"]["round"] == 2
        assert len(body2["task"]["steps"]) == 4
        assert body2["task"]["steps"][-1]["status"] == "ok"
        assert len(calls) == 4
        prompt_msgs = [m for m in calls[3]["messages"] if m.get("role") == "user"]
        assert any("【任务续跑】" in str(m.get("content")) for m in prompt_msgs)
        assert any("改任务配置" in str(m.get("content")) for m in prompt_msgs)


def test_continue_task_blocked_after_max_rounds_without_calling_llm(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    fake, calls = _fake_call_sequence(["不应被调用"])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    task = {
        "id": "t1", "goal": "g", "round": 3, "max_rounds": 3,
        "status": "continue", "steps": [], "next_hint": "继续",
    }
    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "继续",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
            "task": task,
            "continue_task": True,
        })
    body = resp.json()
    assert len(calls) == 0
    assert body["mode"] == "llm"
    assert body["task"]["status"] == "blocked"
    assert "上限" in body["reply"]


def test_validation_budget_allows_more_than_three_calls(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    overrides = json.dumps({"task_yaml": TASK_YAML}, ensure_ascii=False)
    val_call = {
        "content": "",
        "tool_calls": [{
            "id": "call_v",
            "type": "function",
            "function": {"name": "run_validation", "arguments": overrides},
        }],
    }
    good = _tool_call_payload(_valid_args(), content="校验通过，提交配置。")
    fake, calls = _fake_call_sequence([val_call, val_call, val_call, val_call, good])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "配置番茄时钟",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert len(calls) == 5
    tool_msgs = [m for m in calls[4]["messages"] if m.get("role") == "tool"]
    assert len(tool_msgs) == 4
    assert not any("budget exhausted" in str(m.get("content")) for m in tool_msgs)


def test_preflight_note_clears_unvalidated_caveat(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app

    caveat = "本轮校验调用次数已用尽，bind/params 的改动未经校验，我会在提案中标注这一点。"
    good = _tool_call_payload(_valid_args(), content=caveat)
    fake, _calls = _fake_call_sequence([good])
    monkeypatch.setattr("services.luigi_agent.call_llm", fake)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "配置番茄时钟",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "api_key": "test"},
        })
    body = resp.json()
    assert body["proposal"]["action"] == "apply_config"
    assert "预检并通过" in body["reply"]
    assert "六层" in body["reply"]
