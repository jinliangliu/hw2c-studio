"""DeepSeek provider preset tests for Luigi's LLM configuration."""

from __future__ import annotations

from services.llm_service import LLMConfig


def test_deepseek_default_base_url() -> None:
    cfg = LLMConfig(provider="deepseek", model="deepseek-v4-flash", api_key="sk-test")
    assert cfg.base_url == "https://api.deepseek.com/v1"
    assert cfg.is_configured() is True


def test_explicit_base_url_wins() -> None:
    cfg = LLMConfig(
        provider="deepseek",
        model="deepseek-v4-pro",
        api_key="sk-test",
        base_url="https://proxy.example.com/v1",
    )
    assert cfg.base_url == "https://proxy.example.com/v1"


def test_deepseek_requires_api_key() -> None:
    cfg = LLMConfig(provider="deepseek", model="deepseek-v4-flash")
    assert cfg.is_configured() is False
