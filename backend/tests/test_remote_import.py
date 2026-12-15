"""Tests for remote project import (services/remote_import.py + routes/importer.py).

Covers URL/SSRF validation, zip safety (zip-slip / symlink / missing hardware),
single-YAML import, temp-dir cleanup, and the HTTP probe/import/assistant flow
against a loopback server (private-address block is lifted via the dev env flag).
"""

from __future__ import annotations

import functools
import http.server
import io
import ipaddress
import sys
import threading
import zipfile
from pathlib import Path

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services import remote_import  # noqa: E402
from services.remote_import import RemoteImportError  # noqa: E402

HARDWARE_YAML = """mcu:
  part: STM32G0B1RET6
  core: Cortex-M0+
  core_clock_mhz: 64
  ram_kb: 144
  flash_kb: 512
pins:
- id: PA5
  function: LED
  label: LED_D1
peripherals: []
"""

TASK_YAML = """project:
  name: demo_project
  version: "1.0"
app_tasks:
- name: led_task
  priority: 2
  stack_size: 512
"""


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# URL validation / extraction (no network)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url,code", [
    ("", "E_BAD_INPUT"),
    ("ftp://example.com/a.zip", "E_BAD_INPUT"),
    ("file:///etc/passwd", "E_BAD_INPUT"),
    ("javascript:alert(1)", "E_BAD_INPUT"),
    ("https://user:secret@example.com/a.zip", "E_FORBIDDEN"),
    ("http://localhost:8000/a.zip", "E_FORBIDDEN"),
    ("http://127.0.0.1/a.zip", "E_FORBIDDEN"),
    ("http://10.1.2.3/a.zip", "E_FORBIDDEN"),
    ("http://192.168.0.10/a.zip", "E_FORBIDDEN"),
    ("http://169.254.169.254/latest/meta-data/", "E_FORBIDDEN"),
    ("http://100.64.0.1/a.zip", "E_FORBIDDEN"),
    ("http://[::1]/a.zip", "E_FORBIDDEN"),
])
def test_validate_url_rejects(monkeypatch, url: str, code: str) -> None:
    monkeypatch.delenv("HW2C_IMPORT_ALLOW_PRIVATE", raising=False)
    with pytest.raises(RemoteImportError) as exc:
        remote_import.validate_url(url)
    assert exc.value.code == code


def test_validate_url_rejects_too_long(monkeypatch) -> None:
    monkeypatch.delenv("HW2C_IMPORT_ALLOW_PRIVATE", raising=False)
    with pytest.raises(RemoteImportError) as exc:
        remote_import.validate_url("https://8.8.8.8/" + "a" * 2100)
    assert exc.value.code == "E_BAD_INPUT"


def test_validate_url_accepts_public_ip(monkeypatch) -> None:
    monkeypatch.delenv("HW2C_IMPORT_ALLOW_PRIVATE", raising=False)
    assert remote_import.validate_url("  https://8.8.8.8/demo.zip ") == "https://8.8.8.8/demo.zip"


def test_is_public_ip() -> None:
    public = [ipaddress.ip_address("8.8.8.8"), ipaddress.ip_address("2001:4860:4860::8888")]
    private = [
        ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("10.0.0.1"),
        ipaddress.ip_address("192.168.1.1"), ipaddress.ip_address("169.254.1.1"),
        ipaddress.ip_address("100.64.0.1"), ipaddress.ip_address("::1"),
        ipaddress.ip_address("::ffff:127.0.0.1"), ipaddress.ip_address("fe80::1"),
    ]
    for ip in public:
        assert remote_import._is_public_ip(ip), ip
    for ip in private:
        assert not remote_import._is_public_ip(ip), ip


def test_extract_urls() -> None:
    text = "帮我导入这个工程 https://example.com/demo.zip。另外 (http://example.com/a.yaml) 也看看"
    assert remote_import.extract_urls(text) == [
        "https://example.com/demo.zip",
        "http://example.com/a.yaml",
    ]
    assert remote_import.extract_urls("no link here") == []
    assert remote_import.extract_urls("same https://a.com/x.zip and https://a.com/x.zip") == ["https://a.com/x.zip"]


# ---------------------------------------------------------------------------
# Zip extraction safety
# ---------------------------------------------------------------------------

def test_import_zip_reads_layers(tmp_path: Path) -> None:
    archive = tmp_path / "demo.zip"
    archive.write_bytes(make_zip({
        "hardware.yaml": HARDWARE_YAML.encode(),
        "task.yaml": TASK_YAML.encode(),
        "README.md": b"ignored\n",
    }))
    extract_dir = tmp_path / "extracted"
    layers, notes = remote_import._import_zip(archive, extract_dir)
    assert set(layers) == {"hardware", "task"}
    assert "demo_project" == remote_import._project_name(layers, "demo.zip")
    assert (extract_dir / "hardware.yaml").is_file()
    assert any("lacks" in n for n in notes)  # missing components/bind/params/pubsub


def test_import_zip_nested_prefix(tmp_path: Path) -> None:
    archive = tmp_path / "proj.zip"
    archive.write_bytes(make_zip({
        "proj/hardware.yaml": HARDWARE_YAML.encode(),
        "proj/task.yaml": TASK_YAML.encode(),
        "other/notes.txt": b"x",
    }))
    layers, notes = remote_import._import_zip(archive, tmp_path / "out")
    assert set(layers) == {"hardware", "task"}
    assert any("proj/" in n for n in notes)


@pytest.mark.parametrize("evil_name", [
    "../evil.yaml",
    "a/../../evil.yaml",
    "/etc/evil.yaml",
    "C:/evil.yaml",
])
def test_import_zip_rejects_path_traversal(tmp_path: Path, evil_name: str) -> None:
    archive = tmp_path / "evil.zip"
    archive.write_bytes(make_zip({
        "hardware.yaml": HARDWARE_YAML.encode(),
        evil_name: b"x",
    }))
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_zip(archive, tmp_path / "out")
    assert exc.value.code == "E_FORBIDDEN"


def test_import_zip_rejects_symlink_entry(tmp_path: Path) -> None:
    archive = tmp_path / "link.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("hardware.yaml", HARDWARE_YAML)
        info = zipfile.ZipInfo("evil_link")
        info.external_attr = (0o120777 << 16)  # symlink mode
        zf.writestr(info, "hardware.yaml")
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_zip(archive, tmp_path / "out")
    assert exc.value.code == "E_FORBIDDEN"


def test_import_zip_missing_hardware(tmp_path: Path) -> None:
    archive = tmp_path / "notproject.zip"
    archive.write_bytes(make_zip({"readme.txt": b"hello"}))
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_zip(archive, tmp_path / "out")
    assert exc.value.code == "E_NO_PROJECT"


def test_import_zip_invalid_hardware_schema(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    archive.write_bytes(make_zip({"hardware.yaml": b"pins: []\n"}))
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_zip(archive, tmp_path / "out")
    assert exc.value.code == "E_NO_PROJECT"


def test_import_zip_bad_yaml_syntax(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    archive.write_bytes(make_zip({
        "hardware.yaml": HARDWARE_YAML.encode(),
        "task.yaml": b"app_tasks: [1,\n",
    }))
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_zip(archive, tmp_path / "out")
    assert exc.value.code == "E_BAD_INPUT"


# ---------------------------------------------------------------------------
# Single YAML import
# ---------------------------------------------------------------------------

def test_import_single_yaml(tmp_path: Path) -> None:
    hw = tmp_path / "hw.yaml"
    hw.write_text(HARDWARE_YAML, encoding="utf-8")
    layers, notes = remote_import._import_yaml(hw, "hw.yaml")
    assert set(layers) == {"hardware"} and "hardware" in notes[0]

    task = tmp_path / "task.yaml"
    task.write_text(TASK_YAML, encoding="utf-8")
    layers, _ = remote_import._import_yaml(task, "task.yaml")
    assert set(layers) == {"task"}


def test_import_single_yaml_rejects_non_project(tmp_path: Path) -> None:
    f = tmp_path / "other.yaml"
    f.write_text("foo: bar\n", encoding="utf-8")
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_yaml(f, "other.yaml")
    assert exc.value.code == "E_NO_PROJECT"

    bad = tmp_path / "bad.yaml"
    bad.write_text("mcu: [1,\n", encoding="utf-8")
    with pytest.raises(RemoteImportError) as exc:
        remote_import._import_yaml(bad, "bad.yaml")
    assert exc.value.code == "E_UNSUPPORTED"


# ---------------------------------------------------------------------------
# Loopback HTTP server: probe / import end to end
# ---------------------------------------------------------------------------

class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # silence test output
        pass


@pytest.fixture()
def local_server(tmp_path: Path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "demo.zip").write_bytes(make_zip({
        "hardware.yaml": HARDWARE_YAML.encode(),
        "task.yaml": TASK_YAML.encode(),
    }))
    (site / "hardware.yaml").write_text(HARDWARE_YAML, encoding="utf-8")
    (site / "index.html").write_text("<html><body>not a project</body></html>", encoding="utf-8")

    handler = functools.partial(_QuietHandler, directory=str(site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def allow_local(monkeypatch):
    """Lift the private-address block and bypass env proxies for loopback tests."""
    monkeypatch.setenv("HW2C_IMPORT_ALLOW_PRIVATE", "1")
    real_client_factory = httpx.Client

    def _factory(timeout: httpx.Timeout) -> httpx.Client:
        return real_client_factory(follow_redirects=False, timeout=timeout, trust_env=False)

    monkeypatch.setattr(remote_import, "_make_client", _factory)


def test_probe_and_import_zip_over_http(local_server: str, allow_local, monkeypatch) -> None:
    created: list[Path] = []
    real_mkdtemp = remote_import.tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(remote_import.tempfile, "mkdtemp", recording_mkdtemp)

    probe = remote_import.probe_url(f"{local_server}/demo.zip")
    assert probe["kind"] == "zip"
    assert probe["filename"] == "demo.zip"

    result = remote_import.import_from_url(f"{local_server}/demo.zip")
    assert result["ok"] is True and result["source_kind"] == "zip"
    assert set(result["layers"]) == {"hardware", "task"}
    assert result["project_name"] == "demo_project"
    # Temp directory must be gone after import.
    assert created and all(not p.exists() for p in created)


def test_probe_single_yaml_over_http(local_server: str, allow_local) -> None:
    probe = remote_import.probe_url(f"{local_server}/hardware.yaml")
    assert probe["kind"] == "yaml"
    result = remote_import.import_from_url(f"{local_server}/hardware.yaml")
    assert set(result["layers"]) == {"hardware"}


def test_probe_html_is_unknown(local_server: str, allow_local) -> None:
    probe = remote_import.probe_url(f"{local_server}/index.html")
    assert probe["kind"] == "unknown"
    with pytest.raises(RemoteImportError) as exc:
        remote_import.import_from_url(f"{local_server}/index.html")
    assert exc.value.code == "E_NO_PROJECT"


def test_private_blocked_by_default(local_server: str, monkeypatch) -> None:
    monkeypatch.delenv("HW2C_IMPORT_ALLOW_PRIVATE", raising=False)
    with pytest.raises(RemoteImportError) as exc:
        remote_import.probe_url(f"{local_server}/demo.zip")
    assert exc.value.code == "E_FORBIDDEN"


# ---------------------------------------------------------------------------
# Routes + Luigi chat wiring
# ---------------------------------------------------------------------------

def test_import_route_requires_confirm() -> None:
    from fastapi.testclient import TestClient
    from app import app

    with TestClient(app) as client:
        r = client.post("/api/import/url", json={"url": "https://8.8.8.8/demo.zip"})
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "E_CONFIRM_REQUIRED"
        r = client.post("/api/import/probe", json={"url": "ftp://x/y"})
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "E_BAD_INPUT"


def test_import_routes_and_chat_flow(local_server: str, allow_local) -> None:
    from fastapi.testclient import TestClient
    from app import app

    url = f"{local_server}/demo.zip"
    with TestClient(app) as client:
        r = client.post("/api/import/probe", json={"url": url})
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "zip"

        r = client.post("/api/import/url", json={"url": url, "confirm": True})
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body["layers"]) == {"hardware", "task"}

        # Luigi recognizes the link, probes it, and asks for confirmation.
        r = client.post("/api/assistant/chat", json={"message": f"帮我导入这个工程 {url}"})
        assert r.status_code == 200, r.text
        proposal = r.json()["proposal"]
        assert proposal is not None and proposal["action"] == "import_url"
        assert proposal["params"]["url"] == url
        assert "demo.zip" in r.json()["reply"]

        # An HTML page is reachable but is not a project file → no proposal.
        r = client.post("/api/assistant/chat", json={"message": f"看看 {local_server}/index.html"})
        assert r.status_code == 200
        assert r.json()["proposal"] is None
        assert "没有发现" in r.json()["reply"]


def test_proposal_from_tool_mapping() -> None:
    from routes.assistant import _proposal_from_tool

    p = _proposal_from_tool("generate_firmware", {})
    assert p is not None and p["action"] == "generate_firmware" and p["label"]

    p = _proposal_from_tool("import_from_url", {"url": "https://8.8.8.8/demo.zip"})
    assert p is not None and p["action"] == "import_url"
    assert p["params"]["url"] == "https://8.8.8.8/demo.zip"

    assert _proposal_from_tool("import_from_url", {"url": "ftp://x/y.zip"}) is None
    assert _proposal_from_tool("unknown_tool", {}) is None


def test_llm_tool_call_produces_proposal(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from app import app
    from routes import assistant as assistant_routes

    async def fake_call_llm(messages, config, stream=False, tools=None):
        return {
            "tool_calls": [{
                "function": {
                    "name": "import_from_url",
                    "arguments": '{"url": "https://8.8.8.8/demo.zip"}',
                }
            }],
            "content": "",
        }

    monkeypatch.setattr(assistant_routes, "call_llm", fake_call_llm)

    with TestClient(app) as client:
        r = client.post("/api/assistant/chat", json={
            "message": "帮我从网上导入一个固件工程",
            "llm_config": {"provider": "openai", "model": "gpt-4o-mini", "api_key": "test-key"},
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["mode"] == "llm"
        assert body["proposal"]["action"] == "import_url"
        assert body["proposal"]["params"]["url"] == "https://8.8.8.8/demo.zip"
