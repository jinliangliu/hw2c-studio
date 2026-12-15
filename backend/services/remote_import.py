"""Remote project import for HW2C Studio (Luigi external access).

When a user message contains a link, Luigi probes it. If the link points at a
target project file — a zip archive containing hw2c layer YAMLs, or a single
``hardware.yaml`` / ``task.yaml`` — Luigi asks the user to confirm, and only
after confirmation does the backend download it into a temporary directory,
read the six-layer YAML out of it, and hand the layers back to the frontend.
The temporary directory is always removed.

SSRF safety (the URL is user-controlled):

- only ``http`` / ``https``; no credentials in the URL; URL length bounded
- the hostname is resolved and **every** resolved address must be globally
  routable (loopback / private / link-local / CGNAT / multicast / reserved are
  rejected); the check runs again on every redirect hop
- redirects are followed manually (max 5), never automatically
- download size, zip entry count and uncompressed size are capped
- zip member names are validated (no absolute paths, no ``..``, no symlinks);
  only known layer YAML files are extracted into the temporary directory
- errors never include local filesystem paths or raw tracebacks

``HW2C_IMPORT_ALLOW_PRIVATE=1`` disables the private-address block for local
development only. Never enable it on a shared deployment.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import re
import shutil
import socket
import tempfile
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

import httpx
import yaml

LAYERS = ("hardware", "task", "components", "bind", "params", "pubsub")

URL_MAX_LEN = 2048
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2000
MAX_LAYER_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
CONNECT_TIMEOUT_S = 10.0
READ_TIMEOUT_S = 20.0
PROBE_BYTES = 8192

USER_AGENT = "hw2c-studio-import/1.0"

_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_ZIP_CONTENT_TYPES = ("application/zip", "application/x-zip-compressed")
_YAML_CONTENT_TYPES = ("application/x-yaml", "application/yaml", "text/yaml", "text/x-yaml")
_LAYER_FILE_RE = re.compile(r"^(hardware|task|components|bind|params|pubsub)\.ya?ml$", re.I)
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_URL_RE = re.compile(r"https?://[^\s<>\"'`）)\]】，。；、]+", re.I)
# Strip sentence punctuation that commonly trails a pasted link.
_URL_TRAILING = ".,;:!?)]}>"


class RemoteImportError(Exception):
    """A rejected or failed remote import, carrying a stable error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def extract_urls(text: str) -> list[str]:
    """Return the http(s) URLs mentioned in a message, in order, de-duplicated."""
    urls: list[str] = []
    for raw in _URL_RE.findall(text or ""):
        url = raw.rstrip(_URL_TRAILING)
        if url and url not in urls:
            urls.append(url)
    return urls


def _allow_private() -> bool:
    """Development-only escape hatch; off by default."""
    return os.environ.get("HW2C_IMPORT_ALLOW_PRIVATE") == "1"


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT:
        return False
    return ip.is_global and not ip.is_multicast


def _assert_public_host(host: str) -> None:
    """Reject hostnames that resolve to any non-public address."""
    host_l = host.lower().rstrip(".")
    if _allow_private():
        return
    if host_l == "localhost" or host_l.endswith(_BLOCKED_HOST_SUFFIXES):
        raise RemoteImportError("E_FORBIDDEN", "URL points to a local network host")

    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise RemoteImportError("E_NOT_FOUND", f"cannot resolve host {host}") from exc
    if not infos:
        raise RemoteImportError("E_NOT_FOUND", f"cannot resolve host {host}")

    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            raise RemoteImportError("E_FORBIDDEN", "URL host resolved to an invalid address") from None
        if not _is_public_ip(ip):
            raise RemoteImportError(
                "E_FORBIDDEN",
                "URL resolves to a non-public address; only public hosts are allowed",
            )


def validate_url(url: str) -> str:
    """Validate a user-supplied URL and return it normalised (stripped)."""
    url = (url or "").strip()
    if not url:
        raise RemoteImportError("E_BAD_INPUT", "URL is empty")
    if len(url) > URL_MAX_LEN:
        raise RemoteImportError("E_BAD_INPUT", "URL is too long")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise RemoteImportError("E_BAD_INPUT", "URL is malformed") from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise RemoteImportError("E_BAD_INPUT", "only http/https URLs are supported")
    if parsed.username or parsed.password:
        raise RemoteImportError("E_FORBIDDEN", "credentials in URLs are not allowed")
    host = parsed.hostname
    if not host:
        raise RemoteImportError("E_BAD_INPUT", "URL has no host")
    _assert_public_host(host)
    return url


# ---------------------------------------------------------------------------
# HTTP transport (manual redirects, every hop re-validated)
# ---------------------------------------------------------------------------

def _make_client(timeout: httpx.Timeout) -> httpx.Client:
    """Client factory — tests monkeypatch this to bypass environment proxies."""
    return httpx.Client(follow_redirects=False, timeout=timeout)


def _timeout() -> httpx.Timeout:
    return httpx.Timeout(READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S)


@contextlib.contextmanager
def _open_stream(url: str, headers: dict[str, str]) -> Iterator[tuple[httpx.Response, str]]:
    """Open a streaming GET, following redirects manually with re-validation."""
    current = validate_url(url)
    hops = 0
    while True:
        client = _make_client(_timeout())
        try:
            request = client.build_request("GET", current, headers=headers)
            response = client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            client.close()
            raise RemoteImportError("E_TIMEOUT", "remote host timed out") from exc
        except httpx.HTTPError as exc:
            client.close()
            raise RemoteImportError(
                "E_NETWORK", f"cannot reach remote host: {type(exc).__name__}"
            ) from exc

        if response.status_code in _REDIRECT_STATUSES:
            location = response.headers.get("location")
            response.close()
            client.close()
            if not location:
                raise RemoteImportError("E_HTTP", "redirect without a Location header")
            hops += 1
            if hops > MAX_REDIRECTS:
                raise RemoteImportError("E_HTTP", "too many redirects")
            current = validate_url(urllib.parse.urljoin(current, location))
            continue

        try:
            yield response, current
        finally:
            response.close()
            client.close()
        return


def _clean_content_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _clean_filename(name: str) -> str:
    name = urllib.parse.unquote(name or "")
    name = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", "_", name).strip(" .")
    return name[:120] or "download"


def _filename_from_url(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    return _clean_filename(path.rsplit("/", 1)[-1])


def _filename_from_disposition(value: str | None) -> str:
    if not value:
        return ""
    match = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", value, re.I)
    return _clean_filename(match.group(1)) if match else ""


def _total_size_from_headers(headers: httpx.Headers, status_code: int) -> int | None:
    # A 206 answers with Content-Range: bytes 0-8191/123456 → total after '/'.
    content_range = headers.get("content-range", "")
    if content_range and "/" in content_range:
        total = content_range.rsplit("/", 1)[-1].strip()
        if total.isdigit():
            return int(total)
    if status_code == 206:
        return None
    length = headers.get("content-length", "")
    return int(length) if length.isdigit() else None


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _classify_head(head: bytes, content_type: str, filename: str) -> str:
    """Classify a target from the first bytes / headers: zip | yaml | unknown."""
    if content_type in ("text/html", "application/xhtml+xml"):
        return "unknown"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    name = filename.lower()
    if content_type in _ZIP_CONTENT_TYPES and name.endswith(".zip"):
        return "zip"
    if name.endswith((".yaml", ".yml")) or content_type in _YAML_CONTENT_TYPES:
        text = head.decode("utf-8", errors="replace")
        if re.search(r"^\s*(mcu|app_tasks)\s*:", text, re.M):
            return "yaml"
    return "unknown"


# ---------------------------------------------------------------------------
# Probing (no download kept)
# ---------------------------------------------------------------------------

def probe_url(url: str) -> dict[str, Any]:
    """Check whether *url* points at an importable hw2c project file.

    Reads at most PROBE_BYTES so probing a huge archive is cheap; the full
    download happens in :func:`import_from_url` after user confirmation.
    """
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Range": f"bytes=0-{PROBE_BYTES - 1}",
    }
    with _open_stream(url, headers) as (response, final_url):
        if response.status_code >= 400:
            raise RemoteImportError("E_HTTP", f"remote answered HTTP {response.status_code}")
        if response.status_code not in (200, 206):
            raise RemoteImportError("E_HTTP", f"unexpected HTTP {response.status_code}")

        head = bytearray()
        try:
            for part in response.iter_bytes():
                head.extend(part)
                if len(head) >= PROBE_BYTES:
                    break
        except httpx.TimeoutException as exc:
            raise RemoteImportError("E_TIMEOUT", "remote host timed out while reading") from exc
        except httpx.HTTPError as exc:
            raise RemoteImportError(
                "E_NETWORK", f"connection failed while reading: {type(exc).__name__}"
            ) from exc

        content_type = _clean_content_type(response.headers.get("content-type"))
        filename = (
            _filename_from_disposition(response.headers.get("content-disposition"))
            or _filename_from_url(final_url)
        )
        size = _total_size_from_headers(response.headers, response.status_code)

    return {
        "ok": True,
        "url": final_url,
        "filename": filename,
        "content_type": content_type,
        "size": size,
        "kind": _classify_head(bytes(head), content_type, filename),
    }


# ---------------------------------------------------------------------------
# Import (download to temp dir → extract → read layers → cleanup)
# ---------------------------------------------------------------------------

def _check_zip_member_name(name: str) -> None:
    """Reject absolute, traversal, drive-letter and NUL-bearing member names."""
    if not name or "\x00" in name:
        raise RemoteImportError("E_FORBIDDEN", "archive contains an invalid member name")
    normalised = name.replace("\\", "/")
    if normalised.startswith("/") or re.match(r"^[A-Za-z]:", normalised):
        raise RemoteImportError("E_FORBIDDEN", "archive contains an absolute path")
    if any(part == ".." for part in PurePosixPath(normalised).parts):
        raise RemoteImportError("E_FORBIDDEN", "archive contains a path traversal entry")


def _validate_layer_yaml(layer: str, text: str) -> None:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RemoteImportError("E_BAD_INPUT", f"{layer}.yaml is not valid YAML") from exc
    if layer == "hardware":
        if not isinstance(doc, dict) or not isinstance(doc.get("mcu"), dict):
            raise RemoteImportError("E_NO_PROJECT", "hardware.yaml has no valid 'mcu' section")
    elif doc is not None and not isinstance(doc, dict):
        raise RemoteImportError("E_BAD_INPUT", f"{layer}.yaml must be a mapping")


def _project_name(layers: dict[str, str], filename: str) -> str:
    task_text = layers.get("task")
    if task_text:
        try:
            doc = yaml.safe_load(task_text) or {}
            if isinstance(doc, dict):
                project = doc.get("project") or {}
                if isinstance(project, dict) and project.get("name"):
                    return str(project["name"])[:80]
        except yaml.YAMLError:
            pass
    stem = Path(filename).stem
    return _clean_filename(stem)


def _import_zip(archive: Path, extract_dir: Path) -> tuple[dict[str, str], list[str]]:
    """Extract known layer YAMLs from a zip archive into ``extract_dir``."""
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise RemoteImportError("E_UNSUPPORTED", "file is not a valid zip archive") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise RemoteImportError(
                "E_TOO_LARGE", f"archive has more than {MAX_ARCHIVE_ENTRIES} entries"
            )

        declared_total = 0
        groups: dict[str, dict[str, zipfile.ZipInfo]] = {}
        for info in infos:
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            _check_zip_member_name(name)
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise RemoteImportError("E_FORBIDDEN", "archive contains a symlink entry")
            declared_total += max(info.file_size, 0)
            if declared_total > MAX_UNCOMPRESSED_BYTES:
                raise RemoteImportError("E_TOO_LARGE", "archive expands beyond the size limit")

            member = PurePosixPath(name)
            match = _LAYER_FILE_RE.match(member.name)
            if not match:
                continue
            layer = member.name.split(".", 1)[0].lower()
            prefix = "" if len(member.parts) == 1 else str(member.parent)
            groups.setdefault(prefix, {})[layer] = info

        candidates = {prefix: m for prefix, m in groups.items() if "hardware" in m}
        if not candidates:
            raise RemoteImportError(
                "E_NO_PROJECT", "archive contains no hardware.yaml (not a hw2c project)"
            )
        # Prefer the group with most layers, then the shallowest, then name order.
        prefix = sorted(
            candidates, key=lambda p: (-len(candidates[p]), p.count("/") if p else 0, len(p), p)
        )[0]
        chosen = candidates[prefix]

        extract_dir.mkdir(parents=True, exist_ok=True)
        layers: dict[str, str] = {}
        read_total = 0
        for layer in LAYERS:
            info = chosen.get(layer)
            if info is None:
                continue
            with zf.open(info) as src:
                # Read one byte past the cap so an oversized layer is detected.
                raw = src.read(MAX_LAYER_BYTES + 1)
            read_total += len(raw)
            if len(raw) > MAX_LAYER_BYTES or read_total > MAX_UNCOMPRESSED_BYTES:
                raise RemoteImportError("E_TOO_LARGE", f"{layer}.yaml exceeds the size limit")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise RemoteImportError("E_UNSUPPORTED", f"{layer}.yaml is not UTF-8 text") from exc
            _validate_layer_yaml(layer, text)
            target = extract_dir / f"{layer}.yaml"
            target.write_text(text, encoding="utf-8")
            layers[layer] = target.read_text(encoding="utf-8")

    notes: list[str] = []
    if prefix:
        notes.append(f"layers read from '{prefix}/' in the archive")
    missing = [layer for layer in LAYERS if layer not in layers]
    if missing:
        notes.append(
            "archive lacks " + ", ".join(f"{m}.yaml" for m in missing)
            + "; those workspace layers keep their current content"
        )
    return layers, notes


def _import_yaml(path: Path, filename: str) -> tuple[dict[str, str], list[str]]:
    """Read a single YAML file as one layer (hardware.yaml or task.yaml)."""
    raw = path.read_bytes()
    if len(raw) > MAX_LAYER_BYTES:
        raise RemoteImportError("E_TOO_LARGE", "YAML file exceeds the size limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RemoteImportError("E_UNSUPPORTED", "file is not UTF-8 text") from exc
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RemoteImportError("E_UNSUPPORTED", "link content is not valid YAML") from exc
    if not isinstance(doc, dict):
        raise RemoteImportError("E_NO_PROJECT", "link content is not a hw2c project YAML")

    if "mcu" in doc:
        layer = "hardware"
    elif "app_tasks" in doc:
        layer = "task"
    else:
        raise RemoteImportError(
            "E_NO_PROJECT",
            "YAML has neither a 'mcu' (hardware.yaml) nor 'app_tasks' (task.yaml) section",
        )
    _validate_layer_yaml(layer, text)
    notes = [f"single-file import: only the {layer} layer is replaced (from {filename})"]
    return {layer: text}, notes


def import_from_url(url: str) -> dict[str, Any]:
    """Download *url* into a temporary directory, extract layers, and clean up."""
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    tmp_root = Path(tempfile.mkdtemp(prefix="hw2c_import_"))
    try:
        with _open_stream(url, headers) as (response, final_url):
            if response.status_code >= 400:
                raise RemoteImportError("E_HTTP", f"remote answered HTTP {response.status_code}")
            if response.status_code not in (200, 206):
                raise RemoteImportError("E_HTTP", f"unexpected HTTP {response.status_code}")

            content_type = _clean_content_type(response.headers.get("content-type"))
            filename = (
                _filename_from_disposition(response.headers.get("content-disposition"))
                or _filename_from_url(final_url)
            )
            download_path = tmp_root / f"download-{_clean_filename(filename)}"
            size = 0
            try:
                with download_path.open("wb") as handle:
                    for part in response.iter_bytes():
                        size += len(part)
                        if size > MAX_DOWNLOAD_BYTES:
                            raise RemoteImportError(
                                "E_TOO_LARGE",
                                f"file exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit",
                            )
                        handle.write(part)
            except httpx.TimeoutException as exc:
                raise RemoteImportError("E_TIMEOUT", "remote host timed out while downloading") from exc
            except httpx.HTTPError as exc:
                raise RemoteImportError(
                    "E_NETWORK", f"connection failed while downloading: {type(exc).__name__}"
                ) from exc

        if size == 0:
            raise RemoteImportError("E_HTTP", "remote returned an empty response")

        if zipfile.is_zipfile(download_path):
            source_kind = "zip"
            layers, notes = _import_zip(download_path, tmp_root / "extracted")
        else:
            if content_type in ("text/html", "application/xhtml+xml"):
                raise RemoteImportError(
                    "E_NO_PROJECT",
                    "link returned an HTML page, not a project archive or YAML file",
                )
            source_kind = "yaml"
            layers, notes = _import_yaml(download_path, filename)

        return {
            "ok": True,
            "source_kind": source_kind,
            "url": final_url,
            "filename": filename,
            "size": size,
            "project_name": _project_name(layers, filename),
            "layers": layers,
            "notes": notes,
        }
    finally:
        # The temporary directory must not outlive the import, success or failure.
        shutil.rmtree(tmp_root, ignore_errors=True)
