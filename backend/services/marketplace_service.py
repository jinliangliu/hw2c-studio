"""Marketplace service for HW2C Studio.

Scans hw2c/examples/ as built-in plugin library. Supports user-added local
plugin directories. Each plugin is a directory with six-layer YAML files
(hardware.yaml, task.yaml, components.yaml, bind.yaml, params.yaml, pubsub.yaml).

Plugins are categorized by naming convention:
- Module: mpu6050, spi_flash, pwm, etc.
- Driver: modbus, uart, i2c, etc.
- Business: fota_demo, knob_demo, thermo_pid_ctrl, etc.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from paths import get_hw2c_root

_HW2C_ROOT = get_hw2c_root()
LAYERS = ("hardware", "task", "components", "bind", "params", "pubsub")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")

# Category inference rules (name pattern → category)
CATEGORY_RULES = {
    "module": [
        r"mpu", r"sensor", r"spi", r"i2c", r"pwm", r"adc", r"dac",
        r"flash", r"eeprom", r"rtc", r"timer",
    ],
    "driver": [
        r"modbus", r"uart", r"usart", r"can", r"usb", r"eth",
        r"driver", r"hal",
    ],
    "business": [
        r"demo", r"pid", r"ctrl", r"control", r"fota", r"knob",
        r"thermo", r"solenoid", r"valve", r"mainboard",
    ],
}


def _check_name(name: str) -> str:
    """Validate plugin name (no path traversal)."""
    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or Path(name).name != name
        or not _SAFE_NAME.fullmatch(name)
    ):
        raise ValueError(f"E_FORBIDDEN: unsafe plugin name {name!r}")
    return name


def _infer_category(name: str) -> str:
    """Infer plugin category from name using pattern matching."""
    name_lower = name.lower()
    for category, patterns in CATEGORY_RULES.items():
        for pattern in patterns:
            if re.search(pattern, name_lower):
                return category
    return "other"


def _safe_read(root: Path, relative: str) -> str:
    """Read a file under root, rejecting traversal and absolute paths."""
    relative = _check_name(relative)
    base = root.resolve()
    target = (base / relative).resolve()
    if base != target.parent:
        raise ValueError(f"E_FORBIDDEN: path outside {base}: {relative}")
    if not target.is_file():
        raise FileNotFoundError(f"not found: {relative}")
    return target.read_text(encoding="utf-8")


def _get_plugin_summary(plugin_dir: Path) -> dict[str, Any]:
    """Extract summary from a plugin's hardware.yaml."""
    hw_path = plugin_dir / "hardware.yaml"
    summary = {
        "name": plugin_dir.name,
        "category": _infer_category(plugin_dir.name),
        "description": "Six-layer example",
        "mcu": "unknown",
        "pins": 0,
        "peripherals": 0,
        "layers": [],
    }

    if hw_path.is_file():
        try:
            doc = yaml.safe_load(hw_path.read_text(encoding="utf-8")) or {}
            mcu = (doc.get("mcu") or {}).get("part", "unknown")
            n_pins = len(doc.get("pins") or [])
            n_peri = len(doc.get("peripherals") or [])
            summary["mcu"] = mcu
            summary["pins"] = n_pins
            summary["peripherals"] = n_peri
            summary["description"] = f"{mcu} — {n_pins} pins, {n_peri} peripherals"
        except Exception:
            summary["description"] = "Six-layer example (hardware.yaml unreadable)"

    # List available layers
    for layer in LAYERS:
        if (plugin_dir / f"{layer}.yaml").is_file():
            summary["layers"].append(layer)

    return summary


def list_plugins() -> list[dict[str, Any]]:
    """List all built-in plugins from hw2c/examples/."""
    examples_dir = _HW2C_ROOT / "examples"
    if not examples_dir.is_dir():
        return []

    plugins = []
    for child in sorted(examples_dir.iterdir()):
        if not child.is_dir() or not _SAFE_NAME.fullmatch(child.name):
            continue
        plugins.append(_get_plugin_summary(child))

    return plugins


def list_local_plugins(local_dirs: list[str] | None = None) -> list[dict[str, Any]]:
    """List plugins from user-configured local directories.

    Args:
        local_dirs: Directory paths to scan. If None, reads from the
                    plugin_dir_store (env HW2C_PLUGIN_DIRS + saved config).
    """
    if local_dirs is None:
        from services import plugin_dir_store
        local_dirs = plugin_dir_store.get_dirs()
    if not local_dirs:
        return []

    plugins = []
    for dir_path in local_dirs:
        path = Path(dir_path)
        if not path.is_dir():
            continue
        for child in sorted(path.iterdir()):
            if not child.is_dir() or not _SAFE_NAME.fullmatch(child.name):
                continue
            # Check if it has at least one YAML file
            has_yaml = any((child / f"{layer}.yaml").is_file() for layer in LAYERS)
            if has_yaml:
                summary = _get_plugin_summary(child)
                summary["source"] = "local"
                summary["source_dir"] = str(path)
                plugins.append(summary)

    return plugins


def _resolve_plugin_dir(name: str) -> Path | None:
    """Resolve a plugin name to its directory (built-in first, then local)."""
    name = _check_name(name)
    builtin = _HW2C_ROOT / "examples" / name
    if builtin.is_dir():
        return builtin
    from services import plugin_dir_store
    for dir_path in plugin_dir_store.get_dirs():
        candidate = Path(dir_path) / name
        if candidate.is_dir():
            return candidate
    return None


def get_plugin(name: str, layer: str | None = None) -> dict[str, Any]:
    """Get one or all layers of a plugin.

    Args:
        name: Plugin name (directory name in examples/)
        layer: Optional specific layer to retrieve

    Returns:
        If layer is None: {name, hardware, task, components, bind, params, pubsub}
        If layer is specified: {name, layer, yaml}
    """
    name = _check_name(name)

    # Built-in examples first, then user-configured local directories
    plugin_dir = _resolve_plugin_dir(name)
    if plugin_dir is None:
        raise ValueError(f"E_FORBIDDEN: unknown plugin {name!r}")

    if layer is None:
        result: dict[str, Any] = {"name": name}
        for l in LAYERS:
            yaml_path = plugin_dir / f"{l}.yaml"
            if yaml_path.is_file():
                result[l] = _safe_read(plugin_dir, f"{l}.yaml")
        return result

    if layer not in LAYERS:
        raise ValueError(f"E_FORBIDDEN: unknown layer {layer!r}")

    yaml_path = plugin_dir / f"{layer}.yaml"
    if not yaml_path.is_file():
        raise FileNotFoundError(f"Layer {layer} not found in plugin {name}")

    return {
        "name": name,
        "layer": layer,
        "yaml": _safe_read(plugin_dir, f"{layer}.yaml"),
    }


def load_plugin(name: str) -> dict[str, str]:
    """Load all layers of a plugin for merging into workspace.

    Returns:
        Dict of layer_name → yaml_content
    """
    plugin = get_plugin(name)
    layers = {}
    for l in LAYERS:
        if l in plugin:
            layers[l] = plugin[l]
    return layers


def get_plugin_categories() -> dict[str, list[str]]:
    """Get plugins grouped by category."""
    plugins = list_plugins()
    categories: dict[str, list[str]] = {}
    for p in plugins:
        cat = p["category"]
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(p["name"])
    return categories