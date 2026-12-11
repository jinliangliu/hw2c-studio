"""Engine health check service for HW2C Studio.

Detects whether the hw2c engine is available on this machine:
- hw2c repository exists and is a valid git repo
- Python version >= 3.10
- Toolchain: arm-none-eabi-gcc, cmake, ninja
- Optional: pyocd (for flashing)

Returns a structured report the frontend can render as a status badge
and a guided install card when something is missing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from paths import get_hw2c_root

# Minimum Python version hw2c requires (from pyproject.toml).
MIN_PYTHON = (3, 10)

# Toolchain binaries required for firmware compilation.
TOOLCHAIN = (
    "arm-none-eabi-gcc",
    "arm-none-eabi-objcopy",
    "arm-none-eabi-objdump",
    "arm-none-eabi-size",
    "cmake",
    "ninja",
)

# Optional tools for flashing (not required for basic generation).
OPTIONAL_TOOLS = ("pyocd",)


def _check_hw2c_root() -> dict[str, Any]:
    """Check hw2c repository existence and validity."""
    root = get_hw2c_root()
    result: dict[str, Any] = {
        "exists": root.exists(),
        "path": str(root),
        "is_git": False,
        "version": None,
    }
    if not root.exists():
        result["error"] = "hw2c repository not found"
        return result

    # Check if it's a git repo
    git_dir = root / ".git"
    if git_dir.exists():
        result["is_git"] = True
        # Try to get version from pyproject.toml
        pyproject = root / "pyproject.toml"
        if pyproject.is_file():
            try:
                content = pyproject.read_text(encoding="utf-8", errors="replace")
                # Simple regex for version = "x.y.z"
                import re
                match = re.search(r'version\s*=\s*"([^"]+)"', content)
                if match:
                    result["version"] = match.group(1)
            except Exception:
                pass

    # Check if it has the expected structure
    generator_dir = root / "generator"
    if not generator_dir.is_dir():
        result["warning"] = "hw2c root exists but generator/ directory missing"

    return result


def _check_python() -> dict[str, Any]:
    """Check Python version."""
    current = sys.version_info[:3]
    result: dict[str, Any] = {
        "version": f"{current[0]}.{current[1]}.{current[2]}",
        "meets_minimum": current >= MIN_PYTHON,
    }
    if not result["meets_minimum"]:
        result["error"] = f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required, found {result['version']}"
    return result


def _check_toolchain() -> dict[str, Any]:
    """Check required toolchain binaries."""
    missing = []
    found = []
    for tool in TOOLCHAIN:
        if shutil.which(tool) is None:
            missing.append(tool)
        else:
            found.append(tool)
    result: dict[str, Any] = {
        "complete": len(missing) == 0,
        "found": found,
        "missing": missing,
    }
    if missing:
        result["error"] = f"Missing toolchain: {', '.join(missing)}"
    return result


def _check_optional_tools() -> dict[str, Any]:
    """Check optional tools (pyocd for flashing)."""
    found = []
    missing = []
    for tool in OPTIONAL_TOOLS:
        if shutil.which(tool) is None:
            missing.append(tool)
        else:
            found.append(tool)
    return {"found": found, "missing": missing}


def get_engine_health() -> dict[str, Any]:
    """Full engine health report.

    Returns:
        {
          "ok": bool,              # True if all required components present
          "hw2c": {...},           # hw2c repo status
          "python": {...},         # Python version status
          "toolchain": {...},      # Required toolchain status
          "optional": {...},       # Optional tools status
          "missing": [...],        # List of missing required components
          "install_guide": {...},  # Installation instructions
        }
    """
    hw2c_status = _check_hw2c_root()
    python_status = _check_python()
    toolchain_status = _check_toolchain()
    optional_status = _check_optional_tools()

    missing = []
    if not hw2c_status["exists"]:
        missing.append("hw2c")
    if not python_status["meets_minimum"]:
        missing.append("python")
    missing.extend(toolchain_status["missing"])

    ok = len(missing) == 0 and hw2c_status["exists"] and python_status["meets_minimum"]

    # Build install guide
    install_guide = {
        "hw2c": {
            "url": "https://github.com/jinliangliu/hw2c",
            "commands": [
                "git clone https://github.com/jinliangliu/hw2c.git",
                "cd hw2c && pip install -e .",
            ],
        },
        "python": {
            "url": "https://www.python.org/downloads/",
            "note": f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required",
        },
        "toolchain": {
            "arm-none-eabi": {
                "url": "https://developer.arm.com/downloads/-/gnu-rm",
                "note": "GNU Arm Embedded Toolchain",
            },
            "cmake": {
                "url": "https://cmake.org/download/",
                "note": "CMake build system",
            },
            "ninja": {
                "url": "https://ninja-build.org/",
                "note": "Ninja build system",
            },
        },
    }

    return {
        "ok": ok,
        "hw2c": hw2c_status,
        "python": python_status,
        "toolchain": toolchain_status,
        "optional": optional_status,
        "missing": missing,
        "install_guide": install_guide,
    }


def get_install_commands() -> list[str]:
    """Return a list of shell commands to install missing components."""
    health = get_engine_health()
    commands = []

    if "hw2c" in health["missing"]:
        commands.extend(health["install_guide"]["hw2c"]["commands"])

    if health["toolchain"]["missing"]:
        # Platform-specific install hints
        if sys.platform == "win32":
            commands.append("# Install ARM GCC: https://developer.arm.com/downloads/-/gnu-rm")
            commands.append("# Install CMake: https://cmake.org/download/")
            commands.append("# Install Ninja: https://ninja-build.org/ (or: choco install ninja)")
        elif sys.platform == "darwin":
            commands.append("# Install ARM GCC: brew install --cask gcc-arm-embedded")
            commands.append("# Install CMake: brew install cmake")
            commands.append("# Install Ninja: brew install ninja")
        else:
            commands.append("# Install ARM GCC: sudo apt install gcc-arm-none-eabi")
            commands.append("# Install CMake: sudo apt install cmake")
            commands.append("# Install Ninja: sudo apt install ninja-build")

    return commands