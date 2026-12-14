"""Server-side LLM config store for Luigi.

The API key is held in process memory only (optionally seeded from env vars)
and never written to disk — a local tool's config file would leak the key to
any process that can read the repo directory. Restarting the backend clears
the in-memory key; the frontend can re-submit it via the settings panel.

Precedence: explicit request config > server-stored config > env vars.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field

_LOCK = threading.Lock()


@dataclass
class ServerLLMConfig:
    """Mutable server-side LLM config (memory only)."""
    enabled: bool = False
    provider: str = "openai"
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    temperature: float = 0.7
    max_tokens: int = 2048
    source: str = field(default="none")  # "env" | "memory" | "none"


_config = ServerLLMConfig()


def _seed_from_env() -> None:
    """Seed config from environment variables at import time."""
    global _config
    model = os.environ.get("LUIGI_LLM_MODEL", "")
    if not model:
        return
    with _LOCK:
        _config = ServerLLMConfig(
            enabled=True,
            provider=os.environ.get("LUIGI_LLM_PROVIDER", "openai"),
            model=model,
            api_key=os.environ.get("LUIGI_LLM_API_KEY", ""),
            base_url=os.environ.get("LUIGI_LLM_BASE_URL", ""),
            temperature=float(os.environ.get("LUIGI_LLM_TEMPERATURE", "0.7")),
            max_tokens=int(os.environ.get("LUIGI_LLM_MAX_TOKENS", "2048")),
            source="env",
        )


_seed_from_env()


def get_config() -> dict:
    """Public view of the server config — never includes the API key."""
    with _LOCK:
        return {
            "enabled": _config.enabled,
            "provider": _config.provider,
            "model": _config.model,
            "base_url": _config.base_url,
            "temperature": _config.temperature,
            "max_tokens": _config.max_tokens,
            "source": _config.source,
            "has_api_key": bool(_config.api_key),
        }


def update_config(payload: dict) -> dict:
    """Update the in-memory config. ``api_key`` is write-only: accepted but
    never returned. Empty string for api_key keeps the existing key."""
    with _LOCK:
        if payload.get("provider"):
            _config.provider = str(payload["provider"])
        if payload.get("model") is not None:
            _config.model = str(payload["model"])
        if payload.get("base_url") is not None:
            _config.base_url = str(payload["base_url"])
        if payload.get("api_key"):  # write-only; empty keeps existing
            _config.api_key = str(payload["api_key"])
        if payload.get("temperature") is not None:
            _config.temperature = float(payload["temperature"])
        if payload.get("max_tokens") is not None:
            _config.max_tokens = int(payload["max_tokens"])
        if payload.get("enabled") is not None:
            _config.enabled = bool(payload["enabled"])
        # Keep the "env" provenance badge only while the env is still the
        # source of the key; anything else is a runtime (memory) override.
        if not (_config.source == "env" and _config.api_key):
            _config.source = "memory"
    return get_config()


def clear_config() -> dict:
    """Drop the in-memory config (env-seeded values are restored)."""
    global _config
    with _LOCK:
        _config = ServerLLMConfig()
    _seed_from_env()
    return get_config()


def effective_config() -> ServerLLMConfig | None:
    """Return the active config if LLM mode is usable, else None.

    Usable = enabled + model set + (api_key set OR provider is keyless like ollama).
    """
    with _LOCK:
        cfg = _config
    if not cfg.enabled or not cfg.model:
        return None
    if cfg.provider != "ollama" and not cfg.api_key:
        return None
    return cfg