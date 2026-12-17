"""Tests for the EasyEDA Pro (.epro2) project parser and /api/parse wiring."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
import yaml

from services.epro2_parser import Epro2Error, parse_epro2


# ---------------------------------------------------------------------------
# Minimal .epro2 archive builder (record stream: header||payload|)
# ---------------------------------------------------------------------------

def _rec(kind: str, ticket: int, rid: str | None, payload: dict) -> str:
    head = {"type": kind, "ticket": ticket}
    if rid is not None:
        head["id"] = rid
    return json.dumps(head, ensure_ascii=False) + "||" + json.dumps(payload, ensure_ascii=False) + "|"


def _doc_head(doc_type: str, uuid: str, ticket: int) -> str:
    return _rec("DOCHEAD", ticket, None, {"docType": doc_type, "uuid": uuid})


def _build_epro2(pages: int = 1) -> bytes:
    lines: list[str] = []

    # --- STM32 symbol: PA8 (pin 36) and PB12 (pin 32) -----------------------
    mcu_sym = "sym_mcu"
    lines += [
        _doc_head("SYMBOL", mcu_sym, 1),
        _rec("META", 2, "META", {"title": "STM32G0B1RET6", "docType": 2}),
        _rec("PART", 3, None, {"BBOX": [-60, -165, 55, 165], "title": "STM32G0B1RET6.1"}),
        _rec("RECT", 4, "e1", {"partId": "p", "dotX1": -60, "dotY1": 165, "dotX2": 55, "dotY2": -165}),
        _rec("PIN", 5, "e2", {"partId": "p", "x": -70, "y": 0, "length": 10, "rotation": 0, "display": True}),
        _rec("ATTR", 6, "e3", {"partId": "p", "parentId": "e2", "key": "Pin Name", "value": "PA8",
                               "valueVisible": True, "x": -56, "y": 2, "rotation": 0,
                               "align": "LEFT_BOTTOM", "fontSize": 9.7}),
        _rec("ATTR", 7, "e4", {"partId": "p", "parentId": "e2", "key": "Pin Number", "value": "36",
                               "valueVisible": True, "x": -60, "y": -2, "rotation": 0,
                               "align": "RIGHT_BOTTOM", "fontSize": 9.7}),
        _rec("PIN", 8, "e5", {"partId": "p", "x": -70, "y": 10, "length": 10, "rotation": 0, "display": True}),
        _rec("ATTR", 9, "e6", {"partId": "p", "parentId": "e5", "key": "Pin Name", "value": "PB12",
                               "valueVisible": True, "x": -56, "y": 12, "rotation": 0,
                               "align": "LEFT_BOTTOM", "fontSize": 9.7}),
        _rec("ATTR", 10, "e7", {"partId": "p", "parentId": "e5", "key": "Pin Number", "value": "32",
                                "valueVisible": False, "x": -60, "y": 8, "rotation": 0,
                                "align": "RIGHT_BOTTOM", "fontSize": 9.7}),
    ]

    # --- LED symbol: anode at (0,0), cathode at (0,10) ----------------------
    led_sym = "sym_led"
    lines += [
        _doc_head("SYMBOL", led_sym, 20),
        _rec("META", 21, "META", {"title": "LED", "docType": 2}),
        _rec("PART", 22, None, {"BBOX": [-5, -5, 5, 15], "title": "LED.1"}),
        _rec("POLY", 23, "p1", {"partId": "q", "points": [{"x": -5, "y": 0}, {"x": 5, "y": 10}],
                                "closed": False}),
        _rec("PIN", 24, "p2", {"partId": "q", "x": 0, "y": 0, "length": 0, "rotation": 0, "display": True}),
        _rec("ATTR", 25, "p3", {"partId": "q", "parentId": "p2", "key": "Pin Name", "value": "A",
                                "valueVisible": True, "x": 1, "y": -1, "rotation": 0,
                                "align": "LEFT_BOTTOM", "fontSize": 9.7}),
        _rec("ATTR", 26, "p4", {"partId": "q", "parentId": "p2", "key": "Pin Number", "value": "1",
                                "valueVisible": False}),
        _rec("PIN", 27, "p5", {"partId": "q", "x": 0, "y": 10, "length": 0, "rotation": 0, "display": True}),
        _rec("ATTR", 28, "p6", {"partId": "q", "parentId": "p5", "key": "Pin Name", "value": "K",
                                "valueVisible": True, "x": 1, "y": 12, "rotation": 0,
                                "align": "LEFT_BOTTOM", "fontSize": 9.7}),
        _rec("ATTR", 29, "p7", {"partId": "q", "parentId": "p5", "key": "Pin Number", "value": "2",
                                "valueVisible": False}),
    ]

    # --- DEVICE documents wiring names to symbol uuids ----------------------
    lines += [
        _doc_head("DEVICE", "dev_mcu", 40),
        _rec("META", 41, "META", {"title": "STM32G0B1RET6", "attributes": {"Symbol": mcu_sym}}),
        _doc_head("DEVICE", "dev_led", 50),
        _rec("META", 51, "META", {"title": "LED", "attributes": {"Symbol": led_sym}}),
    ]

    # --- Schematic page -----------------------------------------------------
    # MCU placed at (200, -100): PA8 abs = (130, -100), PB12 abs = (130, -90)
    # LED placed at (300, -100): anode = (300, -100), cathode = (300, -90)
    for page_idx in range(pages):
        lines += [
            _doc_head("SCH_PAGE", f"page_{page_idx}", 100 + page_idx * 100),
            _rec("META", 101, "META", {"title": "Sheet_1", "zIndex": 1}),
            _rec("CANVAS", 102, "CANVAS", {"originX": 0, "originY": 0}),
            _rec("COMPONENT", 103, "c_mcu", {"locked": False, "zIndex": 1, "partId": "a", "groupId": "",
                                             "x": 200, "y": -100, "rotation": 0, "isMirror": False,
                                             "attrs": {"Symbol": mcu_sym, "Device": "dev_mcu"}}),
            _rec("ATTR", 104, "a1", {"parentId": "c_mcu", "key": "Designator", "value": "U1",
                                     "valueVisible": True, "x": 190, "y": -120, "rotation": 0,
                                     "align": "LEFT_BOTTOM", "fontSize": 9.7}),
            _rec("ATTR", 105, "a2", {"parentId": "c_mcu", "key": "Symbol", "value": mcu_sym,
                                     "valueVisible": False}),
            _rec("COMPONENT", 106, "c_led", {"locked": False, "zIndex": 2, "partId": "b", "groupId": "",
                                             "x": 300, "y": -100, "rotation": 0, "isMirror": False,
                                             "attrs": {"Symbol": led_sym, "Device": "dev_led"}}),
            _rec("ATTR", 107, "a3", {"parentId": "c_led", "key": "Designator", "value": "LED1",
                                     "valueVisible": True, "x": 290, "y": -120, "rotation": 0,
                                     "align": "LEFT_BOTTOM", "fontSize": 9.7}),
            _rec("ATTR", 108, "a4", {"parentId": "c_led", "key": "Name", "value": "LED",
                                     "valueVisible": True, "x": 290, "y": -112, "rotation": 0,
                                     "align": "LEFT_BOTTOM", "fontSize": 9.7}),
            # Wire: MCU PA8 (130, -100) → LED anode (300, -100), labelled LED0
            _rec("WIRE", 109, "w1", {"groupId": "", "locked": False, "zIndex": 3}),
            _rec("LINE", 110, "l1", {"lineGroup": "w1", "startX": 130, "startY": -100,
                                     "endX": 300, "endY": -100}),
            _rec("ATTR", 111, "nl1", {"parentId": "w1", "key": "NET", "value": "LED0",
                                      "valueVisible": True, "x": 180, "y": -102, "rotation": 0,
                                      "fontSize": 9.7}),
            # Wire: MCU PB12 (130, -90) → LED cathode (300, -90), hidden net
            # label (valueVisible=false) names the net but is not drawn.
            _rec("WIRE", 112, "w2", {"groupId": "", "locked": False, "zIndex": 4}),
            _rec("LINE", 113, "l2", {"lineGroup": "w2", "startX": 130, "startY": -90,
                                     "endX": 300, "endY": -90}),
            _rec("ATTR", 114, "nl2", {"parentId": "w2", "key": "NET", "value": "HIDDEN_NET",
                                      "valueVisible": False, "x": 180, "y": -92, "rotation": 0,
                                      "fontSize": 9.7}),
        ]

    epru = "\n".join(lines)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("project2.json", json.dumps({"title": "Demo Project"}))
        zf.writestr("Demo Project.epru", epru)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_parse_epro2_rebuilds_enet_and_scene() -> None:
    res = parse_epro2(_build_epro2())
    assert res["title"] == "Demo Project"
    enet = json.loads(res["enet_json"])

    u1 = enet["components"]["c_mcu"]
    assert u1["props"]["Designator"] == "U1"
    assert u1["props"]["Value"] == "STM32G0B1RET6"
    pa8 = u1["pinInfoMap"]["36"]
    assert pa8["name"] == "PA8"
    assert pa8["net"] == "LED0"

    led = enet["components"]["c_led"]
    assert led["pinInfoMap"]["1"]["net"] == "LED0"
    # Hidden net labels still name the net (PB12 → LED cathode).
    assert led["pinInfoMap"]["2"]["net"] == "HIDDEN_NET"
    assert u1["pinInfoMap"]["32"]["net"] == "HIDDEN_NET"

    scene = res["schematic"]
    assert scene["title"] == "Demo Project"
    assert scene["stats"]["components"] == 2
    assert scene["stats"]["wires"] == 2
    refs = {c["ref"] for c in scene["components"] if c["ref"]}
    assert refs == {"U1", "LED1"}
    assert [w["net"] for w in scene["wires"]] == ["LED0", "HIDDEN_NET"]
    label_texts = [lbl["text"] for lbl in scene["labels"]]
    assert "LED0" in label_texts
    # Hidden labels must not be rendered (would duplicate power symbol names).
    assert "HIDDEN_NET" not in label_texts
    # transformed pin line: MCU PA8 pin at (130, -100) extends to (140, -100)
    mcu_scene = next(c for c in scene["components"] if c["ref"] == "U1")
    pin_lines = [p for p in mcu_scene["prims"] if p["t"] == "line"]
    assert {"t": "line", "x1": 130.0, "y1": -100.0, "x2": 140.0, "y2": -100.0} in pin_lines
    # bounds cover the wire end point
    assert scene["bounds"]["minX"] <= 130
    assert scene["bounds"]["maxX"] >= 300


def test_parse_epro2_rejects_bad_input() -> None:
    with pytest.raises(Epro2Error):
        parse_epro2(b"")
    with pytest.raises(Epro2Error):
        parse_epro2(b"not a zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("project2.json", json.dumps({"title": "x"}))
    with pytest.raises(Epro2Error, match="No .epru"):
        parse_epro2(buf.getvalue())


def test_multiple_pages_note() -> None:
    res = parse_epro2(_build_epro2(pages=2))
    assert any("2 schematic pages" in n for n in res["notes"])


def test_parse_route_accepts_epro2_and_generates_firmware() -> None:
    from fastapi.testclient import TestClient
    from app import app

    raw = _build_epro2()
    with TestClient(app) as client:
        resp = client.post(
            "/api/parse",
            files={"netlist": ("Demo Project.epro2", raw, "application/octet-stream")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok", body.get("warning")
        assert body["mcu"]["part"] == "STM32G0B1RET6"
        pins = {p["id"]: p for p in body["pins"]}
        assert pins["PA8"]["label"] == "LED_LED1"
        assert pins["PA8"]["function"] == "GPIO_Output"
        hw = yaml.safe_load(body["hardware_yaml"])
        assert hw["mcu"]["part"] == "STM32G0B1RET6"
        assert body["schematic"]["stats"]["components"] == 2
        assert body["schematic"]["stats"]["wires"] == 2

        gen = client.post("/api/generate", json={
            "hardware_yaml": body["hardware_yaml"],
            "task_yaml": body["task_yaml"],
            "components_yaml": body["components_yaml"],
            "bind_yaml": body["bind_yaml"],
            "params_yaml": body["params_yaml"],
            "pubsub_yaml": body["pubsub_yaml"],
            "project_name": "epro2_test",
        })
        assert gen.status_code == 200, gen.text[:300]
        assert gen.content[:2] == b"PK"


def test_parse_route_reports_corrupt_epro2() -> None:
    from fastapi.testclient import TestClient
    from app import app

    with TestClient(app) as client:
        resp = client.post(
            "/api/parse",
            files={"netlist": ("broken.epro2", b"PK\x03\x04garbage", "application/octet-stream")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "error"
        assert "EasyEDA project parse failed" in body["warning"]


def test_instance_rotation_is_counter_clockwise_in_sheet_coords() -> None:
    """EasyEDA Pro rotation is CCW in the y-down sheet space (GND / VCC)."""
    from services.epro2_parser import _xform

    comp = {"x": 100.0, "y": 200.0, "rotation": 90, "isMirror": False}
    # Local +y (a GND stem hanging down at 0°) turns to +x (right) at 90° CCW.
    x, y = _xform(0.0, 10.0, comp)
    assert round(x, 6) == 110.0
    assert round(y, 6) == 200.0
    # Rotation 270 turns the same stem to -x (left).
    comp270 = {"x": 100.0, "y": 200.0, "rotation": 270, "isMirror": False}
    x, y = _xform(0.0, 10.0, comp270)
    assert round(x, 6) == 90.0
    assert round(y, 6) == 200.0
