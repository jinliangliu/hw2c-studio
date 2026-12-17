#!/usr/bin/env bash
# HW2C Studio 后端部署脚本（默认端口 6000）
#
# 用法:
#   scripts/deploy_backend.sh [命令] [选项]
#
# 命令:
#   start     建立/复用 venv、安装依赖，并在后台启动后端（默认命令）
#   stop      停止后台服务
#   restart   stop + start
#   status    查看进程与 /api/health
#   run       前台运行（供 systemd / docker 等进程管理器使用）
#   logs      跟踪日志文件
#
# 选项 / 环境变量:
#   --port N        监听端口（默认 6000，等同  PORT=6000）
#   --host ADDR     监听地址（默认 0.0.0.0，等同 HOST=0.0.0.0）
#   --workers N     uvicorn worker 数（默认 1；会话/LLM 配置保存在进程内存，>1 会丢状态）
#   --reinstall     强制重新安装依赖
#   --foreground    与 run 相同（兼容写法）
#   --help          显示帮助
#
# 其它环境变量:
#   PYTHON_BIN      用于创建 venv 的 Python（默认自动找 python3 / python）
#   VENV_DIR        venv 目录（默认 backend/.venv）
#   HW2C_ROOT       hw2c 引擎路径（默认仓库内 hw2c/ 内联快照，其次同级 ../hw2c）
#   ALLOW_MISSING_ENGINE=1  引擎缺失时仍继续启动（默认拒绝并给出获取方式）
#   LOG_LEVEL       uvicorn 日志级别（默认 info）
#
# 说明:
#   - hw2c 引擎源码已内联在本仓库 hw2c/ 目录（克隆即得）；HW2C_ROOT 可显式覆盖。
#   - 运行期文件在 backend/.run/（pid 与日志 backend/.run/backend.log），已加入 .gitignore。
#   - 调试/烧录相关能力仍需显式设置 HW2C_ENABLE_FLASH=1 才会开放。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-6000}"
WORKERS="${WORKERS:-1}"
LOG_LEVEL="${LOG_LEVEL:-info}"
VENV_DIR="${VENV_DIR:-$BACKEND_DIR/.venv}"
PYTHON_BIN="${PYTHON_BIN:-}"
REINSTALL=0
FOREGROUND=0
CMD="start"

RUN_DIR="$BACKEND_DIR/.run"
PID_FILE="$RUN_DIR/backend.pid"
LOG_FILE="$RUN_DIR/backend.log"

log()  { printf '[deploy] %s\n' "$*"; }
warn() { printf '[deploy] WARN: %s\n' "$*" >&2; }
die()  { printf '[deploy] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    sed -n '2,/^set -euo pipefail/p' "$0" | grep '^#' | sed 's/^# \{0,1\}//'
}

# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------
while [ $# -gt 0 ]; do
    case "$1" in
        start|stop|restart|status|run|logs) CMD="$1" ;;
        --port)      [ $# -ge 2 ] || die "--port 需要参数";      PORT="$2"; shift ;;
        --port=*)    PORT="${1#*=}" ;;
        --host)      [ $# -ge 2 ] || die "--host 需要参数";      HOST="$2"; shift ;;
        --host=*)    HOST="${1#*=}" ;;
        --workers)   [ $# -ge 2 ] || die "--workers 需要参数";   WORKERS="$2"; shift ;;
        --workers=*) WORKERS="${1#*=}" ;;
        --reinstall) REINSTALL=1 ;;
        --foreground) FOREGROUND=1 ;;
        -h|--help)   usage; exit 0 ;;
        *) die "未知参数: $1（--help 查看用法）" ;;
    esac
    shift
done

[[ "$PORT" =~ ^[0-9]+$ ]] || die "端口必须是数字: $PORT"
[[ "$WORKERS" =~ ^[0-9]+$ ]] || die "workers 必须是数字: $WORKERS"
if [ "$FOREGROUND" = 1 ]; then
    CMD="run"
fi

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
find_system_python() {
    if [ -n "$PYTHON_BIN" ]; then
        command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "PYTHON_BIN 不可用: $PYTHON_BIN"
        printf '%s' "$PYTHON_BIN"
        return
    fi
    local candidate
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            printf '%s' "$candidate"
            return
        fi
    done
    die "未找到 Python，请安装 Python 3.10+ 或设置 PYTHON_BIN"
}

venv_python_path() {
    if [ -x "$VENV_DIR/bin/python" ]; then
        printf '%s' "$VENV_DIR/bin/python"
    elif [ -x "$VENV_DIR/Scripts/python.exe" ]; then
        printf '%s' "$VENV_DIR/Scripts/python.exe"
    else
        printf ''
    fi
}

# ---------------------------------------------------------------------------
# venv 与依赖
# ---------------------------------------------------------------------------
ensure_venv() {
    local venv_py
    venv_py="$(venv_python_path)"
    if [ -z "$venv_py" ]; then
        local py
        py="$(find_system_python)"
        "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
            || die "需要 Python 3.10+（当前: $("$py" --version 2>&1)）"
        log "创建虚拟环境: $VENV_DIR"
        "$py" -m venv "$VENV_DIR" || die "创建 venv 失败（Debian/Ubuntu 可能需要 python3-venv）"
        venv_py="$(venv_python_path)"
        [ -n "$venv_py" ] || die "venv 创建后未找到 python 可执行文件: $VENV_DIR"
    fi

    local req="$BACKEND_DIR/requirements.txt"
    local stamp="$VENV_DIR/.requirements.sha256"
    local current=""
    if command -v sha256sum >/dev/null 2>&1; then
        current="$(sha256sum "$req" | awk '{print $1}')"
    elif command -v shasum >/dev/null 2>&1; then
        current="$(shasum -a 256 "$req" | awk '{print $1}')"
    else
        current="$("$venv_py" -c 'import hashlib,sys; sys.stdout.write(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$req")"
    fi

    if [ "$REINSTALL" = 1 ] || [ ! -f "$stamp" ] || [ "$(cat "$stamp" 2>/dev/null || true)" != "$current" ]; then
        log "安装后端依赖（requirements.txt）…"
        "$venv_py" -m pip install --disable-pip-version-check -q -r "$req" \
            || die "依赖安装失败（检查网络 / PIP_INDEX_URL）"
        printf '%s' "$current" > "$stamp"
    else
        log "依赖已是最新（跳过安装；--reinstall 可强制重装）"
    fi
}

# ---------------------------------------------------------------------------
# 引擎校验（hw2c 引擎源码内联在仓库 hw2c/，必需）
# ---------------------------------------------------------------------------
check_engine() {
    local venv_py resolved
    venv_py="$(venv_python_path)"
    # Ask Python itself whether the engine exists instead of testing a Windows
    # path in bash: MSYS/Cygwin differs in how it converts "C:\..." paths and
    # CRLF from Python's stdout can leave a trailing \r in $(). stdout is
    # written without a newline so no CRLF translation can leak in.
    if resolved="$(cd "$BACKEND_DIR" && "$venv_py" - <<'PY'
import sys
import paths

root = paths.get_hw2c_root()
sys.stdout.write(str(root).replace("\\", "/"))
sys.exit(0 if root.is_dir() else 1)
PY
)"; then
        log "hw2c 引擎: $resolved"
        return 0
    fi
    resolved="${resolved%$'\r'}"

    if [ "${ALLOW_MISSING_ENGINE:-0}" = "1" ]; then
        warn "未找到 hw2c 引擎（$resolved）；ALLOW_MISSING_ENGINE=1，继续启动（/api/health 会标记 engine.ok=false）"
        return 0
    fi

    local parent
    parent="$(cd "$ROOT_DIR/.." && pwd)"
    cat >&2 <<EOF
[deploy] ERROR: 未找到 hw2c 引擎目录: $resolved

hw2c 引擎源码已内联在本仓库 hw2c/ 目录，正常克隆后应存在。请任选其一恢复：
  1) 从上游同步快照到仓库内（默认源 ../hw2c）:
       python scripts/sync_hw2c.py
  2) 将 hw2c 克隆到同级目录（本地联动开发）:
       git clone https://github.com/jinliangliu/hw2c.git "${parent}/hw2c"
  3) 显式指定: export HW2C_ROOT=/path/to/hw2c
确认后重新执行本脚本；如只想先起服务可设置 ALLOW_MISSING_ENGINE=1。
EOF
    exit 1
}

# ---------------------------------------------------------------------------
# 进程与端口
# ---------------------------------------------------------------------------
pid_alive() {
    local pid="$1"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

running_pid() {
    [ -f "$PID_FILE" ] || return 1
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    pid_alive "$pid" || return 1
    printf '%s' "$pid"
}

port_free() {
    local venv_py
    venv_py="$(venv_python_path)"
    "$venv_py" - "$HOST" "$PORT" <<'PY'
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
family = socket.AF_INET6 if ":" in host else socket.AF_INET
loopback = "::1" if family == socket.AF_INET6 else "127.0.0.1"

# Anything accepting connections already owns the port (covers listeners on
# 127.0.0.1 that a bind(0.0.0.0) probe might not reliably detect on Windows).
probe = socket.socket(family, socket.SOCK_STREAM)
probe.settimeout(0.5)
try:
    if probe.connect_ex((loopback, port)) == 0:
        sys.exit(1)
finally:
    probe.close()

sock = socket.socket(family, socket.SOCK_STREAM)
if sys.platform != "win32":
    # On POSIX this lets a restart reuse a TIME_WAIT socket; on Windows
    # SO_REUSEADDR would allow binding over a live listener, so skip it there.
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    if host in ("", "*"):
        host = "0.0.0.0"
    sock.bind((host, port))
except OSError:
    sys.exit(1)
finally:
    sock.close()
PY
}

# Best-effort description of the process holding $PORT (for error messages).
port_owner() {
    local pid owner
    pid="$(netstat -ano 2>/dev/null | awk -v p=":${PORT}" '$1 ~ /TCP/ && $2 ~ p"$" && $4 == "LISTENING" {print $5; exit}')"
    pid="${pid%$'\r'}"
    if [ -n "$pid" ] && command -v tasklist >/dev/null 2>&1; then
        owner="$(tasklist //FI "PID eq $pid" //FO CSV //NH 2>/dev/null | head -n 1 | awk -F'","' -v pid="$pid" '{gsub(/^"/, "", $1); printf "%s (pid %s)", $1, pid}')"
        if [ -n "$owner" ]; then
            printf '%s' "${owner%$'\r'}"
            return 0
        fi
    fi
    if command -v ss >/dev/null 2>&1; then
        ss -ltnpH "sport = :${PORT}" 2>/dev/null \
            | sed -n 's/.*users:((\"\([^"]*\)\",pid=\([0-9]*\).*/\1 (pid \2)/p' \
            | head -n 1
    fi
}

server_ready() {
    local venv_py
    venv_py="$(venv_python_path)"
    "$venv_py" - "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1 <<'PY'
import sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(sys.argv[1], timeout=1.5) as resp:
    sys.exit(0 if resp.status == 200 else 1)
PY
}

health_summary() {
    local venv_py
    venv_py="$(venv_python_path)"
    "$venv_py" - "http://127.0.0.1:${PORT}/api/health" <<'PY'
import json, sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(sys.argv[1], timeout=3) as resp:
        data = json.load(resp)
except Exception as exc:
    print(f"health: 无法访问 ({type(exc).__name__})")
    sys.exit(1)
eng = data.get("engine") or {}
print(f"health: {data.get('status')} | engine: {'ok' if eng.get('ok') else 'missing/incomplete'} | hw2c: {((eng.get('hw2c') or {}).get('version')) or '?'}")
sys.exit(0 if eng.get("ok") else 2)
PY
}

# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
cmd_start() {
    local pid
    if pid="$(running_pid)"; then
        log "后端已在运行（pid $pid）；如需重启请用: $0 restart"
        return 0
    fi
    rm -f "$PID_FILE"

    ensure_venv
    check_engine

    if ! port_free; then
        local owner
        owner="$(port_owner 2>/dev/null || true)"
        owner="${owner%$'\r'}"
        if [ -n "$owner" ]; then
            die "端口 ${HOST}:${PORT} 已被占用（${owner}）；请先停止该进程，或用 --port 指定其它端口"
        fi
        die "端口 ${HOST}:${PORT} 已被占用；先停止占用进程或改用 --port 指定其它端口"
    fi

    mkdir -p "$RUN_DIR"
    local venv_py
    venv_py="$(venv_python_path)"

    log "后台启动后端: http://${HOST}:${PORT}（workers=${WORKERS}，日志 ${LOG_FILE}）"
    (
        cd "$BACKEND_DIR"
        nohup "$venv_py" -m uvicorn app:app \
            --host "$HOST" --port "$PORT" --workers "$WORKERS" \
            --log-level "$LOG_LEVEL" \
            --timeout-graceful-shutdown 10 \
            >> "$LOG_FILE" 2>&1 &
        printf '%s' "$!" > "$PID_FILE"
    )
    pid="$(cat "$PID_FILE")"

    local i ready=0
    for i in $(seq 1 60); do
        if server_ready; then
            ready=1
            break
        fi
        if ! pid_alive "$pid"; then
            break
        fi
        sleep 0.5
    done

    if [ "$ready" != 1 ]; then
        warn "启动后健康检查未通过，日志末尾："
        tail -n 30 "$LOG_FILE" >&2 || true
        if pid_alive "$pid"; then
            stop_pid "$pid" || true
        fi
        rm -f "$PID_FILE"
        die "后端启动失败"
    fi

    log "后端已启动（pid $pid）"
    local health_status=0
    health_summary || health_status=$?
    if [ "$health_status" = 2 ]; then
        warn "引擎依赖不完整：详情见 http://127.0.0.1:${PORT}/api/health 与前端顶栏引导卡片"
    fi
    cat <<EOF
[deploy] 访问地址:
[deploy]   健康检查  http://127.0.0.1:${PORT}/api/health
[deploy]   接口文档  http://127.0.0.1:${PORT}/docs
[deploy]   日志查看  $0 logs
[deploy] 常用操作:
[deploy]   停止      $0 stop
[deploy]   重启      $0 restart
[deploy]   状态      $0 status
EOF
}

stop_pid() {
    local pid="$1" i
    kill "$pid" 2>/dev/null || return 0
    for i in $(seq 1 20); do
        pid_alive "$pid" || return 0
        sleep 0.5
    done
    warn "进程 $pid 未在 10s 内退出，强制结束"
    kill -9 "$pid" 2>/dev/null || true
    sleep 0.5
    if pid_alive "$pid"; then
        die "无法结束进程 $pid"
    fi
    return 0
}

cmd_stop() {
    local pid
    if ! pid="$(running_pid)"; then
        rm -f "$PID_FILE"
        log "后端未在运行"
        return 0
    fi
    log "停止后端（pid $pid）…"
    stop_pid "$pid"
    rm -f "$PID_FILE"
    log "已停止"
}

cmd_status() {
    local pid
    if pid="$(running_pid)"; then
        log "运行中（pid $pid，端口 ${PORT}）"
        health_summary || true
    else
        log "未运行（pid 文件: $PID_FILE）"
        return 1
    fi
}

cmd_run() {
    ensure_venv
    check_engine
    local venv_py
    venv_py="$(venv_python_path)"
    log "前台运行后端: http://${HOST}:${PORT}（Ctrl+C 退出）"
    cd "$BACKEND_DIR"
    exec "$venv_py" -m uvicorn app:app \
        --host "$HOST" --port "$PORT" --workers "$WORKERS" \
        --log-level "$LOG_LEVEL" --timeout-graceful-shutdown 10
}

cmd_logs() {
    [ -f "$LOG_FILE" ] || die "暂无日志文件: $LOG_FILE"
    exec tail -n 100 -f "$LOG_FILE"
}

# 单 worker 是默认值：调试会话、LLM 配置、待导入 URL 等状态保存在进程内存中
if [ "$WORKERS" != "1" ] && { [ "$CMD" = "start" ] || [ "$CMD" = "run" ]; }; then
    warn "WORKERS=${WORKERS}：内存中的调试会话 / LLM 配置不跨进程共享，建议保持 1"
fi

case "$CMD" in
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_stop; cmd_start ;;
    status)  cmd_status ;;
    run)     cmd_run ;;
    logs)    cmd_logs ;;
    *)       die "未知命令: $CMD" ;;
esac
