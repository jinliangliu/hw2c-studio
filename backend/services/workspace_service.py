"""Workspace + Git versioning service for HW2C Studio.

A *workspace* is a user-configurable local directory.  Generated firmware
projects are saved under ``<workspace path>/projects/<project name>/`` together
with the six source YAML layers (``hw2c_layers/``), and every save is committed
to a per-project Git repository so each generation can be listed and restored.

State (workspace list + active selection) lives in a small JSON store next to
the backend runtime files; generated source itself lives in the workspace
directories and is never deleted when a workspace is removed from the list.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_LOCK = threading.RLock()
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

LAYERS = ("hardware", "task", "components", "bind", "params", "pubsub")
_GIT_IDENTITY = (
    "-c", "user.name=HW2C Studio",
    "-c", "user.email=hw2c@local",
    "-c", "core.quotepath=false",
)
_PYTHON_ENV_STRIP = (
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
    "PYTHONEXECUTABLE", "PYTHONNOUSERSITE",
)


class WorkspaceError(Exception):
    """Workspace/Git failure with a stable error code and HTTP status."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = str(message)[:600]
        self.status = status


# ---------------------------------------------------------------------------
# Paths / config store
# ---------------------------------------------------------------------------

def store_path() -> Path:
    override = os.environ.get("HW2C_WORKSPACE_STORE")
    return Path(override).resolve() if override else _BACKEND_DIR / ".run" / "workspaces.json"


def default_root() -> Path:
    override = os.environ.get("HW2C_WORKSPACES_DIR")
    return Path(override).resolve() if override else _BACKEND_DIR / ".workspaces"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _default_config() -> Dict[str, Any]:
    ws_id = "default"
    return {
        "active_id": ws_id,
        "workspaces": [{
            "id": ws_id,
            "name": "默认工作区",
            "path": str(default_root() / ws_id),
            "description": "生成的固件工程与 Git 版本记录保存目录",
            "auto_commit": True,
            "commit_template": "生成固件 · {time}",
            "created_at": _now_iso(),
        }],
    }


def _load() -> Dict[str, Any]:
    path = store_path()
    if not path.exists():
        cfg = _default_config()
        _save(cfg)
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        workspaces = [w for w in (raw.get("workspaces") or []) if isinstance(w, dict) and w.get("id") and w.get("path")]
        if not workspaces:
            raise ValueError("no workspaces")
        active = str(raw.get("active_id") or "")
        if not any(w["id"] == active for w in workspaces):
            active = workspaces[0]["id"]
        return {"active_id": active, "workspaces": workspaces}
    except Exception:  # noqa: BLE001 - corrupt store falls back to default
        cfg = _default_config()
        _save(cfg)
        return cfg


def _save(cfg: Dict[str, Any]) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _git_available() -> bool:
    return shutil.which("git") is not None


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _clean_name(name: Any, what: str = "工作区名称") -> str:
    text = str(name or "").strip()
    if not text or len(text) > 60:
        raise WorkspaceError("E_INVALID_NAME", f"{what}不能为空且不超过 60 个字符")
    return text


def _resolve_path(raw: Any, fallback: Path) -> Path:
    text = str(raw or "").strip()
    if not text:
        target = fallback
    else:
        p = Path(os.path.expanduser(text))
        target = p if p.is_absolute() else (_BACKEND_DIR / p)
    try:
        target = target.resolve()
    except OSError as exc:
        raise WorkspaceError("E_INVALID_PATH", f"工作区路径无效：{exc}")
    if target.exists() and not target.is_dir():
        raise WorkspaceError("E_INVALID_PATH", "工作区路径指向的是文件，请填写目录")
    return target


def _check_project_name(name: Any) -> str:
    text = str(name or "").strip()
    if not _NAME_RE.match(text) or text in (".", ".."):
        raise WorkspaceError(
            "E_INVALID_PROJECT",
            "项目名只能包含字母、数字、下划线和 . -，以字母或数字开头，最长 64 个字符",
        )
    return text


def _get_ws(cfg: Dict[str, Any], ws_id: str) -> Dict[str, Any]:
    ws = next((w for w in cfg["workspaces"] if w["id"] == ws_id), None)
    if ws is None:
        raise WorkspaceError("E_NOT_FOUND", "工作区不存在", 404)
    return ws


def _public(ws: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": ws["id"],
        "name": ws.get("name") or ws["id"],
        "path": ws["path"],
        "description": ws.get("description") or "",
        "auto_commit": bool(ws.get("auto_commit", True)),
        "commit_template": ws.get("commit_template") or "生成固件 · {time}",
        "created_at": ws.get("created_at") or "",
    }


def _snapshot(cfg: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "active_id": cfg["active_id"],
        "workspaces": [_public(w) for w in cfg["workspaces"]],
        "git_available": _git_available(),
    }
    if extra:
        out.update(extra)
    return out


# ---------------------------------------------------------------------------
# Workspace CRUD
# ---------------------------------------------------------------------------

def workspace_exists(ws_id: str) -> bool:
    return any(w.get("id") == ws_id for w in _load()["workspaces"])


def list_workspaces() -> Dict[str, Any]:
    with _LOCK:
        return _snapshot(_load())


def create_workspace(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        cfg = _load()
        name = _clean_name(payload.get("name"))
        ws_id = uuid.uuid4().hex[:8]
        while any(w["id"] == ws_id for w in cfg["workspaces"]):
            ws_id = uuid.uuid4().hex[:8]
        path = _resolve_path(payload.get("path"), default_root() / ws_id)
        if any(Path(w["path"]).resolve() == path for w in cfg["workspaces"]):
            raise WorkspaceError("E_DUPLICATE_PATH", "已有工作区使用同一路径")
        ws = {
            "id": ws_id,
            "name": name,
            "path": str(path),
            "description": str(payload.get("description") or "")[:200],
            "auto_commit": bool(payload.get("auto_commit", True)),
            "commit_template": str(payload.get("commit_template") or "生成固件 · {time}")[:120],
            "created_at": _now_iso(),
        }
        cfg["workspaces"].append(ws)
        if payload.get("active"):
            cfg["active_id"] = ws_id
        _save(cfg)
        return _snapshot(cfg, {"workspace": _public(ws)})


def update_workspace(ws_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        cfg = _load()
        ws = _get_ws(cfg, ws_id)
        if payload.get("name") is not None:
            ws["name"] = _clean_name(payload.get("name"))
        if payload.get("path") is not None:
            path = _resolve_path(payload.get("path"), default_root() / ws_id)
            if any(w["id"] != ws_id and Path(w["path"]).resolve() == path for w in cfg["workspaces"]):
                raise WorkspaceError("E_DUPLICATE_PATH", "已有工作区使用同一路径")
            ws["path"] = str(path)
        if payload.get("description") is not None:
            ws["description"] = str(payload.get("description") or "")[:200]
        if payload.get("auto_commit") is not None:
            ws["auto_commit"] = bool(payload.get("auto_commit"))
        if payload.get("commit_template") is not None:
            ws["commit_template"] = str(payload.get("commit_template") or "").strip()[:120] or "生成固件 · {time}"
        if payload.get("active"):
            cfg["active_id"] = ws_id
        _save(cfg)
        return _snapshot(cfg, {"workspace": _public(ws)})


def delete_workspace(ws_id: str) -> Dict[str, Any]:
    with _LOCK:
        cfg = _load()
        idx = next((i for i, w in enumerate(cfg["workspaces"]) if w["id"] == ws_id), None)
        if idx is None:
            raise WorkspaceError("E_NOT_FOUND", "工作区不存在", 404)
        if len(cfg["workspaces"]) <= 1:
            raise WorkspaceError("E_LAST_WORKSPACE", "至少保留一个工作区")
        cfg["workspaces"].pop(idx)
        if cfg["active_id"] == ws_id:
            cfg["active_id"] = cfg["workspaces"][0]["id"]
        _save(cfg)
        return _snapshot(cfg)


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def _child_env() -> Dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() not in _PYTHON_ENV_STRIP}


def _git(repo: Path, args: List[str], *, check: bool = True, timeout: int = 60) -> subprocess.CompletedProcess:
    if not _git_available():
        raise WorkspaceError("E_GIT_MISSING", "未找到 git 可执行文件，无法管理生成代码版本", 500)
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        raise WorkspaceError("E_GIT", f"git {args[0]} 超时", 500)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[-300:]
        raise WorkspaceError("E_GIT", f"git {args[0]} 失败：{detail}", 500)
    return proc


def _parse_commit_line(line: str) -> Optional[Dict[str, str]]:
    parts = line.split("\t")
    if len(parts) < 5:
        return None
    return {
        "commit": parts[0],
        "short": parts[1],
        "at": parts[2],
        "author": parts[3],
        "message": "\t".join(parts[4:]),
    }


def _head_commit(repo: Path) -> Optional[Dict[str, str]]:
    proc = _git(repo, ["log", "-1", "--pretty=format:%H%x09%h%x09%aI%x09%an%x09%s"], check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return _parse_commit_line(proc.stdout.strip())


def _count_versions(repo: Path) -> int:
    proc = _git(repo, ["rev-list", "--count", "HEAD"], check=False)
    if proc.returncode != 0:
        return 0
    try:
        return int(proc.stdout.strip() or "0")
    except ValueError:
        return 0


def _render_commit_message(template: str, project: str) -> str:
    text = (template or "生成固件 · {time}").strip() or "生成固件 · {time}"
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return text.replace("{time}", now).replace("{project}", project)[:200]


# ---------------------------------------------------------------------------
# Generation + versioning
# ---------------------------------------------------------------------------

def _run_hw2c_gen(layers: Dict[str, str], output_dir: Path) -> int:
    """Run hw2c gen in a temp dir; returns number of generated files."""
    from paths import get_hw2c_root

    hw2c_root = get_hw2c_root()
    work = Path(tempfile.mkdtemp(prefix="hw2c_ws_src_"))
    try:
        hw_path = work / "hardware.yaml"
        hw_path.write_text(layers["hardware"], encoding="utf-8")
        cmd = [
            sys.executable, "-m", "parser.cli", "gen",
            "-i", str(hw_path),
            "-o", str(output_dir),
            "--force",
        ]
        for key in ("task", "components", "bind", "params", "pubsub"):
            text = layers.get(key) or ""
            if text.strip():
                path = work / f"{key}.yaml"
                path.write_text(text, encoding="utf-8")
                cmd.extend([f"--{key}", str(path)])
        try:
            result = subprocess.run(
                cmd,
                cwd=str(hw2c_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                env=_child_env(),
            )
        except subprocess.TimeoutExpired:
            raise WorkspaceError("E_GENERATE_TIMEOUT", "hw2c 生成超时（>120s）", 500)
        if result.returncode != 0:
            tail = ((result.stderr or "") + (result.stdout or "")).strip()[-500:]
            raise WorkspaceError("E_GENERATE_FAILED", f"hw2c 生成失败：\n{tail}", 500)
        return sum(1 for p in output_dir.rglob("*") if p.is_file())
    finally:
        shutil.rmtree(work, ignore_errors=True)


def generate_project(
    ws_id: str,
    layers_in: Dict[str, str],
    project_name: str = "firmware",
    message: str = "",
) -> Dict[str, Any]:
    """Generate firmware into a workspace project and commit it to Git."""
    layers = {key: str(layers_in.get(key) or "") for key in LAYERS}
    if not layers["hardware"].strip():
        raise WorkspaceError("E_NO_HARDWARE", "hardware 层为空，请先导入网表")
    if not _git_available():
        raise WorkspaceError("E_GIT_MISSING", "未找到 git 可执行文件，无法创建版本记录", 500)
    project = _check_project_name(project_name or "firmware")

    with _LOCK:
        cfg = _load()
        ws = _get_ws(cfg, ws_id)
        ws_root = Path(ws["path"])
        target = ws_root / "projects" / project
        out_root = Path(tempfile.mkdtemp(prefix="hw2c_ws_out_"))
        try:
            files = _run_hw2c_gen(layers, out_root / project)

            ws_root.mkdir(parents=True, exist_ok=True)
            target.mkdir(parents=True, exist_ok=True)
            # Replace generated content while keeping .git (working tree sync).
            for child in list(target.iterdir()):
                if child.name == ".git":
                    continue
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink(missing_ok=True)
            src = out_root / project
            for item in src.iterdir():
                dest = target / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
            # Keep the exact six source layers for reproducibility.
            layers_dir = target / "hw2c_layers"
            layers_dir.mkdir(exist_ok=True)
            for key in LAYERS:
                if layers[key].strip():
                    (layers_dir / f"{key}.yaml").write_text(layers[key], encoding="utf-8")
        finally:
            shutil.rmtree(out_root, ignore_errors=True)

        if not (target / ".git").exists():
            _git(target, ["init", "-q"])
            _git(target, ["symbolic-ref", "HEAD", "refs/heads/main"], check=False)
        _git(target, ["add", "-A"])
        status = _git(target, ["status", "--porcelain"])
        changed = bool(status.stdout.strip())
        if changed:
            commit_msg = (message or "").strip() or _render_commit_message(
                ws.get("commit_template") or "", project,
            )
            _git(target, [*_GIT_IDENTITY, "commit", "-q", "-m", commit_msg])
        return {
            "workspace_id": ws_id,
            "project": project,
            "changed": changed,
            "files": files,
            "commit": _head_commit(target),
            "versions": _count_versions(target),
            "project_dir": str(target),
        }


def list_projects(ws_id: str) -> Dict[str, Any]:
    with _LOCK:
        cfg = _load()
        ws = _get_ws(cfg, ws_id)
        projects_dir = Path(ws["path"]) / "projects"
        projects: List[Dict[str, Any]] = []
        if projects_dir.is_dir():
            for child in sorted(projects_dir.iterdir()):
                if not child.is_dir() or not (child / ".git").exists():
                    continue
                projects.append({
                    "name": child.name,
                    "versions": _count_versions(child),
                    "last_commit": _head_commit(child),
                })
        projects.sort(
            key=lambda p: (p.get("last_commit") or {}).get("at") or "",
            reverse=True,
        )
        return {"workspace": _public(ws), "projects": projects, "git_available": _git_available()}


def list_versions(ws_id: str, project: str) -> Dict[str, Any]:
    project = _check_project_name(project)
    with _LOCK:
        cfg = _load()
        ws = _get_ws(cfg, ws_id)
        repo = Path(ws["path"]) / "projects" / project
        if not (repo / ".git").exists():
            raise WorkspaceError("E_NOT_FOUND", "项目不存在或尚未生成版本", 404)
        proc = _git(repo, ["log", "-40", "--pretty=format:%H%x09%h%x09%aI%x09%an%x09%s"], check=False)
        versions: List[Dict[str, str]] = []
        if proc.returncode == 0 and proc.stdout.strip():
            for line in proc.stdout.splitlines():
                item = _parse_commit_line(line)
                if item:
                    versions.append(item)
        return {"workspace": _public(ws), "project": project, "versions": versions}


def restore_version(ws_id: str, project: str, commit: str) -> Dict[str, Any]:
    project = _check_project_name(project)
    commit = str(commit or "").strip()
    if not _COMMIT_RE.match(commit):
        raise WorkspaceError("E_INVALID_COMMIT", "提交标识无效")
    with _LOCK:
        cfg = _load()
        ws = _get_ws(cfg, ws_id)
        repo = Path(ws["path"]) / "projects" / project
        if not (repo / ".git").exists():
            raise WorkspaceError("E_NOT_FOUND", "项目不存在", 404)
        check = _git(repo, ["cat-file", "-e", f"{commit}^{{commit}}"], check=False)
        if check.returncode != 0:
            raise WorkspaceError("E_NOT_FOUND", f"版本 {commit[:8]} 不存在", 404)
        short = _git(repo, ["rev-parse", "--short", commit]).stdout.strip()
        subject = _git(repo, ["log", "-1", "--pretty=format:%s", commit]).stdout.strip()
        _git(repo, ["read-tree", "--reset", "-u", commit])
        _git(repo, ["add", "-A"])
        status = _git(repo, ["status", "--porcelain"])
        changed = bool(status.stdout.strip())
        if changed:
            msg = f"恢复到版本 {short}：{subject}"[:180]
            _git(repo, [*_GIT_IDENTITY, "commit", "-q", "-m", msg])
        return {
            "project": project,
            "restored": short,
            "changed": changed,
            "commit": _head_commit(repo),
            "versions": _count_versions(repo),
        }
