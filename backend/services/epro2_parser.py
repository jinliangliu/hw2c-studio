"""EasyEDA Pro (``.epro2``) project archive parser for HW2C Studio.

An ``.epro2`` file is a ZIP archive holding ``project2.json`` and one
``*.epru`` document stream. The stream is line oriented::

    {"type": "COMPONENT", "ticket": 2, "id": "e1"}||{"locked": false, ...}|

``DOCHEAD`` records open a new document (SYMBOL / DEVICE / SCH_PAGE / PCB /
FOOTPRINT ...); the records that follow belong to it until the next DOCHEAD.

Two artefacts are produced from the schematic page:

* ``enet_json`` — a synthetic EasyEDA ``.enet`` netlist (components + pin net
  map) rebuilt from wire geometry, net labels and power flags, so the
  existing hw2c pipeline can consume the project without an export step.
* ``schematic`` — a flattened scene in absolute sheet coordinates for the
  front-end SVG preview (symbol graphics, pins, wires, net labels, text).

Geometry notes (verified against EasyEDA Pro 4.1 exports):

* Symbol pins / graphics use the symbol's local coordinate system; the
  instance coordinate is ``component.(x, y)`` after mirroring X and then
  rotating by ``component.rotation`` degrees.
* Sheet coordinates use SVG orientation (y grows downward), so no axis flip
  is needed.
* A ``LINE`` record with ``lineGroup = <wire id>`` is one segment of that
  wire; a net label is an ``ATTR`` with ``key = "NET"`` whose ``parentId``
  is the wire id.
* Power flags (GND / +3.3V / VCC ...) are ``COMPONENT`` records carrying a
  ``Global Net Name`` attribute and a single pin.
"""

from __future__ import annotations

import io
import json
import math
import re
import zipfile
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Maximum archive sizes accepted (defensive cap; real projects are < 20 MB).
_MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
_MAX_EPRU_BYTES = 64 * 1024 * 1024

# Geometry tolerance in sheet units (EasyEDA schematic grid is 10 units).
_EPS = 0.6

# Bare MCU pin names used as nets on header fan-outs; a functional label on
# the same net (via a net tie) wins over these when naming the net.
_MCU_PIN_NET_RE = re.compile(r"^(?:P[A-K]\d{1,2}|N\$\d+)$")

_ANCHOR_MAP = {
    "LEFT_BOTTOM": "start",
    "LEFT_MIDDLE": "start",
    "LEFT_TOP": "start",
    "RIGHT_BOTTOM": "end",
    "RIGHT_MIDDLE": "end",
    "RIGHT_TOP": "end",
    "CENTER_BOTTOM": "middle",
    "CENTER_MIDDLE": "middle",
    "CENTER_TOP": "middle",
}


class Epro2Error(ValueError):
    """Raised when an .epro2 archive cannot be parsed."""


# ---------------------------------------------------------------------------
# Record stream
# ---------------------------------------------------------------------------

def _split_records(text: str) -> List[Tuple[dict, dict]]:
    """Parse the ``header||payload|`` line format; malformed lines are skipped."""
    records: List[Tuple[dict, dict]] = []
    for line in text.splitlines():
        if "||" not in line:
            continue
        head, _, payload = line.partition("||")
        try:
            h = json.loads(head)
            p = json.loads(payload.rstrip("|"))
        except json.JSONDecodeError:
            continue
        if isinstance(h, dict) and isinstance(p, dict):
            records.append((h, p))
    return records


def _group_documents(records: Iterable[Tuple[dict, dict]]) -> List[Dict[str, Any]]:
    """Split a flat record list into documents opened by DOCHEAD records."""
    docs: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for h, p in records:
        if h.get("type") == "DOCHEAD":
            current = {"head": p, "records": []}
            docs.append(current)
        elif current is not None:
            current["records"].append((h, p))
    return docs


def _doc_meta(doc: Dict[str, Any]) -> dict:
    for h, p in doc["records"]:
        if h.get("type") == "META":
            return p
    return {}


# ---------------------------------------------------------------------------
# Symbol / device library
# ---------------------------------------------------------------------------

def _collect_pin_attrs(records: List[Tuple[dict, dict]]) -> Dict[str, Dict[str, dict]]:
    """Map element id → {attr key: ATTR payload} for records with a parentId."""
    by_parent: Dict[str, Dict[str, dict]] = defaultdict(dict)
    for h, p in records:
        if h.get("type") == "ATTR":
            pid = p.get("parentId")
            if pid:
                by_parent[str(pid)][str(p.get("key", ""))] = p
    return by_parent


def _text_entry(p: dict, x: float, y: float, text: str, rot: float,
                size: float, anchor: str) -> dict:
    return {
        "t": "text",
        "x": round(x, 2),
        "y": round(y, 2),
        "text": text,
        "rot": round(rot, 2),
        "size": round(size, 2),
        "anchor": _ANCHOR_MAP.get(str(p.get("align", "")), anchor),
    }


def _symbol_from_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Extract graphics, pins and pin-label texts from a SYMBOL document."""
    records = doc["records"]
    pin_attrs = _collect_pin_attrs(records)
    meta = _doc_meta(doc)
    prims: List[dict] = []
    pins: List[dict] = []
    texts: List[dict] = []

    for h, p in records:
        rtype = h.get("type")
        if rtype == "POLY":
            pts = [[round(pt.get("x", 0), 2), round(pt.get("y", 0), 2)]
                   for pt in (p.get("points") or []) if isinstance(pt, dict)]
            if len(pts) >= 2:
                prims.append({
                    "t": "poly",
                    "pts": pts,
                    "closed": bool(p.get("closed")),
                    "fill": bool(p.get("fillColor")),
                })
        elif rtype == "RECT":
            x1, y1 = p.get("dotX1", 0), p.get("dotY1", 0)
            x2, y2 = p.get("dotX2", 0), p.get("dotY2", 0)
            prims.append({
                "t": "rect",
                "x": round(min(x1, x2), 2),
                "y": round(min(y1, y2), 2),
                "w": round(abs(x2 - x1), 2),
                "h": round(abs(y2 - y1), 2),
            })
        elif rtype == "CIRCLE":
            prims.append({
                "t": "circle",
                "cx": round(p.get("centerX", 0), 2),
                "cy": round(p.get("centerY", 0), 2),
                "r": round(abs(p.get("radius", 1)), 2),
            })
        elif rtype == "TEXT":
            value = str(p.get("value", "") or "")
            if value:
                texts.append(_text_entry(p, p.get("x", 0), p.get("y", 0), value,
                                         p.get("rotation", 0) or 0,
                                         p.get("fontSize") or 9.7, "start"))
        elif rtype == "PIN":
            pin_id = str(h.get("id", ""))
            attrs = pin_attrs.get(pin_id, {})
            name = str((attrs.get("Pin Name") or {}).get("value", "") or "")
            number = str((attrs.get("Pin Number") or {}).get("value", "") or "")
            pins.append({
                "id": pin_id,
                "x": p.get("x", 0) or 0,
                "y": p.get("y", 0) or 0,
                "length": p.get("length", 0) or 0,
                "rotation": p.get("rotation", 0) or 0,
                "name": name,
                "number": number or name,
                "display": p.get("display", True) is not False,
            })
            # Visible pin name / number texts are defined on the pin element.
            for key in ("Pin Name", "Pin Number"):
                a = attrs.get(key)
                if not a or a.get("valueVisible") is False:
                    continue
                if a.get("x") is None or a.get("y") is None:
                    continue
                val = str(a.get("value", "") or "")
                if not val:
                    continue
                texts.append(_text_entry(a, a.get("x", 0), a.get("y", 0), val,
                                         a.get("rotation", 0) or 0,
                                         a.get("fontSize") or 9.7, "start"))
        # OBJ (embedded images) and drawings we do not render are skipped.

    return {
        "name": str(meta.get("title") or ""),
        "prims": prims,
        "texts": texts,
        "pins": pins,
    }


def _device_from_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    meta = _doc_meta(doc)
    return {
        "name": str(meta.get("title") or ""),
        "attrs": meta.get("attributes") or {},
    }


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _xform(px: float, py: float, comp: dict) -> Tuple[float, float]:
    """Apply mirror-X then rotation then translation (EasyEDA instance pose).

    EasyEDA Pro stores schematic rotation as a counter-clockwise angle in the
    sheet's y-down coordinate system. Verified against rotated asymmetric
    symbols (crystal X2) landing on their wires and power symbols (GND /
    +3.3V / VCC) pointing away from the wire they connect to.
    """
    if comp.get("isMirror"):
        px = -px
    angle = math.radians(float(comp.get("rotation", 0) or 0))
    c, s = math.cos(angle), math.sin(angle)
    return comp["x"] + px * c + py * s, comp["y"] - px * s + py * c


def _point_on_segment(px: float, py: float, seg: Tuple[float, float, float, float]) -> bool:
    x1, y1, x2, y2 = seg
    minx, maxx = (x1, x2) if x1 <= x2 else (x2, x1)
    miny, maxy = (y1, y2) if y1 <= y2 else (y2, y1)
    if px < minx - _EPS or px > maxx + _EPS or py < miny - _EPS or py > maxy + _EPS:
        return False
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-9:
        return (px - x1) ** 2 + (py - y1) ** 2 <= _EPS * _EPS
    t = ((px - x1) * dx + (py - y1) * dy) / length_sq
    if t < -0.01 or t > 1.01:
        return False
    cx, cy = x1 + t * dx, y1 + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2 <= _EPS * _EPS


class _DSU:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def add(self, key: str) -> None:
        self.parent.setdefault(key, key)

    def find(self, key: str) -> str:
        root = key
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[key] != root:
            self.parent[key], key = root, self.parent[key]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


# ---------------------------------------------------------------------------
# Schematic page extraction
# ---------------------------------------------------------------------------

def _bake_component(comp: dict, sym: Dict[str, Any]) -> Tuple[List[dict], List[dict]]:
    """Transform a symbol's primitives/texts into absolute sheet coordinates."""
    prims: List[dict] = []
    for prim in sym["prims"]:
        t = prim["t"]
        if t == "poly":
            pts = [_xform(x, y, comp) for x, y in prim["pts"]]
            prims.append({
                "t": "poly",
                "pts": [[round(x, 2), round(y, 2)] for x, y in pts],
                "closed": prim["closed"],
                "fill": prim["fill"],
            })
        elif t == "rect":
            x1, y1 = _xform(prim["x"], prim["y"], comp)
            x2, y2 = _xform(prim["x"] + prim["w"], prim["y"] + prim["h"], comp)
            prims.append({
                "t": "rect",
                "x": round(min(x1, x2), 2),
                "y": round(min(y1, y2), 2),
                "w": round(abs(x2 - x1), 2),
                "h": round(abs(y2 - y1), 2),
            })
        elif t == "circle":
            cx, cy = _xform(prim["cx"], prim["cy"], comp)
            prims.append({"t": "circle", "cx": round(cx, 2), "cy": round(cy, 2), "r": prim["r"]})
    texts: List[dict] = []
    base_rot = float(comp.get("rotation", 0) or 0)
    for txt in sym["texts"]:
        tx, ty = _xform(txt["x"], txt["y"], comp)
        texts.append({
            "t": "text",
            "x": round(tx, 2),
            "y": round(ty, 2),
            "text": txt["text"],
            # SVG rotate() is clockwise-positive, sheet rotation is CCW.
            "rot": round((-(base_rot + txt["rot"])) % 360, 2),
            "size": txt["size"],
            "anchor": txt["anchor"],
        })
    return prims, texts


def _build_schematic_page(
    page: Dict[str, Any],
    symbols: Dict[str, Dict[str, Any]],
    devices: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Reconstruct components, wires and nets from one SCH_PAGE document."""
    records = page["records"]
    attr_by_parent = _collect_pin_attrs(records)

    # --- Instance records -------------------------------------------------
    comp_spans: Dict[str, dict] = {}
    raw_atts: List[dict] = []
    for h, p in records:
        rtype = h.get("type")
        if rtype == "COMPONENT":
            cid = str(h.get("id", ""))
            comp = dict(p)
            comp["id"] = cid
            comp_spans[cid] = comp
        elif rtype == "ATTR":
            raw_atts.append(p)

    resolved: List[dict] = []
    for cid, comp in comp_spans.items():
        attrs = {k: v for k, v in (comp.get("attrs") or {}).items()}
        for key, payload in attr_by_parent.get(cid, {}).items():
            attrs[key] = payload.get("value")
        sym_id = str(attrs.get("Symbol") or "")
        sym = symbols.get(sym_id)
        if sym is None:
            dev = devices.get(str(attrs.get("Device") or ""))
            if dev:
                sym = symbols.get(str(dev["attrs"].get("Symbol") or ""))
        if sym is None:
            continue
        power_net = str(attrs.get("Global Net Name") or "").strip()
        designator = str(attrs.get("Designator") or "").strip()
        if not designator and power_net:
            # Power flags have no designator; give them a private pseudo ref.
            designator = f"#PWR-{cid}"
        value = str(
            attrs.get("Name")
            or attrs.get("Manufacturer Part")
            or sym["name"]
            or ""
        ).strip()
        comp["symbol"] = sym
        comp["attrs"] = attrs
        comp["designator"] = designator
        comp["value"] = value
        comp["power_net"] = power_net
        comp["is_power"] = bool(power_net) or designator.startswith("#PWR-")
        resolved.append(comp)

    # --- Wires ------------------------------------------------------------
    wire_headers = {str(h.get("id", "")) for h, p in records if h.get("type") == "WIRE"}
    wire_segs: Dict[str, List[Tuple[float, float, float, float]]] = defaultdict(list)
    for h, p in records:
        if h.get("type") != "LINE":
            continue
        group = str(p.get("lineGroup") or "")
        if not group:
            continue
        try:
            seg = (float(p.get("startX", 0)), float(p.get("startY", 0)),
                   float(p.get("endX", 0)), float(p.get("endY", 0)))
        except (TypeError, ValueError):
            continue
        wire_segs[group].append(seg)
    if wire_headers:
        for wid in wire_headers:
            wire_segs.setdefault(wid, [])

    # Net labels attach to a wire via ATTR(parentId = wire id, key = NET).
    wire_net: Dict[str, str] = {}
    labels: List[dict] = []
    for p in raw_atts:
        if p.get("key") != "NET":
            continue
        value = str(p.get("value") or "").strip()
        if not value:
            continue
        wid = str(p.get("parentId") or "")
        if wid:
            wire_net.setdefault(wid, value)
        # Hidden net labels (valueVisible=false) are auto-generated names on
        # power wires (GND / +5V / VCC ...). They still name the net, but
        # drawing them would duplicate the power symbol's own visible label.
        if p.get("valueVisible") is False:
            continue
        x, y = p.get("x"), p.get("y")
        if x is not None and y is not None:
            labels.append({
                "text": value,
                "x": round(float(x), 2),
                "y": round(float(y), 2),
                "rot": round(float(p.get("rotation", 0) or 0), 2),
                "size": round(float(p.get("fontSize") or 9.7), 2),
            })

    # --- Connectivity -----------------------------------------------------
    dsu = _DSU()
    # Pins: absolute coordinates + identity
    pin_nodes: List[dict] = []
    for comp in resolved:
        comp["pins_abs"] = []
        for idx, pin in enumerate(comp["symbol"]["pins"]):
            px, py = _xform(pin["x"], pin["y"], comp)
            node = f"P:{comp['id']}:{idx}"
            dsu.add(node)
            record = {
                "node": node,
                "x": px,
                "y": py,
                "comp": comp,
                "pin": pin,
            }
            pin_nodes.append(record)
            comp["pins_abs"].append(record)

    for wid in wire_segs:
        dsu.add(f"W:{wid}")

    # Union wires touching each other (shared endpoint or T-junction).
    wire_items = [(wid, segs) for wid, segs in wire_segs.items() if segs]
    wire_boxes = []
    for wid, segs in wire_items:
        xs = [v for s in segs for v in (s[0], s[2])]
        ys = [v for s in segs for v in (s[1], s[3])]
        wire_boxes.append((wid, segs, min(xs), min(ys), max(xs), max(ys)))
    for i in range(len(wire_boxes)):
        wi, si, x1, y1, x2, y2 = wire_boxes[i]
        for j in range(i + 1, len(wire_boxes)):
            wj, sj, u1, v1, u2, v2 = wire_boxes[j]
            if x2 < u1 - _EPS or u2 < x1 - _EPS or y2 < v1 - _EPS or v2 < y1 - _EPS:
                continue
            touch = False
            for a in si:
                for b in sj:
                    if (_point_on_segment(a[0], a[1], b)
                            or _point_on_segment(a[2], a[3], b)
                            or _point_on_segment(b[0], b[1], a)
                            or _point_on_segment(b[2], b[3], a)):
                        touch = True
                        break
                if touch:
                    break
            if touch:
                dsu.union(f"W:{wi}", f"W:{wj}")

    # Union pins with wires they touch.
    for rec in pin_nodes:
        px, py, pnode = rec["x"], rec["y"], rec["node"]
        for wid, segs, x1, y1, x2, y2 in wire_boxes:
            if px < x1 - _EPS or px > x2 + _EPS or py < y1 - _EPS or py > y2 + _EPS:
                continue
            if any(_point_on_segment(px, py, s) for s in segs):
                dsu.union(pnode, f"W:{wid}")

    # Union pins touching each other directly (pin-to-pin without wire).
    for i in range(len(pin_nodes)):
        a = pin_nodes[i]
        for j in range(i + 1, len(pin_nodes)):
            b = pin_nodes[j]
            if abs(a["x"] - b["x"]) <= _EPS and abs(a["y"] - b["y"]) <= _EPS:
                dsu.union(a["node"], b["node"])

    # Virtual bridge symbols (two-pin net ties such as "Sort_Symbol", no
    # designator) connect whatever touches each of their pins.
    for comp in resolved:
        if comp["designator"] or comp["is_power"]:
            continue
        pins = comp.get("pins_abs", [])
        for rec in pins[1:]:
            dsu.union(pins[0]["node"], rec["node"])

    # Collect net names per group: wire labels (priority 0) and power flags (1).
    group_names: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    for wid, name in wire_net.items():
        if f"W:{wid}" in dsu.parent:
            group_names[dsu.find(f"W:{wid}")].append((0, name))
    for comp in resolved:
        if comp["is_power"] and comp["power_net"]:
            for rec in comp.get("pins_abs", []):
                group_names[dsu.find(rec["node"])].append((1, comp["power_net"]))

    group_net: Dict[str, str] = {}
    notes: List[str] = []
    auto_index = 0
    for root, names in group_names.items():
        distinct: List[str] = []
        # Net ties bridge a bare MCU pin label (e.g. PB12) to a functional
        # net label (e.g. FLASH_SPI_CS); prefer the functional name.
        ordered = sorted(
            names,
            key=lambda item: (
                item[0],
                1 if _MCU_PIN_NET_RE.match(item[1]) else 0,
                item[1],
            ),
        )
        for _, name in ordered:
            if name not in distinct:
                distinct.append(name)
        group_net[root] = distinct[0]
        if len(distinct) > 1:
            # A net tie bridged a bare MCU pin label to a functional label;
            # that is the normal pattern, only note real name collisions.
            aliases = distinct[1:]
            if any(not _MCU_PIN_NET_RE.match(a) for a in aliases):
                notes.append(f"net name conflict: {' / '.join(distinct)} (kept {distinct[0]})")

    # Name unnamed groups that actually connect pins.
    pin_root_counts: Dict[str, int] = defaultdict(int)
    for rec in pin_nodes:
        if not rec["comp"]["is_power"]:
            pin_root_counts[dsu.find(rec["node"])] += 1
    for root, count in pin_root_counts.items():
        if root not in group_net and count >= 2:
            auto_index += 1
            group_net[root] = f"N${auto_index}"

    # --- Synthetic .enet --------------------------------------------------
    components_payload: Dict[str, Any] = {}
    nets_nodes: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for comp in resolved:
        if not comp["designator"] or comp["is_power"]:
            continue
        pin_map: Dict[str, Any] = {}
        for idx, rec in enumerate(comp.get("pins_abs", [])):
            net = ""
            if f"P:{comp['id']}:{idx}" in dsu.parent:
                net = group_net.get(dsu.find(f"P:{comp['id']}:{idx}"), "")
            pin = rec["pin"]
            key = str(pin["number"] or pin["name"] or idx)
            pin_map[key] = {
                "name": pin["name"] or pin["number"],
                "number": pin["number"] or pin["name"],
                "net": net,
            }
            if net:
                nets_nodes[net].append((comp["designator"], pin["number"] or pin["name"]))
        attrs = comp["attrs"]
        components_payload[comp["id"]] = {
            "props": {
                "Designator": comp["designator"],
                "Value": comp["value"],
                "Name": comp["value"],
                "Manufacturer Part": str(attrs.get("Manufacturer Part") or comp["value"]),
                "FootprintName": str(attrs.get("Origin Footprint") or ""),
                "Unique ID": str(attrs.get("Unique ID") or ""),
            },
            "pinInfoMap": pin_map,
        }

    enet = {
        "version": "2.0.0",
        "components": components_payload,
        "nets": [
            {"name": name, "nodes": [{"ref": ref, "pin": pin} for ref, pin in nodes]}
            for name, nodes in sorted(nets_nodes.items())
        ],
    }

    # --- Preview scene ----------------------------------------------------
    scene_comps: List[dict] = []
    bounds = [math.inf, math.inf, -math.inf, -math.inf]

    def expand(x: float, y: float) -> None:
        bounds[0] = min(bounds[0], x)
        bounds[1] = min(bounds[1], y)
        bounds[2] = max(bounds[2], x)
        bounds[3] = max(bounds[3], y)

    for comp in resolved:
        prims, texts = _bake_component(comp, comp["symbol"])
        # Sheet-level visible attributes (Designator / Name / Manufacturer Part)
        for key, payload in attr_by_parent.get(comp["id"], {}).items():
            if key not in ("Designator", "Name", "Manufacturer Part"):
                continue
            if payload.get("valueVisible") is False:
                continue
            val = str(payload.get("value") or "").strip()
            if not val or payload.get("x") is None or payload.get("y") is None:
                continue
            texts.append(_text_entry(payload, payload.get("x", 0), payload.get("y", 0), val,
                                     payload.get("rotation", 0) or 0,
                                     payload.get("fontSize") or 9.7, "start"))
        # Pins are rendered as short strokes from the connection point to the
        # symbol body so open pins remain visible in the preview.
        for rec in comp.get("pins_abs", []):
            pin = rec["pin"]
            length = float(pin.get("length") or 0)
            if length <= 0:
                continue
            angle = math.radians(float(pin.get("rotation", 0) or 0))
            # Local pin direction: rotation 0 points +x, multiplied by pose.
            lx, ly = length * math.cos(angle), length * math.sin(angle)
            body_rot = math.radians(float(comp.get("rotation", 0) or 0))
            if comp.get("isMirror"):
                lx = -lx
            bx = rec["x"] + lx * math.cos(body_rot) - ly * math.sin(body_rot)
            by = rec["y"] + lx * math.sin(body_rot) + ly * math.cos(body_rot)
            prims.append({"t": "line", "x1": round(rec["x"], 2), "y1": round(rec["y"], 2),
                          "x2": round(bx, 2), "y2": round(by, 2)})
            expand(rec["x"], rec["y"])
            expand(bx, by)

        for prim in prims:
            t = prim["t"]
            if t == "rect":
                expand(prim["x"], prim["y"])
                expand(prim["x"] + prim["w"], prim["y"] + prim["h"])
            elif t == "poly":
                for x, y in prim["pts"]:
                    expand(x, y)
            elif t == "circle":
                expand(prim["cx"] - prim["r"], prim["cy"] - prim["r"])
                expand(prim["cx"] + prim["r"], prim["cy"] + prim["r"])
            elif t == "line":
                expand(prim["x1"], prim["y1"])
                expand(prim["x2"], prim["y2"])
        for txt in texts:
            expand(txt["x"], txt["y"])

        scene_comps.append({
            "ref": comp["designator"] if not comp["is_power"] else "",
            "value": comp["value"],
            "power": comp["power_net"],
            "prims": prims,
            "texts": texts,
        })

    scene_wires: List[dict] = []
    for wid, segs in wire_segs.items():
        if not segs:
            continue
        net = wire_net.get(wid, "")
        if not net and f"W:{wid}" in dsu.parent:
            net = group_net.get(dsu.find(f"W:{wid}"), "")
        expanded = [[round(s[0], 2), round(s[1], 2), round(s[2], 2), round(s[3], 2)] for s in segs]
        for s in expanded:
            expand(s[0], s[1])
            expand(s[2], s[3])
        scene_wires.append({"net": net, "segs": expanded})

    for lbl in labels:
        expand(lbl["x"], lbl["y"])

    if not math.isfinite(bounds[0]):
        bounds = [0.0, 0.0, 100.0, 100.0]

    named_nets = {n for n in nets_nodes if n}
    return {
        "enet": enet,
        "scene": {
            "bounds": {
                "minX": round(bounds[0], 2),
                "minY": round(bounds[1], 2),
                "maxX": round(bounds[2], 2),
                "maxY": round(bounds[3], 2),
            },
            "components": scene_comps,
            "wires": scene_wires,
            "labels": labels,
            "stats": {
                "components": sum(1 for c in scene_comps if c["ref"]),
                "wires": len(scene_wires),
                "nets": len(named_nets),
                "pins": len(pin_nodes),
            },
        },
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_epro2(raw: bytes) -> Dict[str, Any]:
    """Parse an ``.epro2`` archive.

    Returns a dict with:
      * ``enet_json`` — synthetic .enet netlist JSON string for hw2c
      * ``schematic`` — flattened schematic scene for the front-end preview
      * ``title``     — project title from project2.json
      * ``notes``     — non-fatal parsing notes (e.g. name conflicts)
    """
    if not raw:
        raise Epro2Error("Empty .epro2 file")
    if len(raw) > _MAX_ARCHIVE_BYTES:
        raise Epro2Error("Archive too large (limit 64 MB)")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise Epro2Error("Not a valid .epro2 archive (expected ZIP)") from exc

    with archive:
        names = archive.namelist()
        epru_names = [n for n in names if n.lower().endswith(".epru") and not n.endswith("/")]
        if not epru_names:
            raise Epro2Error("No .epru project data found in archive")
        epru_name = max(epru_names, key=lambda n: archive.getinfo(n).file_size)
        if archive.getinfo(epru_name).file_size > _MAX_EPRU_BYTES:
            raise Epro2Error("Project data too large (limit 64 MB)")

        title = ""
        if "project2.json" in names:
            try:
                meta = json.loads(archive.read("project2.json").decode("utf-8", "replace"))
                title = str(meta.get("title") or "")
            except (json.JSONDecodeError, KeyError):
                title = ""
        if not title:
            title = epru_name.rsplit("/", 1)[-1].rsplit(".", 1)[0]

        text = archive.read(epru_name).decode("utf-8", "replace")

    records = _split_records(text)
    if not records:
        raise Epro2Error("Project data contains no recognisable records")
    docs = _group_documents(records)

    symbols: Dict[str, Dict[str, Any]] = {}
    devices: Dict[str, Dict[str, Any]] = {}
    pages: List[Dict[str, Any]] = []
    for doc in docs:
        doc_type = doc["head"].get("docType")
        uuid = str(doc["head"].get("uuid") or "")
        if doc_type == "SYMBOL" and uuid:
            symbols[uuid] = _symbol_from_doc(doc)
        elif doc_type == "DEVICE" and uuid:
            devices[uuid] = _device_from_doc(doc)
        elif doc_type == "SCH_PAGE":
            pages.append(doc)

    if not pages:
        raise Epro2Error("No schematic page (SCH_PAGE) found in project")

    built = _build_schematic_page(pages[0], symbols, devices)
    notes = list(built["notes"])
    if len(pages) > 1:
        notes.append(f"project has {len(pages)} schematic pages; previewing the first")
    scene = built["scene"]
    scene["title"] = title
    if notes:
        scene["notes"] = notes

    return {
        "enet_json": json.dumps(built["enet"], ensure_ascii=False),
        "schematic": scene,
        "title": title,
        "notes": notes,
    }
