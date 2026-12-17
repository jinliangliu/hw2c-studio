"""DeepSeek provider defaults for Luigi's LLM configuration.

Defaults follow https://api-docs.deepseek.com/zh-cn/ (2026-12):
base_url https://api.deepseek.com, models deepseek-flash / deepseek-v4-pro.
"""

from __future__ import annotations

from services.llm_service import LLMConfig, _build_payload

TOOLS = [{
    "type": "function",
    "function": {"name": "noop", "description": "noop", "parameters": {"type": "object", "properties": {}}},
}]


def test_deepseek_defaults() -> None:
    cfg = LLMConfig(provider="deepseek", api_key="sk-test")
    assert cfg.base_url == "https://api.deepseek.com"
    assert cfg.model == "deepseek-flash"
    assert cfg.is_deepseek is True
    assert cfg.is_configured() is True


def test_deepseek_explicit_model_and_base_url_win() -> None:
    cfg = LLMConfig(
        provider="deepseek",
        model="deepseek-v4-pro",
        api_key="sk-test",
        base_url="https://proxy.example.com/v1/",
    )
    assert cfg.model == "deepseek-v4-pro"
    assert cfg.base_url == "https://proxy.example.com/v1"


def test_deepseek_requires_api_key() -> None:
    cfg = LLMConfig(provider="deepseek")
    assert cfg.is_configured() is False


def test_payload_disables_thinking_for_deepseek() -> None:
    cfg = LLMConfig(provider="deepseek", model="deepseek-flash", api_key="sk-test")
    payload = _build_payload([{"role": "user", "content": "hi"}], cfg, tools=TOOLS)
    # Thinking is ON by default on the API; with tools each follow-up must
    # echo reasoning_content, which Luigi's plain history does not carry.
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["tool_choice"] == "auto"
    # DeepSeek tool calls that rewrite YAML need room; the API's non-thinking
    # default is 8K, so a smaller configured value is floored to 8192.
    assert payload["max_tokens"] == 8192
    assert payload["model"] == "deepseek-flash"


def test_deepseek_without_tools_keeps_configured_max_tokens() -> None:
    cfg = LLMConfig(provider="deepseek", api_key="sk-test", max_tokens=4096)
    payload = _build_payload([{"role": "user", "content": "hi"}], cfg)
    assert payload["max_tokens"] == 4096
    larger = LLMConfig(provider="deepseek", api_key="sk-test", max_tokens=12000)
    assert _build_payload([], larger, tools=TOOLS)["max_tokens"] == 12000


def test_payload_omits_thinking_for_openai() -> None:
    cfg = LLMConfig(provider="openai", api_key="sk-test")
    assert cfg.model == "gpt-4o-mini"
    payload = _build_payload([{"role": "user", "content": "hi"}], cfg)
    assert "thinking" not in payload
    assert "tools" not in payload


def test_deepseek_via_custom_gateway_also_disables_thinking() -> None:
    cfg = LLMConfig(
        provider="openai",
        model="deepseek-flash",
        api_key="sk-test",
        base_url="https://api.deepseek.com/v1",
    )
    assert cfg.is_deepseek is True
    payload = _build_payload([{"role": "user", "content": "hi"}], cfg)
    assert payload["thinking"] == {"type": "disabled"}
