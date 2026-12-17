"""POST /api/parse — failure reporting + EasyEDA Pro 2.0 netlist support.

The engine used to return an empty "ok" result when parsing failed, which made
the frontend render a blank default chip silently. These tests pin down the
contract: parse failures come back as status="error" with the engine reason in
``warning``, and Pro 2.0 exports (Name instead of Value, package-numbered pins)
parse into real GPIO pins/peripherals.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app import app  # noqa: E402


def _v2_netlist() -> bytes:
    enet = {
        "version": "2.0.0",
        "components": {
            "gge_u2": {
                "props": {
                    "Designator": "U2",
                    "Name": "STM32G0B1RET6",
                    "Manufacturer Part": "STM32G0B1RET6",
                },
                "pinInfoMap": {
                    "8": {"name": "VDD/VDDA", "number": "8", "net": "+3.3V"},
                    "59": {"name": "PB5", "number": "59", "net": "LED0"},
                },
            },
            "gge_led": {
                "props": {"Designator": "LED1", "Name": "BL-HB335A-TRE"},
                "pinInfoMap": {
                    "1": {"name": "C", "number": "1", "net": "LED0"},
                },
            },
        },
    }
    return json.dumps(enet).encode("utf-8")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_parse_failure_is_reported_as_error(client) -> None:
    payload = json.dumps({"version": "2.0.0", "components": {}}).encode()
    resp = client.post(
        "/api/parse",
        files={"netlist": ("empty.enet", payload, "application/octet-stream")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "error"
    assert body["warning"]
    assert "No components found" in body["warning"]
    assert body["hardware_yaml"] == ""


def test_parse_malformed_netlist_reports_error(client) -> None:
    resp = client.post(
        "/api/parse",
        files={"netlist": ("bad.enet", b"this is not a netlist", "application/octet-stream")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "error"
    assert body["warning"]


def test_parse_pro_v2_netlist(client) -> None:
    resp = client.post(
        "/api/parse",
        files={"netlist": ("v2.enet", _v2_netlist(), "application/octet-stream")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok", body.get("warning")
    assert body["mcu"]["part"] == "STM32G0B1RET6"

    pins = {p["id"]: p for p in body["pins"]}
    assert pins["PB5"]["label"] == "LED_LED1"
    assert pins["PB5"]["function"] == "GPIO_Output"
    assert "VDD/VDDA" not in pins
