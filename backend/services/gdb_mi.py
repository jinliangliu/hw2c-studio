"""GDB/MI (Machine Interface) client for HW2C Studio debugging.

The debug flow is:

    backend ──spawn──▶ pyocd gdbserver (TCP 127.0.0.1:<port>)
    backend ──MI──▶ arm-none-eabi-gdb --interpreter=mi2
                        └── ``-target-select extended-remote 127.0.0.1:<port>``

This module owns the gdb child process and speaks MI2 over its stdin/stdout:

* every command gets an incrementing token (``123-break-insert main``); the
  matching result record (``123^done,...``) resolves the caller's future,
* asynchronous records (``*stopped,...``, ``*running,...``, ``=thread-*``) are
  delivered to listeners instead of a pending future,
* console/log stream records (``~"..."``, ``&"..."``) are collected for the UI.

Only the subset needed by the Studio debug panel is wrapped; nothing here
touches the target directly — the gdbserver process is owned by routes/debug.py.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from collections import deque
from typing import Any, Callable, Optional

# GDB candidates in preference order; HW2C_GDB overrides.
_GDB_CANDIDATES = ("arm-none-eabi-gdb", "arm-none-eabi-gdb-py", "gdb-multiarch", "gdb")

_DEFAULT_TIMEOUT_S = 5.0
_CONSOLE_LINES = 200


class MIError(RuntimeError):
    """An MI command failed or the transport broke."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# GDB binary discovery
# ---------------------------------------------------------------------------

def find_gdb() -> Optional[str]:
    """Return the gdb executable to use, or None when none is installed."""
    override = os.environ.get("HW2C_GDB")
    if override:
        resolved = shutil.which(override)
        if resolved:
            return resolved
        if os.path.isfile(override):
            return override
    for name in _GDB_CANDIDATES:
        resolved = shutil.which(name)
        if resolved:
            return resolved
    return None


# ---------------------------------------------------------------------------
# MI record parser
# ---------------------------------------------------------------------------

_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"',
    "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b",
}


def _parse_c_string(s: str, i: int) -> tuple[str, int]:
    """Parse a C string literal starting at ``s[i] == '"'``."""
    assert s[i] == '"'
    i += 1
    out: list[str] = []
    while i < len(s):
        ch = s[i]
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt in _ESCAPES:
                out.append(_ESCAPES[nxt])
                i += 2
                continue
            if nxt in "01234567":  # octal escape up to 3 digits
                j = i + 1
                digits = ""
                while j < len(s) and len(digits) < 3 and s[j] in "01234567":
                    digits += s[j]
                    j += 1
                out.append(chr(int(digits, 8)))
                i = j
                continue
            if nxt == "x":  # hex escape
                j = i + 2
                digits = ""
                while j < len(s) and len(digits) < 2 and s[j] in "0123456789abcdefABCDEF":
                    digits += s[j]
                    j += 1
                if digits:
                    out.append(chr(int(digits, 16)))
                    i = j
                    continue
            out.append(nxt)  # unknown escape: keep the char
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out), i  # unterminated: best effort


def _parse_results(s: str, i: int) -> tuple[dict[str, Any], int]:
    """Parse ``key=value,key=value`` up to end of string or a closing bracket."""
    out: dict[str, Any] = {}
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == ",":
            i += 1
            continue
        if ch in "}]":
            break
        # key
        start = i
        while i < n and s[i] not in "=,}]":
            i += 1
        key = s[start:i].strip()
        if i >= n or s[i] != "=":
            break
        i += 1  # skip '='
        value, i = _parse_value(s, i)
        if key:
            out[key] = value
    return out, i


def _parse_value(s: str, i: int) -> tuple[Any, int]:
    n = len(s)
    if i >= n:
        return "", i
    ch = s[i]
    if ch == '"':
        return _parse_c_string(s, i)
    if ch == "{":
        value, i = _parse_results(s, i + 1)
        if i < n and s[i] == "}":
            i += 1
        return value, i
    if ch == "[":
        items: list[Any] = []
        i += 1
        while i < n:
            while i < n and s[i] in " ,":
                i += 1
            if i >= n or s[i] == "]":
                break
            item, i = _parse_value(s, i)
            items.append(item)
        if i < n and s[i] == "]":
            i += 1
        return items, i
    # bare value: up to the next delimiter
    start = i
    while i < n and s[i] not in ",}]":
        i += 1
    return s[start:i].strip(), i


def parse_record(line: str) -> Optional[dict[str, Any]]:
    """Parse one MI output line.

    Returns a dict with ``type`` in ``result | async | stream | prompt`` and,
    depending on the type, ``token``/``class``/``results`` or ``text``.
    Returns None for lines that are not MI records.
    """
    s = line.rstrip("\r\n")
    if not s.strip():
        return None
    if s.startswith("(gdb)"):
        return {"type": "prompt", "text": s}

    i = 0
    n = len(s)
    token: Optional[int] = None
    j = i
    while j < n and s[j].isdigit():
        j += 1
    if j > i and j < n and s[j] in "^*+=":
        token = int(s[i:j])
        i = j

    if i >= n:
        return None
    kind = s[i]

    if kind in "~@&":  # stream record
        text, _ = _parse_c_string(s, i + 1) if i + 1 < n and s[i + 1] == '"' else ("", n)
        return {"type": "stream", "kind": kind, "text": text}

    if kind in "^*+=":
        j = i + 1
        while j < n and s[j] not in ",{[":
            j += 1
        cls = s[i + 1:j]
        results, _ = _parse_results(s, j)
        return {
            "type": "result" if kind == "^" else "async",
            "kind": kind,
            "token": token,
            "class": cls,
            "results": results,
        }

    return None


def quote(arg: str) -> str:
    """Quote a string for an MI command argument."""
    escaped = (
        arg.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


# ---------------------------------------------------------------------------
# MI client
# ---------------------------------------------------------------------------

class MIGDB:
    """An ``gdb --interpreter=mi2`` child process."""

    def __init__(self, binary: str, args: Optional[list[str]] = None):
        self.binary = binary
        self._args = list(args or [])
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task] = None
        self._next_token = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self.console: deque[str] = deque(maxlen=_CONSOLE_LINES)
        self.exited = asyncio.Event()

    # -- lifecycle ---------------------------------------------------------

    async def start(self, timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        """Spawn gdb and wait until it answers a trivial command."""
        cmd = [self.binary, "-q", "--nx", "--interpreter=mi2", *self._args]
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            raise MIError("E_GDB", f"cannot start gdb: {type(exc).__name__}") from exc

        self._reader = asyncio.create_task(self._read_loop())
        # Round-trip probe: confirms the MI interpreter is responsive.
        try:
            await self.command("-gdb-set confirm off", timeout=timeout)
            await self.command("-gdb-set pagination off", timeout=timeout)
        except MIError:
            await self.close()
            raise

    async def close(self, timeout: float = 2.0) -> None:
        """Quit gdb cleanly, then make sure the process is gone."""
        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                await self.command("-gdb-exit", timeout=timeout)
            except MIError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=timeout)
                except asyncio.TimeoutError:
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), timeout=timeout)
        if self._reader is not None and not self._reader.done():
            self._reader.cancel()
        self.exited.set()

    # -- events ------------------------------------------------------------

    def add_listener(self, fn: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback for asynchronous records (called from the reader task)."""
        self._listeners.append(fn)

    def _emit(self, record: dict[str, Any]) -> None:
        for fn in list(self._listeners):
            try:
                fn(record)
            except Exception:  # noqa: BLE001 - a listener must not kill the reader
                pass

    async def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            async for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                record = parse_record(line)
                if record is None:
                    continue
                rtype = record["type"]
                if rtype == "result":
                    token = record.get("token")
                    future = self._pending.pop(token, None) if token is not None else None
                    if future is not None and not future.done():
                        future.set_result(record)
                elif rtype == "async":
                    self._emit(record)
                elif rtype == "stream":
                    text = record["text"].rstrip("\r\n")
                    if text:
                        self.console.append(text)
                        self._emit({"type": "stream", "kind": record.get("kind", "~"), "text": text})
        finally:
            self.exited.set()
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(MIError("E_MI_CLOSED", "gdb exited"))
            self._pending.clear()
            self._emit({"type": "async", "class": "exited", "results": {}})

    # -- command transport -------------------------------------------------

    async def command(self, cmd: str, timeout: float = _DEFAULT_TIMEOUT_S) -> dict[str, Any]:
        """Send an MI command and return the result-record ``results`` dict.

        Raises MIError on timeout, ``^error``, ``^exit`` or a dead process.
        """
        proc = self._proc
        if proc is None or proc.returncode is not None or proc.stdin is None:
            raise MIError("E_MI_CLOSED", "gdb is not running")

        self._next_token += 1
        token = self._next_token
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending[token] = future

        try:
            proc.stdin.write(f"{token}{cmd}\n".encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            self._pending.pop(token, None)
            raise MIError("E_MI_CLOSED", "gdb stdin closed") from exc

        try:
            record = await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(token, None)
            raise MIError("E_TIMEOUT", f"gdb did not answer within {timeout:g}s") from None

        cls = record.get("class", "")
        results = record.get("results", {})
        if cls == "error":
            raise MIError("E_GDB", str(results.get("msg", "gdb command failed")))
        if cls == "exit":
            raise MIError("E_MI_CLOSED", "gdb exited")
        return results

    # -- typed helpers -----------------------------------------------------

    async def connect_extended_remote(self, host: str, port: int,
                                      timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        """Attach to a gdbserver (pyOCD) over TCP."""
        await self.command(f"-target-select extended-remote {host}:{port}", timeout=timeout)

    async def load_executable(self, path: str, timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        """Load an ELF (symbols + memory map). Does not download to flash."""
        await self.command(f"-file-exec-and-symbols {quote(path)}", timeout=timeout)

    async def insert_breakpoint(self, location: str, condition: Optional[str] = None,
                                timeout: float = _DEFAULT_TIMEOUT_S) -> dict[str, Any]:
        """Insert a breakpoint; returns gdb's ``bkpt`` tuple (number/addr/func/...)."""
        cmd = f"-break-insert {quote(location)}"
        if condition:
            cmd += f" -c {quote(condition)}"
        results = await self.command(cmd, timeout=timeout)
        bkpt = results.get("bkpt")
        if not isinstance(bkpt, dict) or not bkpt.get("number"):
            raise MIError("E_GDB", "gdb returned no breakpoint")
        return bkpt

    async def delete_breakpoint(self, number: str, timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        await self.command(f"-break-delete {number}", timeout=timeout)

    async def continue_exec(self, timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        await self.command("-exec-continue", timeout=timeout)

    async def interrupt_exec(self, timeout: float = _DEFAULT_TIMEOUT_S) -> None:
        await self.command("-exec-interrupt", timeout=timeout)

    async def evaluate(self, expression: str, timeout: float = _DEFAULT_TIMEOUT_S) -> str:
        results = await self.command(f"-data-evaluate-expression {quote(expression)}", timeout=timeout)
        return str(results.get("value", ""))


def stop_summary(results: dict[str, Any]) -> dict[str, Any]:
    """Extract the UI-facing fields from a ``*stopped`` record's results."""
    frame = results.get("frame") or {}
    if not isinstance(frame, dict):
        frame = {}

    def _int(value: Any) -> Optional[int]:
        try:
            return int(str(value))
        except (TypeError, ValueError):
            return None

    return {
        "reason": results.get("reason", ""),
        "bkptno": results.get("bkptno", ""),
        "signal": results.get("signal-name", ""),
        "pc": frame.get("addr", ""),
        "func": frame.get("func", ""),
        "file": frame.get("file", ""),
        "line": _int(frame.get("line")),
        "thread_id": results.get("thread-id", ""),
    }


# Keeps ``re`` import meaningful for callers that validate symbols with MI syntax.
_SYMBOL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def is_symbol(name: str) -> bool:
    return bool(_SYMBOL_RE.match(name))
