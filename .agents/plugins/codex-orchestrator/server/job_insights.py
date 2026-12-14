#!/usr/bin/env python3
"""Read-only Codex job details for the Antigravity history sidecar.

The bridge owns task execution.  This module only reads the local Codex state
database and a bounded amount of terminal job evidence, and it never alters a
job, session, report, or database.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import json
import os
import re
import sqlite3
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any


SAFE_SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z", re.I)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", "").strip() or "~/.codex").expanduser().resolve()


def desktop_url(session_id: str, ephemeral: bool = False) -> str:
    """Return a local Codex Desktop deep link for a persistent safe session."""
    if ephemeral or not isinstance(session_id, str) or not SAFE_SESSION.fullmatch(session_id):
        return ""
    return f"codex://threads/{session_id}"


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= 0x7FFFFFFF else None


def _iso_timestamp(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, OverflowError):
        return None


def _windows_process_created_at(pid: int) -> tuple[float | None, str]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME),
                                         ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
                                         ctypes.POINTER(wintypes.FILETIME))
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        return None, "missing" if error == 87 else "unknown"
    try:
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time),
                                        ctypes.byref(kernel), ctypes.byref(user)):
            return None, "unknown"
        if exit_time.dwHighDateTime or exit_time.dwLowDateTime:
            return None, "missing"
        ticks = (creation.dwHighDateTime << 32) + creation.dwLowDateTime
        return ticks / 10_000_000 - 11_644_473_600, "alive"
    finally:
        kernel32.CloseHandle(handle)


def _process_state(pid: int | None, started_at: Any) -> tuple[str, str]:
    if not pid:
        return "unknown", "缺少进程标识"
    if os.name == "nt":
        created, process_status = _windows_process_created_at(pid)
        if created is None:
            if process_status == "missing":
                return "missing", "记录的进程不存在"
            return "unknown", "无法核实 Windows 进程状态"
        recorded = _iso_timestamp(started_at)
        if recorded is not None and created > recorded + 2:
            return "reused", "记录的 PID 已被较晚启动的进程复用"
        return "alive", "进程仍在运行"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "missing", "记录的进程不存在"
    except PermissionError:
        return "unknown", "无权核实进程状态"
    return "unknown", "当前平台无法安全核对进程创建时间"


def _completion_state(value: Any, sessions_root: Path) -> tuple[str, str]:
    """Read only the final event type from a Codex-owned rollout, if safe."""
    if not isinstance(value, str) or not value:
        return "unknown", "Codex 关联记录未提供子 Agent 终态"
    try:
        root = sessions_root.resolve(strict=True)
        target = Path(value)
        if not target.is_absolute() or target.is_symlink() or target.suffix != ".jsonl":
            return "unknown", "会话记录路径无效"
        path = target.resolve(strict=True)
        entry = path.lstat()
        if not path.is_relative_to(root) or not path.is_file() or entry.st_nlink != 1:
            return "unknown", "子 Agent 记录不在本机 Codex 会话目录"
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 32768))
            lines = stream.read(32768).decode("utf-8", "replace").splitlines()
        for line in reversed(lines):
            record = json.loads(line)
            if not isinstance(record, dict) or _as_text(record.get("type")) != "event_msg":
                continue
            kind = _as_text(record.get("payload", {}).get("type")) if isinstance(record.get("payload"), dict) else ""
            if kind == "task_complete":
                return "completed", "子 Agent 本轮已结束"
            if kind in ("turn_aborted", "task_aborted"):
                return "cancelled", "子 Agent 已中止"
            if kind == "task_failed":
                return "failed", "子 Agent 本轮失败"
            if kind in ("task_started", "exec_command_begin", "exec_command_end", "agent_message"):
                return "unknown", "子 Agent 已有活动，尚无本轮终态"
    except (OSError, RuntimeError, ValueError):
        pass
    return "unknown", "Codex 关联记录未提供子 Agent 终态"


def _load_threads(root_ids: set[str]) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str, str]]]:
    if not root_ids:
        return {}, []
    path = codex_home() / "state_5.sqlite"
    if not path.is_file():
        return {}, []
    conn = None
    try:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        conn.execute("PRAGMA query_only=ON")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(threads)")}
        needed = {"id", "model", "reasoning_effort", "agent_nickname", "agent_role", "source", "rollout_path"}
        if not needed.issubset(columns):
            return {}, []
        marks = ",".join("?" for _ in root_ids)
        family = f"""WITH RECURSIVE family(id) AS (
          SELECT id FROM threads WHERE id IN ({marks})
          UNION
          SELECT edge.child_thread_id FROM thread_spawn_edges edge JOIN family ON edge.parent_thread_id=family.id
        )"""
        rows = conn.execute(family + " SELECT id, model, reasoning_effort, agent_nickname, agent_role, source, rollout_path FROM threads WHERE id IN family", tuple(root_ids)).fetchall()
        edges = conn.execute(family + " SELECT parent_thread_id, child_thread_id, status FROM thread_spawn_edges WHERE parent_thread_id IN family", tuple(root_ids)).fetchall()
    except (OSError, sqlite3.Error):
        return {}, []
    finally:
        if conn is not None:
            conn.close()
    threads = {
        _as_text(row[0]): {"model": _as_text(row[1]), "reasoning_effort": _as_text(row[2]),
                            "name": _as_text(row[3]), "role": _as_text(row[4]),
                            "source": _as_text(row[5]), "rollout_path": _as_text(row[6])}
        for row in rows
    }
    return threads, [(str(a), str(b), _as_text(c)) for a, b, c in edges if SAFE_SESSION.fullmatch(_as_text(b))]


def _agent_tree(session_id: str, ephemeral: bool, threads: dict[str, dict[str, Any]], edges: list[tuple[str, str, str]]) -> list[dict[str, Any]]:
    children: dict[str, list[tuple[str, str]]] = {}
    for parent, child, status in edges:
        children.setdefault(parent, []).append((child, status))
    result: list[dict[str, Any]] = []

    def visit(parent: str, depth: int, seen: set[str]) -> None:
        if depth > 32:
            return
        for child, state in sorted(children.get(parent, [])):
            if child in seen:
                continue
            seen.add(child)
            item = threads.get(child, {})
            role = item.get("role") or ""
            if not role:
                try:
                    source = json.loads(item.get("source") or "")
                    role = _as_text(source.get("subagent", {}).get("thread_spawn", {}).get("agent_path")).rsplit("/", 1)[-1]
                except (ValueError, AttributeError, RecursionError):
                    pass
            known_state, state_reason = _completion_state(item.get("rollout_path"), codex_home() / "sessions")
            if known_state == "unknown" and state == "closed":
                known_state, state_reason = "closed", "Codex 关联记录已关闭，未读取到明确终态"
            result.append({"session_id": child, "parent_id": parent, "name": item.get("name") or "子 Agent",
                           "role": role, "status": known_state, "status_reason": state_reason,
                           "model": item.get("model") or "", "reasoning_effort": item.get("reasoning_effort") or "",
                           "desktop_url": desktop_url(child, ephemeral), "depth": depth})
            visit(child, depth + 1, seen)

    visit(session_id, 1, {session_id})
    return result


def insights(jobs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Summarise known jobs without executing commands or changing local state."""
    if not isinstance(jobs, list):
        raise ValueError("jobs must be a list")
    valid = [job for job in jobs if isinstance(job, dict) and _as_text(job.get("job_id"))]
    roots = {job["session_id"] for job in valid if desktop_url(job.get("session_id"), job.get("ephemeral"))}
    threads, edges = _load_threads(roots)
    trees = {sid: _agent_tree(sid, False, threads, edges) for sid in roots}
    result: dict[str, dict[str, Any]] = {}
    for job in valid:
        job_id = _as_text(job.get("job_id"))
        status = _as_text(job.get("status")) or "unknown"
        session = _as_text(job.get("session_id"))
        effective, reason = status, ""
        if status == "running":
            process, process_reason = _process_state(_as_int(job.get("pid")), job.get("started_at"))
            reason = process_reason
            if process in {"missing", "reused"}:
                effective = "stale"
        result[job_id] = {"effective_status": effective, "status_reason": reason,
                          "desktop_url": desktop_url(session, bool(job.get("ephemeral"))),
                          "agents": [] if job.get("ephemeral") else trees.get(session, [])}
    return result


def main() -> int:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Expected object")
        data = insights(payload.get("jobs", []))
        json.dump({"jobs": data}, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        return 0
    except ValueError as exc:
        json.dump({"error": str(exc)}, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
