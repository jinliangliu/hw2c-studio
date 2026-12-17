"""Token/context stats + workspace Git versioning tests."""

from __future__ import annotations

from pathlib import Path


# ---------------------------------------------------------------------------
# Token / context statistics
# ---------------------------------------------------------------------------

def test_usage_sink_and_estimate_helpers() -> None:
    from services.llm_service import (
        analyze_context,
        estimate_tokens,
        record_llm_usage,
        reset_usage_sink,
        set_usage_sink,
        summarize_usage,
    )

    assert estimate_tokens("") == 0
    assert estimate_tokens("hello world") > 0
    assert estimate_tokens("你好世界") >= 3

    sink: list = []
    token = set_usage_sink(sink)
    try:
        record_llm_usage(
            {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150,
             "prompt_cache_hit_tokens": 40},
            payload={"model": "deepseek-flash", "messages": []},
            duration_ms=250,
        )
        record_llm_usage(
            None,
            payload={"model": "deepseek-flash", "messages": [{"role": "user", "content": "hi"}]},
            response_text="hello",
            duration_ms=100,
        )
    finally:
        reset_usage_sink(token)

    assert len(sink) == 2
    assert sink[0]["cached_prompt_tokens"] == 40 and sink[0]["estimated"] is False
    assert sink[1]["estimated"] is True and sink[1]["total_tokens"] > 0

    summary = summarize_usage(sink)
    assert summary["calls"] == 2
    assert summary["prompt_tokens"] == 120 + sink[1]["prompt_tokens"]
    assert summary["cached_prompt_tokens"] == 40
    assert summary["estimated"] is True
    assert len(summary["entries"]) == 2
    assert summarize_usage([]) is None

    messages = [
        {"role": "system", "content": "You are Luigi."},
        {"role": "system", "content": "Current workspace context:/nMCU: STM32"},
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "new question"},
    ]
    ctx = analyze_context(messages, None, [{"type": "function"}])
    assert set(ctx["breakdown"]) == {"system", "workspace", "history", "message", "tools"}
    assert ctx["breakdown"]["message"]["chars"] == len("new question")
    assert ctx["breakdown"]["history"]["chars"] == len("old question") + len("old answer")
    assert ctx["context_window"] == 128000
    assert 0 < ctx["used_pct"] < 100
    assert ctx["estimated_prompt_tokens"] == sum(v["tokens"] for v in ctx["breakdown"].values())


def test_chat_exposes_usage_and_context_breakdown(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from services import llm_service

    async def fake_call(messages, config, stream=False, tools=None, tool_choice=None):
        # Simulate provider usage reporting through the real sink hook.
        llm_service.record_llm_usage(
            {"prompt_tokens": 300, "completion_tokens": 12, "total_tokens": 312},
            payload={"model": config.model, "messages": messages},
            response_text="你好",
            duration_ms=88,
        )
        return "你好，我是 Luigi。"

    monkeypatch.setattr("services.luigi_agent.call_llm", fake_call)

    with TestClient(app) as client:
        resp = client.post("/api/assistant/chat", json={
            "message": "打个招呼",
            "workspace": {"has_yaml": True, "yaml_layers": {"task": "app_tasks: []\n"}},
            "llm_config": {"provider": "deepseek", "model": "deepseek-flash", "api_key": "test"},
        })
    body = resp.json()
    assert body["mode"] == "llm"
    assert body["usage"]["calls"] == 1
    assert body["usage"]["prompt_tokens"] == 300
    assert body["usage"]["completion_tokens"] == 12
    assert body["usage"]["total_tokens"] == 312
    assert body["context"]["context_window"] == 128000
    assert body["context"]["breakdown"]["message"]["chars"] == len("打个招呼")
    assert body["context"]["breakdown"]["workspace"]["tokens"] > 0
    assert body["context"]["breakdown"]["system"]["tokens"] > 0
    assert body["context"]["estimated_prompt_tokens"] > 0


# ---------------------------------------------------------------------------
# Workspaces + Git versioning
# ---------------------------------------------------------------------------

def _setup_ws_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HW2C_WORKSPACE_STORE", str(tmp_path / "workspaces.json"))
    monkeypatch.setenv("HW2C_WORKSPACES_DIR", str(tmp_path / "workspaces-root"))


def test_workspace_crud_and_active_switch(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient
    from app import app

    _setup_ws_env(monkeypatch, tmp_path)
    with TestClient(app) as client:
        initial = client.get("/api/workspaces").json()
        assert initial["active_id"] == "default"
        assert len(initial["workspaces"]) == 1
        assert initial["workspaces"][0]["name"] == "默认工作区"

        created = client.post("/api/workspaces", json={
            "name": "STM32 实验", "path": str(tmp_path / "custom-ws"),
            "description": "电机项目", "active": True,
        })
        assert created.status_code == 200, created.text
        data = created.json()
        assert data["active_id"] != "default"
        ws = data["workspace"]
        assert ws["name"] == "STM32 实验"
        assert ws["path"] == str((tmp_path / "custom-ws").resolve())

        # duplicate path rejected
        dup = client.post("/api/workspaces", json={"name": "重复", "path": str(tmp_path / "custom-ws")})
        assert dup.status_code == 400
        assert dup.json()["detail"]["code"] == "E_DUPLICATE_PATH"

        updated = client.put(f"/api/workspaces/{ws['id']}", json={
            "name": "STM32 实验 v2", "commit_template": "版本 {project} · {time}",
        }).json()
        assert updated["workspace"]["name"] == "STM32 实验 v2"

        # can't delete last workspace
        assert client.delete("/api/workspaces/default").status_code == 200
        last = client.delete(f"/api/workspaces/{ws['id']}")
        assert last.status_code == 400


def test_generate_into_workspace_commits_versions_and_restores(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from services import workspace_service

    _setup_ws_env(monkeypatch, tmp_path)
    if not workspace_service._git_available():
        import pytest
        pytest.skip("git not installed")

    # Replace the hw2c generator with a fast deterministic fake.
    def fake_gen(layers, output_dir: Path) -> int:
        output_dir.mkdir(parents=True, exist_ok=True)
        marker = layers["hardware"].strip()
        (output_dir / "main.c").write_text(f"/* {marker} */\nint main(void){{return 0;}}\n", encoding="utf-8")
        (output_dir / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n", encoding="utf-8")
        return 2

    monkeypatch.setattr(workspace_service, "_run_hw2c_gen", fake_gen)
    ws_path = tmp_path / "ws-git"
    llm_layers = lambda marker: {  # noqa: E731
        "hardware_yaml": f"mcu:/n  part: STM32G0B1RET6\n# {marker}\n",
        "task_yaml": "project:/n  name: demo\n",
    }

    with TestClient(app) as client:
        ws_id = client.post("/api/workspaces", json={
            "name": "版本工作区", "path": str(ws_path), "active": True,
        }).json()["workspace"]["id"]

        gen1 = client.post(f"/api/workspaces/{ws_id}/projects/generate", json={
            "project_name": "pomodoro", "hardware_yaml": llm_layers("v1")["hardware_yaml"],
            "task_yaml": llm_layers("v1")["task_yaml"], "message": "首版生成",
        })
        assert gen1.status_code == 200, gen1.text
        g1 = gen1.json()
        assert g1["changed"] is True and g1["versions"] == 1 and g1["files"] == 2
        assert g1["commit"]["message"] == "首版生成"
        repo = ws_path / "projects" / "pomodoro"
        assert (repo / "main.c").is_file()
        assert (repo / "hw2c_layers" / "hardware.yaml").read_text(encoding="utf-8").startswith("mcu:")
        assert (repo / ".git").is_dir()
        assert "v1" in (repo / "main.c").read_text(encoding="utf-8")

        # Same content again → no new commit
        gen_same = client.post(f"/api/workspaces/{ws_id}/projects/generate", json={
            "project_name": "pomodoro", "hardware_yaml": llm_layers("v1")["hardware_yaml"],
            "task_yaml": llm_layers("v1")["task_yaml"],
        }).json()
        assert gen_same["changed"] is False and gen_same["versions"] == 1

        # Second version
        gen2 = client.post(f"/api/workspaces/{ws_id}/projects/generate", json={
            "project_name": "pomodoro", "hardware_yaml": llm_layers("v2")["hardware_yaml"],
            "task_yaml": llm_layers("v2")["task_yaml"], "message": "第二版生成",
        }).json()
        assert gen2["changed"] is True and gen2["versions"] == 2
        assert "v2" in (repo / "main.c").read_text(encoding="utf-8")
        assert gen2["commit"]["message"] == "第二版生成"

        projects = client.get(f"/api/workspaces/{ws_id}/projects").json()
        assert [p["name"] for p in projects["projects"]] == ["pomodoro"]
        assert projects["projects"][0]["versions"] == 2

        versions = client.get(f"/api/workspaces/{ws_id}/projects/pomodoro/versions").json()["versions"]
        assert [v["message"] for v in versions[:2]] == ["第二版生成", "首版生成"]
        first_commit = versions[1]["commit"]

        # Restore first version → working tree back to v1 + new restore commit
        restored = client.post(
            f"/api/workspaces/{ws_id}/projects/pomodoro/restore", json={"commit": first_commit},
        )
        assert restored.status_code == 200, restored.text
        r = restored.json()
        assert r["restored"] == versions[1]["short"]
        assert r["versions"] == 3 and r["changed"] is True
        assert "恢复到版本" in r["commit"]["message"]
        assert "v1" in (repo / "main.c").read_text(encoding="utf-8")

        # Bad project name / bad commit rejected
        bad_name = client.post(f"/api/workspaces/{ws_id}/projects/generate", json={
            "project_name": "../escape", "hardware_yaml": "mcu: {}\n",
        })
        assert bad_name.status_code == 400
        assert bad_name.json()["detail"]["code"] == "E_INVALID_PROJECT"
        bad_commit = client.post(
            f"/api/workspaces/{ws_id}/projects/pomodoro/restore", json={"commit": "deadbeef"},
        )
        assert bad_commit.status_code == 404
