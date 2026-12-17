"""Regression tests: malformed layer shapes yield structured issues, not crashes."""

from __future__ import annotations


def test_malformed_behavior_list_reports_schema_instead_of_crashing() -> None:
    from services.validate_service import validate_config

    layers = {
        "hardware": "mcu:\n  part: STM32G0B1RET6\npins: []\n",
        "task": "app_tasks: []\nbehavior:\n  - name: pomodoro\n",
        "bind": "interrupt: []\n",
    }
    res = validate_config(layers)
    assert res["ok"] is False
    assert any(
        i["layer"] == "task" and i["code"] == "E_SCHEMA" for i in res["issues"]
    )
    assert not any(i["code"] == "E_ENGINE" for i in res["issues"])


def test_malformed_behavior_regions_and_states_entries_are_structured() -> None:
    from services.validate_service import validate_config

    layers = {
        "hardware": "mcu:\n  part: STM32G0B1RET6\npins: []\n",
        "task": (
            "app_tasks: []\n"
            "behavior:\n"
            "  states:\n"
            "    - [bad]\n"
            "  regions:\n"
            "    - [bad]\n"
        ),
        "bind": "interrupt: []\n",
    }
    res = validate_config(layers)
    assert res["ok"] is False
    assert any(i["layer"] == "task" and i["code"] == "E_SCHEMA" for i in res["issues"])
    assert not any(i["code"] == "E_ENGINE" for i in res["issues"])


def test_malformed_pin_exti_list_skips_raw_cross_checks_safely() -> None:
    from services.validate_service import validate_config

    layers = {
        "hardware": (
            "mcu:\n"
            "  part: STM32G0B1RET6\n"
            "pins:\n"
            "  - id: PA0\n"
            "    function: GPIO_Input\n"
            "    label: KEY\n"
            "    exti: [bad]\n"
        ),
        "bind": "interrupt:\n  - pin: PA0\n    task: t1\n    event: EXTI0\n",
    }
    res = validate_config(layers)
    assert res["ok"] is False
    assert any(
        i["layer"] == "hardware" and i["code"] == "E_SCHEMA" for i in res["issues"]
    )
    assert not any(i["code"] == "E_ENGINE" for i in res["issues"])


def test_malformed_hardware_behavior_does_not_reach_collectors() -> None:
    from services.validate_service import validate_config

    layers = {
        "hardware": (
            "mcu:\n"
            "  part: STM32G0B1RET6\n"
            "pins: []\n"
            "behavior:\n"
            "  states:\n"
            "    - [bad]\n"
        ),
    }
    res = validate_config(layers)
    assert res["ok"] is False
    assert any(
        i["layer"] == "hardware" and i["code"] == "E_SCHEMA" for i in res["issues"]
    )
    assert not any(i["code"] == "E_ENGINE" for i in res["issues"])
